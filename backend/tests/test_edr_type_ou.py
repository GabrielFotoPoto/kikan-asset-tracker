# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini).
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
"""Tests TDD pour l'etape 6/10 EDR : type de materiel propose d'apres l'unite d'organisation (C28.1 a C28.11).
SQLite memoire, donnees fictives ZZ-TEST-* / exemple.test uniquement, aucun appel reseau. ASCII strict."""
import asyncio
from datetime import date, datetime, timedelta
import json
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

from fastapi import HTTPException  # noqa: E402
from pydantic import ValidationError  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import event  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402
from starlette.requests import Request  # noqa: E402

from app import (  # noqa: E402
    apitoken,
    appsettings,
    auth,
    db,
    edr_changements,
    edr_connecteur_oauth_curseur as adaptateur,
    edr_import,
    edr_moteur,
    edr_socle,
    edr_sync,
    main,
)
from app.apitoken import ApiAuth  # noqa: E402
from app.models import (  # noqa: E402
    Account,
    ApiToken,
    AssetType,
    AuditLog,
    EdrMachine,
    EdrSource,
    Role,
)
from app.routers import api_v1 as router_api_v1, edr as router_edr  # noqa: E402
from app.scope import Scope  # noqa: E402

_SCOPE_TOUT = Scope(globale=True)


def _fausse_requete(chemin: str = "/edr/reglages") -> Request:
    scope = {
        "type": "http",
        "method": "PUT",
        "path": chemin,
        "headers": [],
        "client": ("127.0.0.1", 12345),
        "scheme": "http",
        "server": ("testserver", 80),
        "query_string": b"",
    }
    return Request(scope)


class _FauxClientHttp:
    """Simule les reponses HTTP de l'API EDR sans reseau."""

    def __init__(self, endpoints: list[dict]):
        self._endpoints = endpoints

    def requete(self, methode: str, chemin: str, *, headers=None, body=None, partie: str = ""):
        if chemin == adaptateur.CHEMIN_TOKEN:
            return 200, json.dumps({"access_token": "tok-test"}).encode("utf-8")
        if chemin == adaptateur.CHEMIN_ENDPOINTS:
            return 200, json.dumps({"endpoints": self._endpoints, "total_count": len(self._endpoints)}).encode("utf-8")
        if chemin == adaptateur.CHEMIN_CVES:
            return 200, json.dumps({"results": [], "total_count": 0}).encode("utf-8")
        if chemin == adaptateur.CHEMIN_LOGICIELS:
            return 200, json.dumps({"assets": [], "total_count": 0}).encode("utf-8")
        return 404, b"{}"


def _endpoint_fictif(id_edr: str, nom_hote: str, *, ou=None, dn=None, user_ou=None) -> dict:
    ad: dict = {}
    machine_ad: dict = {}
    if ou is not None:
        machine_ad["ou"] = ou
    if dn is not None:
        machine_ad["distinguished_name"] = dn
    if machine_ad:
        ad["machine"] = machine_ad
    if user_ou is not None:
        ad["user"] = {"ou": user_ou}
    agent: dict = {
        "machine_id": id_edr,
        "host_name": nom_hote,
        "serial_number": f"SN-{id_edr}",
        "os_info": {"os_type": "desktop", "os_release_name": "Windows 11"},
    }
    if ad:
        agent["active_directory"] = ad
    return {
        "agent": agent,
        "machine": {"id": id_edr, "last_day_seen": "2026-12-31T08:00:00Z"},
    }


@pytest.fixture
def env(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(edr_sync, "engine", engine)

    with Session(engine) as s:
        t_fixe = AssetType(nom="Ordinateur fixe", actif=True)
        t_port = AssetType(nom="Ordinateur portable", actif=True)
        t_serv = AssetType(nom="Serveur", actif=True)
        t_inactif = AssetType(nom="Tablette", actif=False)
        s.add_all([t_fixe, t_port, t_serv, t_inactif])

        comptes = {
            "informatique": Account(username="zz_it", password_hash="x", role=Role.informatique, actif=True),
            "rh": Account(username="zz_rh", password_hash="x", role=Role.rh, actif=True),
            "lecture": Account(username="zz_lect", password_hash="x", role=Role.lecture, actif=True),
            "demandeur": Account(username="zz_dem", password_hash="x", role=Role.demandeur, actif=True),
        }
        for c in comptes.values():
            s.add(c)
        s.flush()

        tok = ApiToken(
            nom="ZZ-TEST-Outil-EDR",
            prefixe="kikan_test_e",
            source="edr",
            token_hash="0" * 64,
            droits="edr_lecture,edr_ecriture",
            portee_globale=True,
            confirmation_requise=False,
            actif=True,
            cree_par="zz_it",
            responsable_id=int(comptes["informatique"].id),
            expire_le=date.today() + timedelta(days=30),
        )
        s.add(tok)
        s.commit()

        return {
            "engine": engine,
            "t_fixe": int(t_fixe.id),
            "t_port": int(t_port.id),
            "t_serv": int(t_serv.id),
            "t_inactif": int(t_inactif.id),
            "comptes": {k: int(v.id) for k, v in comptes.items()},
            "token_id": int(tok.id),
        }


def _auth_v1(session: Session, env: dict) -> ApiAuth:
    tok = session.get(ApiToken, env["token_id"])
    return ApiAuth(
        token=tok,
        scope=_SCOPE_TOUT,
        droits=frozenset({"edr_lecture", "edr_ecriture"}),
    )


# --- Tests purs du moteur OU (C28.4, C28.7, C28.11) ---


def test_moteur_dn_exact_parent_priorite():
    regles = [
        {"ou": "OU=Postes,DC=exemple,DC=test", "type_id": 1},
        {"ou": "OU=Portables,OU=Postes,DC=exemple,DC=test", "type_id": 2},
    ]
    assert edr_moteur.resoudre_type_propose_ou("OU=Portables,OU=Postes,DC=exemple,DC=test", regles) == 2
    assert edr_moteur.resoudre_type_propose_ou("OU=Direction,OU=Portables,OU=Postes,DC=exemple,DC=test", regles) == 2
    assert edr_moteur.resoudre_type_propose_ou("OU=Bureau,OU=Postes,DC=exemple,DC=test", regles) == 1
    assert edr_moteur.resoudre_type_propose_ou("OU=Serveurs,DC=exemple,DC=test", regles) is None
    assert edr_moteur.resoudre_type_propose_ou("ou = portables , ou = postes , dc = exemple , dc = test", regles) == 2


def test_moteur_dn_prefixe_cn_et_dc():
    regles = [
        {"ou": "DC=exemple,DC=test", "type_id": 1},
        {"ou": "OU=Postes,DC=exemple,DC=test", "type_id": 2},
    ]
    # Regle OU=... reconnait une machine dont le DN commence par CN=...
    assert (
        edr_moteur.resoudre_type_propose_ou("CN=POSTE-1,OU=Postes,DC=exemple,DC=test", regles)
        == 2
    )
    # Regle DC=... correspond a OU=Postes,DC=... et a CN=POSTE-1,OU=Autres,DC=...
    assert (
        edr_moteur.resoudre_type_propose_ou("OU=Autres,DC=exemple,DC=test", regles)
        == 1
    )
    assert (
        edr_moteur.resoudre_type_propose_ou("CN=POSTE-1,OU=Autres,DC=exemple,DC=test", regles)
        == 1
    )
    assert (
        edr_moteur.resoudre_type_propose_ou("OU=Postes,DC=exemple,DC=test", [{"ou": "DC=exemple,DC=test", "type_id": 1}])
        == 1
    )
    # La regle la plus precise l'emporte, y compris avec CN= en tete
    regles_avec_cn = regles + [{"ou": "CN=POSTE-1,OU=Postes,DC=exemple,DC=test", "type_id": 3}]
    assert (
        edr_moteur.resoudre_type_propose_ou("CN=POSTE-1,OU=Postes,DC=exemple,DC=test", regles_avec_cn)
        == 3
    )
    # Cles canoniques en mode dn pour CN= et DC= (insensible a la casse et aux espaces autour de =)
    assert edr_moteur.cle_normalisee_ou("CN=POSTE-1, OU=Postes, DC=exemple, DC=test") == (
        "dn:cn=poste-1,ou=postes,dc=exemple,dc=test"
    )
    assert edr_moteur.cle_normalisee_ou("dc = exemple , dc = test") == "dn:dc=exemple,dc=test"


def test_collecte_normalise_regles_ou_une_seule_fois(monkeypatch):
    regles = [
        {"ou": "DC=exemple,DC=test", "type_id": 1},
        {"ou": "OU=Postes,DC=exemple,DC=test", "type_id": 2},
        {"ou": "OU=Portables,OU=Postes,DC=exemple,DC=test", "type_id": 3},
    ]
    preparees = edr_moteur.preparer_regles_ou(regles)
    assert (
        edr_moteur.resoudre_type_propose_ou_preparees(
            "CN=POSTE-1,OU=Portables,OU=Postes,DC=exemple,DC=test", preparees
        )
        == 3
    )

    appels = []
    original = edr_moteur._segments_ou

    def compter(brut: str):
        appels.append(brut)
        return original(brut)

    monkeypatch.setattr(edr_moteur, "_segments_ou", compter)

    endpoints = [
        _endpoint_fictif(f"m-perf-{i}", f"POSTE-PERF-{i}", ou=f"CN=POSTE-PERF-{i},OU=Postes,DC=exemple,DC=test")
        for i in range(5)
    ]
    conn = adaptateur.ConnecteurOAuthCurseur()
    collecte = conn.collecter(
        _FauxClientHttp(endpoints),
        client_id="cid",
        client_secret="csec",
        account_id="acc",
        lire_cves=False,
        lire_logiciels=False,
        correspondance_ou=regles,
    )
    assert all(m.type_propose_id == 2 for m in collecte.machines)
    # 3 regles normalisees une fois + 5 OU machines = 8 appels (jamais 5 * (1 + 3) = 20)
    assert len(appels) == len(regles) + len(endpoints)


def test_moteur_dn_virgule_echappee_c28_11():
    regles = [
        {"ou": r"OU=Postes\, atelier,DC=exemple,DC=test", "type_id": 10},
        {"ou": "OU=atelier,DC=exemple,DC=test", "type_id": 20},
    ]
    assert edr_moteur.resoudre_type_propose_ou(r"OU=Postes\, atelier,DC=exemple,DC=test", regles) == 10
    assert edr_moteur.resoudre_type_propose_ou(r"OU=Sous,OU=Postes\, atelier,DC=exemple,DC=test", regles) == 10
    assert edr_moteur.cle_normalisee_ou(r"OU=Postes\, atelier,DC=exemple,DC=test").startswith("dn:")


def test_moteur_chemin_prefixe_et_separateurs():
    regles = [
        {"ou": "Postes", "type_id": 1},
        {"ou": "Postes/Portables", "type_id": 2},
    ]
    assert edr_moteur.resoudre_type_propose_ou("Postes/Portables/Direction", regles) == 2
    assert edr_moteur.resoudre_type_propose_ou(r"Postes\Portables", regles) == 2
    assert edr_moteur.resoudre_type_propose_ou("Postes/Fixes", regles) == 1
    assert edr_moteur.resoudre_type_propose_ou("Postes-Tests", regles) is None


def test_moteur_invisibles_et_longueur_c28_7():
    regles = [{"ou": "OU=Portables,DC=exemple,DC=test", "type_id": 2}]
    assert edr_moteur.nettoyer_ou_edr("OU=Portables\u200b\u202e,DC=exemple,DC=test") == "OU=Portables,DC=exemple,DC=test"
    assert edr_moteur.resoudre_type_propose_ou("OU=Portables\u200b,DC=exemple,DC=test", regles) == 2
    assert edr_moteur.nettoyer_ou_edr("OU=" + "A" * 520) is None
    assert edr_moteur.resoudre_type_propose_ou("OU=" + "A" * 520, regles) is None
    assert edr_moteur.nettoyer_ou_edr(None) is None
    assert edr_moteur.nettoyer_ou_edr(12345) is None
    assert edr_moteur.nettoyer_ou_edr("   ") is None


# --- C28.1 : Droits (404 neutre + temoin anti faux-vert 200/422) ---


def test_c28_1_droits_reglages_et_etat(env):
    garde = router_edr.INFORMATIQUE
    with Session(env["engine"]) as s:
        for role in ("rh", "lecture", "demandeur"):
            acc = s.get(Account, env["comptes"][role])
            with pytest.raises(HTTPException) as exc:
                garde(acc)
            assert exc.value.status_code == 404

        # Verifier que les routes portent bien la garde INFORMATIQUE
        it = s.get(Account, env["comptes"]["informatique"])
        assert garde(it).role == Role.informatique
        reg = router_edr.lire_reglages_edr(account=it, session=s)
        assert reg["correspondance_ou"] == []
        etat = router_edr.lire_etat_api_edr(account=it, session=s)
        assert "ou_avec_unite" in etat

        # Temoin anti faux-vert : donnee invalide -> 422
        with pytest.raises(HTTPException) as exc_422:
            edr_socle.enregistrer_reglages(s, {"correspondance_ou": [{"ou": "", "type_id": env["t_fixe"]}]})
        assert exc_422.value.status_code == 422


# --- C28.2 : Validation (doublon, vide, >255, controle/invisible, >100, type_id inconnu -> 422) ---


def test_c28_2_validation_correspondance_ou(env):
    t_fixe = env["t_fixe"]
    t_port = env["t_port"]

    cas_invalides = [
        [
            {"ou": "OU=Postes,DC=exemple,DC=test", "type_id": t_fixe},
            {"ou": "ou = postes , dc = exemple , dc = test", "type_id": t_port},
        ],
        [{"ou": "   ", "type_id": t_fixe}],
        [{"ou": "OU=" + "X" * 255, "type_id": t_fixe}],
        [{"ou": "OU=Postes\n,DC=exemple,DC=test", "type_id": t_fixe}],
        [{"ou": "OU=Postes\u200b,DC=exemple,DC=test", "type_id": t_fixe}],
        [{"ou": "OU=Postes\u202e,DC=exemple,DC=test", "type_id": t_fixe}],
        [{"ou": f"OU=Groupe-{i},DC=exemple,DC=test", "type_id": t_fixe} for i in range(101)],
        [{"ou": "OU=Postes,DC=exemple,DC=test", "type_id": 999999}],
    ]
    with Session(env["engine"]) as s:
        for payload in cas_invalides:
            with pytest.raises((HTTPException, ValidationError)) as exc:
                edr_socle.enregistrer_reglages(s, {"correspondance_ou": payload})
            if isinstance(exc.value, HTTPException):
                assert exc.value.status_code == 422
        assert edr_socle.lire_reglages(s)["correspondance_ou"] == []


# --- C28.3, C28.4, C28.5, C28.7, C28.11 : Collecte, stockage minimal et affichage Changements EDR ---


def test_c28_3_4_5_7_11_collecte_et_changements(env):
    t_fixe = env["t_fixe"]
    t_port = env["t_port"]
    t_inactif = env["t_inactif"]

    with Session(env["engine"]) as s:
        appsettings.put(s, edr_socle.CLE_ACTIF, "1")
        appsettings.put(s, edr_socle.CLE_MODE, "api")
        s.commit()

    # C28.3 : defaut vide -> type_propose vaut None
    conn = adaptateur.ConnecteurOAuthCurseur()
    faux_vide = _FauxClientHttp([
        _endpoint_fictif("m-vide-1", "POSTE-VIDE-01", ou="OU=Portables,OU=Postes,DC=exemple,DC=test"),
    ])
    col_vide = conn.collecter(
        faux_vide,
        client_id="cid",
        client_secret="csec",
        account_id="acc",
        lire_cves=False,
        lire_logiciels=False,
        correspondance_ou=[],
    )
    assert col_vide.machines[0].type_propose_id is None
    assert col_vide.ou_avec_unite == 1
    assert col_vide.ou_reconnues == 0
    assert col_vide.ou_sans_unite == 0

    with Session(env["engine"]) as s:
        edr_sync._enregistrer_resultat_sync(
            s,
            edr_socle.lire_reglages(s),
            col_vide,
            None,
            acteur="zz_it",
            confirmer_disparitions=False,
            action_audit="edr_api_sync",
            ip=None,
        )
        ch_vide = edr_changements.calculer_changements(s, _SCOPE_TOUT)
        assert len(ch_vide.propositions) == 1
        assert ch_vide.propositions[0].type_propose is None

    # Enregistrer les regles pour C28.4, C28.5, C28.7, C28.11
    regles = [
        {"ou": "OU=Postes,DC=exemple,DC=test", "type_id": t_fixe},
        {"ou": "OU=Portables,OU=Postes,DC=exemple,DC=test", "type_id": t_port},
        {"ou": r"OU=Postes\, atelier,DC=exemple,DC=test", "type_id": t_fixe},
        {"ou": "OU=Tablettes,DC=exemple,DC=test", "type_id": t_inactif},
    ]
    with Session(env["engine"]) as s:
        it = s.get(Account, env["comptes"]["informatique"])
        router_edr.modifier_reglages_edr(
            _fausse_requete(),
            router_edr.ReglagesEdrInterneIn(correspondance_ou=regles),
            account=it,
            session=s,
        )
        reg = edr_socle.lire_reglages(s)

    faux = _FauxClientHttp([
        _endpoint_fictif("m-01", "POSTE-TEST-01", ou="OU=Portables,OU=Postes,DC=exemple,DC=test"),
        _endpoint_fictif("m-02", "POSTE-TEST-02", ou=r"OU=Postes\, atelier,DC=exemple,DC=test"),
        _endpoint_fictif("m-03", "TAB-TEST-03", ou="OU=Tablettes,DC=exemple,DC=test"),
        _endpoint_fictif("m-04", "POSTE-TEST-04", ou="OU=Portables\u200b,OU=Postes,DC=exemple,DC=test"),
        _endpoint_fictif("m-05", "POSTE-TEST-05", ou="OU=" + "Z" * 530),
        _endpoint_fictif(
            "m-06",
            "POSTE-TEST-06",
            dn="CN=POSTE-TEST-06,OU=Portables,OU=Postes,DC=exemple,DC=test",
            user_ou="OU=Portables,OU=Postes,DC=exemple,DC=test",
        ),
    ])
    collecte = conn.collecter(
        faux,
        client_id="cid",
        client_secret="csec",
        account_id="acc",
        lire_cves=False,
        lire_logiciels=False,
        correspondance_ou=reg["correspondance_ou"],
    )
    with Session(env["engine"]) as s:
        edr_sync._enregistrer_resultat_sync(
            s,
            reg,
            collecte,
            None,
            acteur="zz_it",
            confirmer_disparitions=True,
            action_audit="edr_api_sync",
            ip=None,
        )
        ch = edr_changements.calculer_changements(s, _SCOPE_TOUT)
        par_nom = {p.nom_hote: p.type_propose for p in ch.propositions}

    assert par_nom["POSTE-TEST-01"] == "Ordinateur portable"
    assert par_nom["POSTE-TEST-02"] == "Ordinateur fixe"
    assert par_nom["TAB-TEST-03"] is None
    assert par_nom["POSTE-TEST-04"] == "Ordinateur portable"
    assert par_nom["POSTE-TEST-05"] is None
    assert par_nom["POSTE-TEST-06"] is None


# --- C28.6 : Effacement immediat a tout changement + zero OU dans l'audit ---


def test_c28_6_effacement_immediat_et_audit_sans_ou(env):
    t_fixe = env["t_fixe"]
    t_port = env["t_port"]
    ou_secrete = "OU=Direction-Fictive-Secret,DC=exemple,DC=test"

    def _put(regles):
        with Session(env["engine"]) as s:
            it = s.get(Account, env["comptes"]["informatique"])
            router_edr.modifier_reglages_edr(
                _fausse_requete(),
                router_edr.ReglagesEdrInterneIn(correspondance_ou=regles),
                account=it,
                session=s,
            )

    def _semer_machine():
        with Session(env["engine"]) as s:
            src = s.exec(select(EdrSource)).first()
            if src is None:
                src = EdrSource(nom="API EDR", mode="api")
                s.add(src)
                s.flush()
            m = s.exec(select(EdrMachine)).first()
            if m is None:
                m = EdrMachine(
                    source_id=int(src.id),
                    id_edr="id-c28-6",
                    nom_hote="POSTE-C28-6",
                    derniere_vue_le=datetime(2026, 12, 31, 8, 0, 0),
                    type_propose_id=t_fixe,
                )
                s.add(m)
            else:
                m.type_propose_id = t_fixe
                s.add(m)
            s.commit()

    def _type_en_base():
        with Session(env["engine"]) as s:
            return s.exec(select(EdrMachine.type_propose_id)).first()

    _put([{"ou": ou_secrete, "type_id": t_fixe}])

    # 1. Ajout d'une regle -> NULL partout
    _semer_machine()
    assert _type_en_base() == t_fixe
    _put([
        {"ou": ou_secrete, "type_id": t_fixe},
        {"ou": "OU=Portables,DC=exemple,DC=test", "type_id": t_port},
    ])
    assert _type_en_base() is None

    # 2. Modification d'une regle -> NULL partout
    _semer_machine()
    _put([
        {"ou": ou_secrete, "type_id": t_port},
        {"ou": "OU=Portables,DC=exemple,DC=test", "type_id": t_port},
    ])
    assert _type_en_base() is None

    # 3. Suppression d'une seule regle -> NULL partout
    _semer_machine()
    _put([{"ou": ou_secrete, "type_id": t_port}])
    assert _type_en_base() is None

    # 4. Vidage complet -> NULL partout
    _semer_machine()
    _put([])
    assert _type_en_base() is None

    # Aucun libelle d'OU dans le journal d'audit
    with Session(env["engine"]) as s:
        logs = s.exec(select(AuditLog).where(AuditLog.action == "edr_reglages")).all()
        assert len(logs) >= 4
        for entry in logs:
            assert "Direction-Fictive-Secret" not in (entry.detail or "")
            assert "OU=" not in (entry.detail or "")
            assert "correspondance_ou" in (entry.detail or "")


# --- C28.8 : API /v1 dry_run=true ne modifie ni les regles ni type_propose_id ---


def test_c28_8_api_v1_dry_run(env):
    t_fixe = env["t_fixe"]
    t_port = env["t_port"]

    with Session(env["engine"]) as s:
        src = EdrSource(nom="API EDR", mode="api")
        s.add(src)
        s.flush()
        s.add(
            EdrMachine(
                source_id=int(src.id),
                id_edr="id-v1-dry",
                nom_hote="POSTE-V1-DRY",
                derniere_vue_le=datetime(2026, 12, 31, 8, 0, 0),
                type_propose_id=t_fixe,
            )
        )
        s.commit()

    with Session(env["engine"]) as s:
        auth = _auth_v1(s, env)
        res = router_api_v1.put_reglages_edr_v1(
            _fausse_requete("/v1/edr/reglages"),
            edr_import.ReglagesEdrIn(
                correspondance_ou=[{"ou": "OU=Portables,DC=exemple,DC=test", "type_id": t_port}]
            ),
            dry_run=True,
            auth=auth,
            session=s,
        )
        assert res["simulation"] is True
        assert len(res["correspondance_ou"]) == 1

    # Rien n'a ete ecrit : regles toujours vides et type_propose_id intact
    with Session(env["engine"]) as s:
        assert edr_socle.lire_reglages(s)["correspondance_ou"] == []
        assert s.exec(select(EdrMachine.type_propose_id)).first() == t_fixe


# --- C28.9 : Lecture en cours pendant un changement de regle -> abandon (audit 409) ---


def test_c28_9_abandon_si_correspondance_change_pendant_lecture(env):
    t_fixe = env["t_fixe"]
    t_port = env["t_port"]

    with Session(env["engine"]) as s:
        appsettings.put(s, edr_socle.CLE_ACTIF, "1")
        appsettings.put(s, edr_socle.CLE_MODE, "api")
        edr_socle.enregistrer_reglages(
            s,
            {"correspondance_ou": [{"ou": "OU=Postes,DC=exemple,DC=test", "type_id": t_fixe}]},
        )
        s.commit()
        reglages_avant = edr_socle.lire_reglages(s)

    conn = adaptateur.ConnecteurOAuthCurseur()
    faux = _FauxClientHttp([
        _endpoint_fictif("m-abandon", "POSTE-ABANDON-01", ou="OU=Postes,DC=exemple,DC=test"),
    ])
    collecte = conn.collecter(
        faux,
        client_id="cid",
        client_secret="csec",
        account_id="acc",
        lire_cves=False,
        lire_logiciels=False,
        correspondance_ou=reglages_avant["correspondance_ou"],
    )
    assert collecte.machines[0].type_propose_id == t_fixe

    with Session(env["engine"]) as s:
        edr_socle.enregistrer_reglages(
            s,
            {"correspondance_ou": [{"ou": "OU=Postes,DC=exemple,DC=test", "type_id": t_port}]},
        )
        s.commit()

    with Session(env["engine"]) as s:
        res = edr_sync._enregistrer_resultat_sync(
            s,
            reglages_avant,
            collecte,
            None,
            acteur="zz_it",
            confirmer_disparitions=False,
            action_audit="edr_api_sync",
            ip=None,
        )
        assert res["statut"] == "abandon"
        assert res["dernier_motif"] == edr_sync.MOTIF_ABANDON_REGLAGES
        assert s.exec(select(EdrMachine)).all() == []
        log_abandon = s.exec(
            select(AuditLog).where(AuditLog.action == "edr_api_sync_abandon")
        ).first()
        assert log_abandon is not None
        assert log_abandon.status == 409


# --- C28.10 : Bilan de lecture OU sans libelle (3 nombres sur /edr/api/etat et /v1/edr/api/etat) ---


def test_c28_10_bilan_ou_trois_nombres_sans_libelle(env):
    t_port = env["t_port"]

    with Session(env["engine"]) as s:
        appsettings.put(s, edr_socle.CLE_ACTIF, "1")
        appsettings.put(s, edr_socle.CLE_MODE, "api")
        edr_socle.enregistrer_reglages(
            s,
            {"correspondance_ou": [{"ou": "OU=Portables,DC=exemple,DC=test", "type_id": t_port}]},
        )
        s.commit()
        reglages = edr_socle.lire_reglages(s)

    endpoints = (
        [_endpoint_fictif(f"m-ok-{i}", f"POSTE-OK-{i}", ou="OU=Portables,DC=exemple,DC=test") for i in range(3)]
        + [_endpoint_fictif(f"m-ko-{i}", f"POSTE-KO-{i}", ou="OU=Autre-Secret,DC=exemple,DC=test") for i in range(4)]
        + [_endpoint_fictif(f"m-no-{i}", f"POSTE-NO-{i}") for i in range(3)]
    )
    conn = adaptateur.ConnecteurOAuthCurseur()
    collecte = conn.collecter(
        _FauxClientHttp(endpoints),
        client_id="cid",
        client_secret="csec",
        account_id="acc",
        lire_cves=False,
        lire_logiciels=False,
        correspondance_ou=reglages["correspondance_ou"],
    )
    assert collecte.ou_avec_unite == 7
    assert collecte.ou_reconnues == 3
    assert collecte.ou_sans_unite == 3

    with Session(env["engine"]) as s:
        res = edr_sync._enregistrer_resultat_sync(
            s,
            reglages,
            collecte,
            None,
            acteur="zz_it",
            confirmer_disparitions=False,
            action_audit="edr_api_sync",
            ip=None,
        )
        assert res["statut"] == "ok"

        it = s.get(Account, env["comptes"]["informatique"])
        auth = _auth_v1(s, env)
        for body in (
            router_edr.lire_etat_api_edr(account=it, session=s),
            router_api_v1.get_etat_api_edr_v1(auth=auth, session=s),
        ):
            assert body["ou_avec_unite"] == 7
            assert body["ou_reconnues"] == 3
            assert body["ou_sans_unite"] == 3
            texte = json.dumps(body)
            assert "OU=" not in texte
            assert "Autre-Secret" not in texte
            assert "Portables" not in texte

        etat_brut = appsettings.get(s, edr_sync.CLE_API_ETAT) or ""
        assert "OU=" not in etat_brut
        assert "Autre-Secret" not in etat_brut
        for entry in s.exec(select(AuditLog)).all():
            assert "OU=" not in (entry.detail or "")
            assert "Autre-Secret" not in (entry.detail or "")


# --- Retouche 1 : remise a NULL sans clause IN non bornee, sous verrou ---


def test_enregistrer_reglages_raz_sans_clause_in_non_bornee(env, monkeypatch):
    t_fixe = env["t_fixe"]
    t_port = env["t_port"]

    with Session(env["engine"]) as s:
        src = EdrSource(nom="API EDR", mode="api")
        s.add(src)
        s.flush()
        for i in range(4):
            s.add(
                EdrMachine(
                    source_id=int(src.id),
                    id_edr=f"id-raz-{i}",
                    nom_hote=f"POSTE-RAZ-{i}",
                    derniere_vue_le=datetime(2026, 12, 31, 8, 0, 0),
                    type_propose_id=t_fixe if i < 3 else None,
                )
            )
        s.commit()

    appels_verrou: list[int] = []
    verrou_orig = edr_socle.verrouiller_edr_machines

    def _spy_verrou(session, filtre, **kw):
        ids = verrou_orig(session, filtre, **kw)
        appels_verrou.append(len(ids))
        return ids

    monkeypatch.setattr(edr_socle, "verrouiller_edr_machines", _spy_verrou)

    updates_sql: list[tuple[str, object]] = []

    def _capturer_sql(_conn, _cursor, statement, parameters, _context, _executemany):
        if "UPDATE edr_machines" in statement:
            updates_sql.append((statement, parameters))

    event.listen(env["engine"], "before_cursor_execute", _capturer_sql)
    try:
        with Session(env["engine"]) as s:
            edr_socle.enregistrer_reglages(
                s,
                {"correspondance_ou": [{"ou": "OU=Portables,DC=exemple,DC=test", "type_id": t_port}]},
            )
            s.commit()

        assert appels_verrou == [3]
        assert len(updates_sql) == 1
        sql_update, _params = updates_sql[0]
        assert " IN (" not in sql_update.upper()
        assert "TYPE_PROPOSE_ID IS NOT NULL" in sql_update.upper()

        with Session(env["engine"]) as s:
            valeurs = s.exec(select(EdrMachine.type_propose_id)).all()
            assert len(valeurs) == 4
            assert all(v is None for v in valeurs)

        # Second changement alors que tout est deja NULL : aucun UPDATE inutile
        updates_sql.clear()
        appels_verrou.clear()
        with Session(env["engine"]) as s:
            edr_socle.enregistrer_reglages(s, {"correspondance_ou": []})
            s.commit()
        assert appels_verrou == [0]
        assert updates_sql == []
    finally:
        event.remove(env["engine"], "before_cursor_execute", _capturer_sql)


# --- Retouche 2 : tests HTTP ASGI sur PUT /edr/reglages et PUT /v1/edr/reglages ---


def _appeler_asgi(app, path: str, method: str = "PUT", corps: dict | None = None) -> tuple[int, bytes]:
    """Appel ASGI minimal, sans httpx ni TestClient."""
    charge = b"" if corps is None else json.dumps(corps).encode("utf-8")
    scope = {
        "type": "http",
        "method": method,
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": [(b"content-type", b"application/json")] if corps is not None else [],
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 12345),
    }
    statut = 0
    morceaux: list[bytes] = []
    livre = False

    async def receive():
        nonlocal livre
        if livre:
            return {"type": "http.disconnect"}
        livre = True
        return {"type": "http.request", "body": charge, "more_body": False}

    async def send(message):
        nonlocal statut
        if message["type"] == "http.response.start":
            statut = message["status"]
        elif message["type"] == "http.response.body":
            morceaux.append(message.get("body", b""))

    asyncio.run(app(scope, receive, send))
    return statut, b"".join(morceaux)


def test_http_put_edr_reglages_correspondance_ou(env):
    t_fixe = env["t_fixe"]
    t_port = env["t_port"]
    regle_initiale = [{"ou": "OU=Postes,DC=exemple,DC=test", "type_id": t_fixe}]

    def _override_session():
        with Session(env["engine"]) as s:
            yield s

    with Session(env["engine"]) as s:
        it = s.get(Account, env["comptes"]["informatique"])
        rh = s.get(Account, env["comptes"]["rh"])
        lect = s.get(Account, env["comptes"]["lecture"])
        dem = s.get(Account, env["comptes"]["demandeur"])

    main.app.dependency_overrides[db.get_session] = _override_session
    try:
        # 1. Valeur valide enregistree et persistee (role informatique)
        main.app.dependency_overrides[auth.get_current_account] = lambda: it
        st, body = _appeler_asgi(main.app, "/edr/reglages", "PUT", {"correspondance_ou": regle_initiale})
        assert st == 200
        assert json.loads(body)["correspondance_ou"] == regle_initiale
        with Session(env["engine"]) as s:
            assert edr_socle.lire_reglages(s)["correspondance_ou"] == regle_initiale

        # 2. Doublon refuse en 422 sans rien ecrire
        doublon = [
            {"ou": "OU=Portables,DC=exemple,DC=test", "type_id": t_port},
            {"ou": "ou = portables , dc = exemple , dc = test", "type_id": t_fixe},
        ]
        st_dup, _ = _appeler_asgi(main.app, "/edr/reglages", "PUT", {"correspondance_ou": doublon})
        assert st_dup == 422
        with Session(env["engine"]) as s:
            assert edr_socle.lire_reglages(s)["correspondance_ou"] == regle_initiale

        # 3. Plus de 100 regles refuse en 422 sans rien ecrire
        trop = [{"ou": f"OU=Groupe-{i},DC=exemple,DC=test", "type_id": t_port} for i in range(101)]
        st_trop, _ = _appeler_asgi(main.app, "/edr/reglages", "PUT", {"correspondance_ou": trop})
        assert st_trop == 422
        with Session(env["engine"]) as s:
            assert edr_socle.lire_reglages(s)["correspondance_ou"] == regle_initiale

        # 4. Refus hors role informatique (404 neutre) sans rien ecrire
        for compte_hors_droit in (rh, lect, dem):
            main.app.dependency_overrides[auth.get_current_account] = lambda c=compte_hors_droit: c
            st_404, _ = _appeler_asgi(
                main.app,
                "/edr/reglages",
                "PUT",
                {"correspondance_ou": [{"ou": "OU=Autres,DC=exemple,DC=test", "type_id": t_port}]},
            )
            assert st_404 == 404
        with Session(env["engine"]) as s:
            assert edr_socle.lire_reglages(s)["correspondance_ou"] == regle_initiale
    finally:
        main.app.dependency_overrides.clear()


def test_http_put_v1_edr_reglages_correspondance_ou(env):
    t_fixe = env["t_fixe"]
    t_port = env["t_port"]
    regle_initiale = [{"ou": "OU=Portables,DC=exemple,DC=test", "type_id": t_port}]

    def _override_session():
        with Session(env["engine"]) as s:
            yield s

    with Session(env["engine"]) as s:
        tok = s.get(ApiToken, env["token_id"])
        auth_ecriture = ApiAuth(
            token=tok,
            scope=_SCOPE_TOUT,
            droits=frozenset({"edr_lecture", "edr_ecriture"}),
        )
        auth_lecture_seule = ApiAuth(
            token=tok,
            scope=_SCOPE_TOUT,
            droits=frozenset({"edr_lecture"}),
        )

    main.app.dependency_overrides[db.get_session] = _override_session
    try:
        # 1. Valeur valide enregistree et persistee (droit edr_ecriture)
        main.app.dependency_overrides[apitoken.api_auth] = lambda: auth_ecriture
        st, body = _appeler_asgi(main.app, "/v1/edr/reglages", "PUT", {"correspondance_ou": regle_initiale})
        assert st == 200
        donnees = json.loads(body)
        assert donnees["correspondance_ou"] == regle_initiale
        assert donnees["simulation"] is False
        with Session(env["engine"]) as s:
            assert edr_socle.lire_reglages(s)["correspondance_ou"] == regle_initiale

        # 2. Doublon refuse en 422 sans rien ecrire
        doublon = [
            {"ou": "OU=Postes,DC=exemple,DC=test", "type_id": t_fixe},
            {"ou": "ou = postes , dc = exemple , dc = test", "type_id": t_port},
        ]
        st_dup, _ = _appeler_asgi(main.app, "/v1/edr/reglages", "PUT", {"correspondance_ou": doublon})
        assert st_dup == 422
        with Session(env["engine"]) as s:
            assert edr_socle.lire_reglages(s)["correspondance_ou"] == regle_initiale

        # 3. Plus de 100 regles refuse en 422 sans rien ecrire
        trop = [{"ou": f"OU=Groupe-{i},DC=exemple,DC=test", "type_id": t_fixe} for i in range(101)]
        st_trop, _ = _appeler_asgi(main.app, "/v1/edr/reglages", "PUT", {"correspondance_ou": trop})
        assert st_trop == 422
        with Session(env["engine"]) as s:
            assert edr_socle.lire_reglages(s)["correspondance_ou"] == regle_initiale

        # 4. Refus sans droit edr_ecriture (403) sans rien ecrire
        main.app.dependency_overrides[apitoken.api_auth] = lambda: auth_lecture_seule
        st_403, _ = _appeler_asgi(
            main.app,
            "/v1/edr/reglages",
            "PUT",
            {"correspondance_ou": [{"ou": "OU=Autres,DC=exemple,DC=test", "type_id": t_fixe}]},
        )
        assert st_403 == 403
        with Session(env["engine"]) as s:
            assert edr_socle.lire_reglages(s)["correspondance_ou"] == regle_initiale
    finally:
        main.app.dependency_overrides.clear()
