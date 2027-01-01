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
"""Tests TDD de l'etape 7 EDR (dernier utilisateur) : criteres C19-C25 et C29-C35."""
import asyncio
from datetime import date, datetime, timedelta
import hashlib
import json
import os

import pytest
import sqlalchemy as sa
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

os.environ.setdefault(
    "KIKAN_SECRET_KEY",
    "cle-tests-unitaires-locale-sans-usage-securite-00000000",
)

from app import (
    apitoken,
    appsettings,
    audit,
    auth,
    db,
    edr_changements,
    edr_connecteur_oauth_curseur as adapt,
    edr_import,
    edr_moteur,
    edr_socle,
    edr_sync,
    purge,
)
from app.apitoken import ApiAuth
from app.auth import hash_password
from app.db import get_session
from app.main import app
from app.models import (
    Account,
    ApiToken,
    Asset,
    AssetStatus,
    AssetType,
    Assignment,
    AssignmentAsset,
    AuditLog,
    EdrDecision,
    EdrMachine,
    EdrSource,
    EdrSuivi,
    Entite,
    User,
)
from app.routers.users import supprimer_salarie_dans_transaction
from app.scope import Scope


def _engine_memoire():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(eng)
    return eng


def _creer_salarie(
    session: Session,
    *,
    prenom: str,
    nom: str,
    matricule: str | None = None,
    statut: str = "actif",
    entite_id: int | None = None,
    date_sortie=None,
) -> User:
    u = User(
        prenom=prenom,
        nom=nom,
        matricule=matricule,
        email=f"{prenom.lower()}.{nom.lower()}@exemple.test",
        statut=statut,
        entite_id=entite_id,
        date_sortie=date_sortie,
    )
    session.add(u)
    session.flush()
    return u


def _creer_materiel(
    session: Session,
    *,
    identifiant: str,
    serie: str,
    statut: AssetStatus = AssetStatus.stock,
    entite_id: int | None = None,
    attributaire: User | None = None,
) -> Asset:
    a = Asset(
        type="Portable",
        marque="FabDemo",
        modele="ModDemo",
        identifiant_interne=identifiant,
        numero_serie=serie,
        statut=statut,
        entite_id=entite_id,
    )
    session.add(a)
    session.flush()
    if attributaire is not None:
        a.statut = AssetStatus.affecte
        remise = Assignment(user_id=attributaire.id, statut="en_cours")
        session.add(remise)
        session.flush()
        session.add(AssignmentAsset(assignment_id=remise.id, asset_id=a.id))
        session.flush()
    return a


class _ClientApiFaux:
    def __init__(self, endpoints: list[dict]):
        self._endpoints = endpoints

    def requete(self, methode, chemin, *, headers=None, body=None, partie=""):
        if chemin == adapt.CHEMIN_TOKEN:
            return 200, json.dumps({"access_token": "tok-test"}).encode("utf-8")
        if chemin == adapt.CHEMIN_ENDPOINTS:
            return 200, json.dumps({"endpoints": self._endpoints, "total_count": len(self._endpoints)}).encode("utf-8")
        return 404, b"{}"


class _DictPiegeUtilisateur(dict):
    """Leve une AssertionError si un champ utilisateur est lu alors que l'option est coupee."""

    def __init__(self, *args, interdites=(), **kwargs):
        super().__init__(*args, **kwargs)
        self._interdites = set(interdites)

    def get(self, key, default=None):
        if key in self._interdites:
            raise AssertionError(f"Champ utilisateur lu a tort : {key}")
        return super().get(key, default)

    def __getitem__(self, key):
        if key in self._interdites:
            raise AssertionError(f"Champ utilisateur lu a tort : {key}")
        return super().__getitem__(key)


def _appeler_asgi(path: str, method: str = "PUT", corps: dict | None = None) -> tuple[int, bytes]:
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


def _override_session_pour(engine):
    def _ov():
        with Session(engine) as s:
            yield s

    return _ov


def _creer_compte(session: Session, username: str, role: str) -> Account:
    acc = Account(username=username, password_hash=hash_password("Test-MotDePasse-123456!"), role=role, actif=True)
    session.add(acc)
    session.flush()
    return acc


# --- C19 : option coupee par defaut ---

def test_c19_option_coupee_par_defaut_ne_lit_ni_ne_stocke_aucun_utilisateur():
    eng = _engine_memoire()
    with Session(eng) as session:
        reglages = edr_socle.lire_reglages(session)
        assert reglages["suivre_dernier_utilisateur"] is False
        assert reglages["seuil_dernier_utilisateur_jours"] == 7
        assert reglages["conservation_dernier_utilisateur_jours"] == 30
        assert reglages["comptes_ignores"] == ["admin", "administrateur", "adm-*", "adm_*", "svc*"]

        ad_piege = _DictPiegeUtilisateur({"machine": {"ou": "OU=Portables,DC=exemple,DC=test"}}, interdites=("user",))
        agent_piege = _DictPiegeUtilisateur(
            {
                "machine_id": "11111111-1111-1111-1111-111111111111",
                "host_name": "ZZ-TEST-PC-040",
                "serial_number": "SN-ZZ-040",
                "active_directory": ad_piege,
            },
            interdites=("last_user",),
        )
        machine_piege = _DictPiegeUtilisateur(
            {"id": "11111111-1111-1111-1111-111111111111", "last_day_seen": "2026-12-01T10:00:00Z"},
            interdites=("last_user",),
        )
        conn = adapt.ConnecteurOAuthCurseur()
        collecte = conn.collecter(
            _ClientApiFaux([{"agent": agent_piege, "machine": machine_piege}]),
            client_id="cid",
            client_secret="csec",
            account_id="acc",
            lire_cves=False,
            lire_logiciels=False,
            suivre_dernier_utilisateur=False,
        )
        assert len(collecte.machines) == 1
        assert collecte.machines[0].dernier_utilisateur_id is None


# --- C20 / C21 / C22 : rapprochement, seuil, 2 lectures, homonymes, sortis, comptes ignores ---

def test_c20_c21_c22_rapprochement_moteur_et_comptes_ignores():
    eng = _engine_memoire()
    with Session(eng) as session:
        camille = _creer_salarie(session, prenom="Camille", nom="Exemple", matricule="ZZ-TEST-040")
        sacha = _creer_salarie(session, prenom="Sacha", nom="Fictif", matricule="ZZ-TEST-041")
        _creer_salarie(session, prenom="Alex", nom="Homonyme", matricule="ZZ-TEST-H1")
        _creer_salarie(session, prenom="Alex", nom="Homonyme", matricule="ZZ-TEST-H2")
        _creer_salarie(session, prenom="Morgan", nom="Sorti", matricule="ZZ-TEST-SORTI", statut="sorti")
        session.commit()

        index = edr_moteur.construire_index_salaries_actifs(session.exec(select(User)).all())
        ignores = edr_moteur.COMPTES_IGNORES_DEFAUT

        # C20 : matricule via sam_account_name
        assert edr_moteur.resoudre_salarie_edr(
            sam_account_name="ZZ-TEST-040", last_user=None, display_name=None, index=index, comptes_ignores=ignores
        ) == camille.id
        # C20 : matricule via last_user avec prefixe domaine
        assert edr_moteur.resoudre_salarie_edr(
            sam_account_name=None, last_user="EXEMPLE\\zz-test-040", display_name=None, index=index, comptes_ignores=ignores
        ) == camille.id
        # C20 : display_name dans les deux ordres sans casse ni accents
        assert edr_moteur.resoudre_salarie_edr(
            sam_account_name="autre", last_user=None, display_name="FICTIF sacha", index=index, comptes_ignores=ignores
        ) == sacha.id
        assert edr_moteur.resoudre_salarie_edr(
            sam_account_name=None, last_user=None, display_name="Camille Exemple", index=index, comptes_ignores=ignores
        ) == camille.id

        # C22 : homonyme -> None
        assert edr_moteur.resoudre_salarie_edr(
            sam_account_name=None, last_user=None, display_name="Alex Homonyme", index=index, comptes_ignores=ignores
        ) is None
        # C22 : salarie sorti -> None
        assert edr_moteur.resoudre_salarie_edr(
            sam_account_name="ZZ-TEST-SORTI", last_user=None, display_name="Morgan Sorti", index=index, comptes_ignores=ignores
        ) is None
        # C22 : comptes techniques ignores (exact et prefixe *)
        for cpt in ("admin", "ADMINISTRATEUR", "EXEMPLE\\adm-it", "adm_backup", "svc-edr"):
            assert edr_moteur.resoudre_salarie_edr(
                sam_account_name=cpt, last_user=cpt, display_name="Camille Exemple", index=index, comptes_ignores=ignores
            ) is None


def test_c20_c21_proposition_utilisateur_different_seuil_et_deux_lectures():
    eng = _engine_memoire()
    with Session(eng) as session:
        ent = Entite(nom="Entite Demo", code="DEM")
        session.add(ent)
        session.flush()
        alex = _creer_salarie(session, prenom="Alex", nom="Demo", matricule="ZZ-TEST-001", entite_id=ent.id)
        camille = _creer_salarie(session, prenom="Camille", nom="Exemple", matricule="ZZ-TEST-040", entite_id=ent.id)
        asset = _creer_materiel(
            session, identifiant="ZZ-TEST-PC-040", serie="SN-ZZ-040", entite_id=ent.id, attributaire=alex
        )
        edr_socle.enregistrer_reglages(
            session,
            {"actif": True, "mode": "api", "suivre_dernier_utilisateur": True, "seuil_dernier_utilisateur_jours": 7},
        )
        t0 = datetime(2026, 12, 1, 10, 0, 0)
        src = EdrSource(nom="API EDR", mode="api", derniere_lecture_le=t0, dernier_statut="ok")
        session.add(src)
        session.flush()
        m = EdrMachine(
            source_id=src.id,
            id_edr="ep-040",
            nom_hote="ZZ-TEST-PC-040",
            numero_serie="SN-ZZ-040",
            derniere_vue_le=t0,
        )
        session.add(m)
        sv = EdrSuivi(
            source_id=src.id,
            id_edr="ep-040",
            asset_id=asset.id,
            nom_reference="ZZ-TEST-PC-040",
            serie_reference="SN-ZZ-040",
            dernier_utilisateur_id=camille.id,
            dernier_utilisateur_premiere_vue_le=t0,
            dernier_utilisateur_derniere_vue_le=t0,  # 1 seule lecture
        )
        session.add(sv)
        session.commit()

        # C21 : une seule lecture -> aucune proposition
        ch1 = edr_changements.calculer_changements(session, Scope(globale=True), maintenant=t0 + timedelta(days=10))
        assert not any(p.genre == "utilisateur_different" for p in ch1.propositions)

        # C21 : 2 lectures mais 5 jours (< 7) -> aucune proposition
        sv.dernier_utilisateur_derniere_vue_le = t0 + timedelta(days=5)
        session.add(sv)
        session.commit()
        ch2 = edr_changements.calculer_changements(session, Scope(globale=True), maintenant=t0 + timedelta(days=5))
        assert not any(p.genre == "utilisateur_different" for p in ch2.propositions)

        # C20 : 2 lectures et 8 jours (>= 7) -> proposition "utilisateur_different"
        sv.dernier_utilisateur_derniere_vue_le = t0 + timedelta(days=8)
        session.add(sv)
        session.commit()
        ch3 = edr_changements.calculer_changements(session, Scope(globale=True), maintenant=t0 + timedelta(days=8))
        props = [p for p in ch3.propositions if p.genre == "utilisateur_different"]
        assert len(props) == 1
        p = props[0]
        assert p.asset_id == asset.id
        assert p.attributaire_actuel_id == alex.id
        assert p.attributaire_actuel_nom == "Alex Demo"
        assert p.utilisateur_reconnu_id == camille.id
        assert p.utilisateur_reconnu_nom == "Camille Exemple"
        assert p.jours_observation == 8
        assert p.asset_statut == "affecte"
        assert p.groupable is False
        assert p.preselectionnable is False

        # Cloisonnement par entite : autre entite -> rien
        autre_ent = Entite(nom="Autre", code="AUT")
        session.add(autre_ent)
        session.flush()
        ch_scope = edr_changements.calculer_changements(
            session, Scope(globale=False, ids=frozenset({autre_ent.id})), maintenant=t0 + timedelta(days=8)
        )
        assert not any(x.genre == "utilisateur_different" for x in ch_scope.propositions)


# --- C24 / C25 / C35 : coupure, purge, effacement RGPD, zero texte brut, compte nouvellement ignore ---

def test_c24_coupure_purge_et_effacement_rgpd_salarie():
    eng = _engine_memoire()
    with Session(eng) as session:
        camille = _creer_salarie(session, prenom="Camille", nom="Exemple", matricule="ZZ-TEST-040")
        sacha = _creer_salarie(session, prenom="Sacha", nom="Fictif", matricule="ZZ-TEST-041")
        a1 = _creer_materiel(session, identifiant="ZZ-TEST-PC-040", serie="SN-ZZ-040")
        a2 = _creer_materiel(session, identifiant="ZZ-TEST-PC-041", serie="SN-ZZ-041")
        edr_socle.enregistrer_reglages(
            session,
            {
                "actif": True,
                "mode": "api",
                "suivre_dernier_utilisateur": True,
                "conservation_dernier_utilisateur_jours": 10,
            },
        )
        t0 = datetime(2026, 11, 1, 10, 0, 0)
        src = EdrSource(nom="API EDR", mode="api", derniere_lecture_le=t0, dernier_statut="ok")
        session.add(src)
        session.flush()
        sv1 = EdrSuivi(
            source_id=src.id,
            id_edr="ep-040",
            asset_id=a1.id,
            dernier_utilisateur_id=camille.id,
            dernier_utilisateur_premiere_vue_le=t0,
            dernier_utilisateur_derniere_vue_le=t0 + timedelta(days=2),
        )
        sv2 = EdrSuivi(
            source_id=src.id,
            id_edr="ep-041",
            asset_id=a2.id,
            dernier_utilisateur_id=sacha.id,
            dernier_utilisateur_premiere_vue_le=t0 + timedelta(days=15),
            dernier_utilisateur_derniere_vue_le=t0 + timedelta(days=16),
        )
        session.add(sv1)
        session.add(sv2)
        session.commit()

        # Purge apres 15 jours : sv1 expire (13 j > 10 j), sv2 conserve
        nb = edr_socle.purger_dernier_utilisateur_expire(session, t0 + timedelta(days=17))
        assert nb == 1
        session.refresh(sv1)
        session.refresh(sv2)
        assert sv1.dernier_utilisateur_id is None
        assert sv1.dernier_utilisateur_premiere_vue_le is None
        assert sv1.dernier_utilisateur_derniere_vue_le is None
        assert sv2.dernier_utilisateur_id == sacha.id

        # Effacement RGPD du salarie (suppression) -> efface les 3 colonnes
        supprimer_salarie_dans_transaction(session, sacha)
        session.commit()
        session.refresh(sv2)
        assert sv2.dernier_utilisateur_id is None
        assert sv2.dernier_utilisateur_premiere_vue_le is None
        assert sv2.dernier_utilisateur_derniere_vue_le is None

        # Coupure de l'option -> efface immediatement les observations et decisions utilisateur_different
        sv1.dernier_utilisateur_id = camille.id
        sv1.dernier_utilisateur_premiere_vue_le = t0
        sv1.dernier_utilisateur_derniere_vue_le = t0 + timedelta(days=8)
        dec = EdrDecision(
            source_id=src.id,
            id_edr="ep-040",
            genre="utilisateur_different",
            empreinte="emp-1",
            decision="ignore",
        )
        session.add(sv1)
        session.add(dec)
        session.commit()

        edr_socle.enregistrer_reglages(session, {"suivre_dernier_utilisateur": False})
        session.commit()
        session.refresh(sv1)
        assert sv1.dernier_utilisateur_id is None
        assert sv1.dernier_utilisateur_premiere_vue_le is None
        assert sv1.dernier_utilisateur_derniere_vue_le is None
        assert session.exec(select(EdrDecision).where(EdrDecision.genre == "utilisateur_different")).first() is None


def test_c25_et_c35_sync_sans_texte_brut_et_effacement_compte_nouvellement_ignore():
    eng = _engine_memoire()
    with Session(eng) as session:
        camille = _creer_salarie(session, prenom="Camille", nom="Exemple", matricule="ZZ-TEST-040")
        asset = _creer_materiel(session, identifiant="ZZ-TEST-PC-040", serie="SN-ZZ-040")
        edr_socle.enregistrer_reglages(
            session,
            {"actif": True, "mode": "api", "suivre_dernier_utilisateur": True},
        )
        session.commit()

        def _payload_ep(sam: str, display: str, last_u: str):
            return [
                {
                    "agent": {
                        "machine_id": "11111111-1111-1111-1111-111111111111",
                        "host_name": "ZZ-TEST-PC-040",
                        "serial_number": "SN-ZZ-040",
                        "last_user": last_u,
                        "active_directory": {
                            "user": {
                                "sam_account_name": sam,
                                "display_name": display,
                                "distinguished_name": "CN=SECRET,DC=exemple,DC=test",
                            }
                        },
                    },
                    "machine": {
                        "id": "11111111-1111-1111-1111-111111111111",
                        "last_day_seen": (datetime.utcnow() - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    },
                }
            ]

        conn = adapt.ConnecteurOAuthCurseur()
        index = edr_moteur.construire_index_salaries_actifs(session.exec(select(User)).all())
        c1 = conn.collecter(
            _ClientApiFaux(_payload_ep("ZZ-TEST-040", "Camille Exemple", "EXEMPLE\\ZZ-TEST-040")),
            client_id="cid",
            client_secret="csec",
            account_id="acc",
            lire_cves=False,
            lire_logiciels=False,
            suivre_dernier_utilisateur=True,
            comptes_ignores=edr_socle.comptes_ignores(session),
            index_salaries=index,
        )
        assert c1.machines[0].dernier_utilisateur_id == camille.id

        edr_import.enregistrer_cliche_api(
            session,
            c1.machines,
            nom_source="API EDR",
            cves_total=0,
            cves_ignorees=0,
            logiciels_total=0,
            sans_date=0,
            confirmer_disparitions=True,
            acteur="systeme",
            lire_cves=False,
            lire_logiciels=False,
            suivre_dernier_utilisateur=True,
        )
        session.commit()

        sv = session.exec(select(EdrSuivi)).one()
        assert sv.asset_id == asset.id
        assert sv.dernier_utilisateur_id == camille.id

        # C25 : aucun texte brut ni nom dans audit_log
        logs = " ".join((a.detail or "") for a in session.exec(select(AuditLog)).all())
        assert "Camille" not in logs
        assert "EXEMPLE\\ZZ-TEST-040" not in logs
        assert "CN=SECRET" not in logs

        # C35 : ajout du prefixe zz-test-* aux comptes ignores -> synchro suivante efface l'observation
        edr_socle.enregistrer_reglages(session, {"comptes_ignores": ["admin", "zz-test-*"]})
        session.commit()
        c2 = conn.collecter(
            _ClientApiFaux(_payload_ep("ZZ-TEST-040", "Camille Exemple", "EXEMPLE\\ZZ-TEST-040")),
            client_id="cid",
            client_secret="csec",
            account_id="acc",
            lire_cves=False,
            lire_logiciels=False,
            suivre_dernier_utilisateur=True,
            comptes_ignores=edr_socle.comptes_ignores(session),
            index_salaries=index,
        )
        assert c2.machines[0].dernier_utilisateur_id is None
        edr_import.enregistrer_cliche_api(
            session,
            c2.machines,
            nom_source="API EDR",
            cves_total=0,
            cves_ignorees=0,
            logiciels_total=0,
            sans_date=0,
            confirmer_disparitions=True,
            acteur="systeme",
            lire_cves=False,
            lire_logiciels=False,
            suivre_dernier_utilisateur=True,
        )
        session.commit()
        session.refresh(sv)
        assert sv.dernier_utilisateur_id is None
        assert sv.dernier_utilisateur_premiere_vue_le is None
        assert sv.dernier_utilisateur_derniere_vue_le is None


# --- C29, C30, C31, C32, C33, C34 : validation HTTP interne et /v1 ---

def test_c29_c30_c31_c32_validation_reglages_ecran_et_droits(monkeypatch):
    eng = _engine_memoire()
    monkeypatch.setattr(db, "engine", eng)
    monkeypatch.setattr(audit, "engine_annexe", eng)
    with Session(eng) as session:
        acc_it = _creer_compte(session, "admin-it", "informatique")
        acc_rh = _creer_compte(session, "user-rh", "rh")
        session.commit()
        session.refresh(acc_it)
        session.refresh(acc_rh)

    app.dependency_overrides[get_session] = _override_session_pour(eng)
    try:
        # Hors role informatique -> 404
        app.dependency_overrides[auth.get_current_account] = lambda: acc_rh
        st_rh, _ = _appeler_asgi("/edr/reglages", "PUT", {"seuil_dernier_utilisateur_jours": 10})
        assert st_rh == 404

        app.dependency_overrides[auth.get_current_account] = lambda: acc_it

        # C29 : seuil hors [1, 90]
        for invalide in (0, 91, -1, True):
            st, _ = _appeler_asgi("/edr/reglages", "PUT", {"seuil_dernier_utilisateur_jours": invalide})
            assert st == 422

        # C30 : conservation hors [1, 30]
        for invalide in (0, 31, -5, False):
            st, _ = _appeler_asgi("/edr/reglages", "PUT", {"conservation_dernier_utilisateur_jours": invalide})
            assert st == 422

        # C31 : comptes ignores invalides
        trop_de_motifs = [f"cpt-{i}" for i in range(51)]
        for invalide in (trop_de_motifs, ["a" * 65], ["*adm"], ["adm*1"], ["^svc.*$"], ["*"], [""]):
            st, _ = _appeler_asgi("/edr/reglages", "PUT", {"comptes_ignores": invalide})
            assert st == 422

        # C32 : activation sans confirmation serveur -> 422, rien ecrit
        st_no_conf, _ = _appeler_asgi("/edr/reglages", "PUT", {"suivre_dernier_utilisateur": True})
        assert st_no_conf == 422
        with Session(eng) as s:
            assert edr_socle.lire_reglages(s)["suivre_dernier_utilisateur"] is False

        st_false_conf, _ = _appeler_asgi(
            "/edr/reglages",
            "PUT",
            {"suivre_dernier_utilisateur": True, "confirmer_info_salaries_dernier_utilisateur": False},
        )
        assert st_false_conf == 422
        with Session(eng) as s:
            assert edr_socle.lire_reglages(s)["suivre_dernier_utilisateur"] is False

        # C32 : activation avec confirmation explicite -> 200
        st_ok, body_ok = _appeler_asgi(
            "/edr/reglages",
            "PUT",
            {"suivre_dernier_utilisateur": True, "confirmer_info_salaries_dernier_utilisateur": True},
        )
        assert st_ok == 200
        assert json.loads(body_ok)["suivre_dernier_utilisateur"] is True
    finally:
        app.dependency_overrides.clear()


def test_c33_c34_exclusion_v1_et_absence_observation(monkeypatch):
    eng = _engine_memoire()
    monkeypatch.setattr(db, "engine", eng)
    monkeypatch.setattr(audit, "engine_annexe", eng)
    with Session(eng) as session:
        acc_it = _creer_compte(session, "it-v1-test", "informatique")
        camille = _creer_salarie(session, prenom="Camille", nom="Exemple", matricule="ZZ-TEST-040")
        asset = _creer_materiel(session, identifiant="ZZ-TEST-PC-040", serie="SN-ZZ-040")
        src = EdrSource(nom="API EDR", mode="api", dernier_statut="ok")
        session.add(src)
        session.flush()
        sv = EdrSuivi(
            source_id=src.id,
            id_edr="ep-040",
            asset_id=asset.id,
            dernier_utilisateur_id=camille.id,
            dernier_utilisateur_premiere_vue_le=datetime(2026, 12, 1, 10, 0, 0),
            dernier_utilisateur_derniere_vue_le=datetime(2026, 12, 10, 10, 0, 0),
        )
        session.add(sv)
        tok_obj = ApiToken(
            nom="Jeton EDR test",
            prefixe="kikan_test_u",
            source="edr",
            token_hash="0" * 64,
            droits="edr_lecture,edr_ecriture",
            portee_globale=True,
            confirmation_requise=False,
            actif=True,
            cree_par="it-v1-test",
            responsable_id=int(acc_it.id),
            expire_le=date.today() + timedelta(days=30),
        )
        session.add(tok_obj)
        session.commit()
        session.refresh(tok_obj)
        sv_id = int(sv.id)

    auth_v1 = ApiAuth(
        token=tok_obj,
        scope=Scope(globale=True),
        droits=frozenset({"edr_lecture", "edr_ecriture"}),
    )

    app.dependency_overrides[get_session] = _override_session_pour(eng)
    try:
        app.dependency_overrides[apitoken.api_auth] = lambda: auth_v1

        # C33 : activation par /v1 refusee en 422
        st_act, _ = _appeler_asgi("/v1/edr/reglages", "PUT", {"suivre_dernier_utilisateur": True})
        assert st_act == 422
        with Session(eng) as s:
            assert edr_socle.lire_reglages(s)["suivre_dernier_utilisateur"] is False

        # Activer cote serveur puis verifier C34 (aucune observation en /v1)
        with Session(eng) as s:
            edr_socle.enregistrer_reglages(s, {"suivre_dernier_utilisateur": True})
            s.commit()

        for route in ("/v1/edr/reglages", "/v1/edr/sources", "/v1/edr/api/etat"):
            st_g, body_g = _appeler_asgi(route, "GET")
            assert st_g == 200
            txt = body_g.decode("utf-8")
            assert "Camille" not in txt
            assert "dernier_utilisateur_id" not in txt
            assert "utilisateur_reconnu" not in txt

        # C33 : coupure par /v1 autorisee (200) + effacement immediat des observations
        st_off, body_off = _appeler_asgi("/v1/edr/reglages", "PUT", {"suivre_dernier_utilisateur": False})
        assert st_off == 200
        assert json.loads(body_off)["suivre_dernier_utilisateur"] is False
        with Session(eng) as s:
            sv_apres = s.get(EdrSuivi, sv_id)
            assert sv_apres.dernier_utilisateur_id is None
            assert sv_apres.dernier_utilisateur_premiere_vue_le is None
            assert sv_apres.dernier_utilisateur_derniere_vue_le is None
    finally:
        app.dependency_overrides.clear()


def test_utilisateur_different_refuse_accepter_et_accepte_decisions_et_abandon_course(monkeypatch):
    from app import anti_flood

    eng = _engine_memoire()
    monkeypatch.setattr(db, "engine", eng)
    monkeypatch.setattr(audit, "engine_annexe", eng)
    monkeypatch.setattr(anti_flood, "consommer", lambda *a, **kw: True)
    with Session(eng) as session:
        acc_it = _creer_compte(session, "it-dec", "informatique")
        acc_rh = _creer_compte(session, "rh-dec", "rh")
        camille = _creer_salarie(session, prenom="Camille", nom="Exemple", matricule="ZZ-TEST-040")
        asset = _creer_materiel(session, identifiant="ZZ-TEST-PC-040", serie="SN-ZZ-040")
        edr_socle.enregistrer_reglages(
            session, {"actif": True, "mode": "api", "suivre_dernier_utilisateur": True}
        )
        t0 = datetime(2026, 12, 1, 10, 0, 0)
        src = EdrSource(nom="API EDR", mode="api", derniere_lecture_le=t0 + timedelta(days=10), dernier_statut="ok")
        session.add(src)
        session.flush()
        session.add(
            EdrMachine(
                source_id=src.id,
                id_edr="ep-040",
                nom_hote="ZZ-TEST-PC-040",
                numero_serie="SN-ZZ-040",
                derniere_vue_le=t0 + timedelta(days=10),
            )
        )
        session.add(
            EdrSuivi(
                source_id=src.id,
                id_edr="ep-040",
                asset_id=asset.id,
                dernier_utilisateur_id=camille.id,
                dernier_utilisateur_premiere_vue_le=t0,
                dernier_utilisateur_derniere_vue_le=t0 + timedelta(days=10),
            )
        )
        session.commit()
        session.refresh(acc_it)
        session.refresh(acc_rh)

        # Course : coupure pendant une synchro en cours -> abandon detecte
        avant_sync = edr_socle.lire_reglages(session)
        edr_socle.enregistrer_reglages(session, {"suivre_dernier_utilisateur": False})
        raison, _act = edr_sync._detecter_abandon(session, avant_sync, src.id)
        assert raison == "reglages_modifies"
        session.rollback()
        session.refresh(acc_it)
        session.refresh(acc_rh)

        ch = edr_changements.calculer_changements(session, Scope(globale=True), maintenant=t0 + timedelta(days=10))
        prop = next(p for p in ch.propositions if p.genre == "utilisateur_different")

    app.dependency_overrides[get_session] = _override_session_pour(eng)
    try:
        # Hors role informatique -> 404
        app.dependency_overrides[auth.get_current_account] = lambda: acc_rh
        st_rh, _ = _appeler_asgi("/edr/changements", "GET")
        assert st_rh == 404

        app.dependency_overrides[auth.get_current_account] = lambda: acc_it

        # Accepter sur utilisateur_different -> 422 (aucune affectation modifiee par l'EDR)
        st_acc, _ = _appeler_asgi(
            "/edr/changements/accepter",
            "POST",
            {
                "lignes": [
                    {
                        "source_id": prop.source_id,
                        "id_edr": prop.id_edr,
                        "genre": "utilisateur_different",
                        "empreinte_acceptation": prop.empreinte_acceptation,
                    }
                ]
            },
        )
        assert st_acc == 422

        # Decisions (plus_tard / ignore) autorisees
        st_dec, _ = _appeler_asgi(
            "/edr/changements/plus-tard",
            "POST",
            {
                "lignes": [
                    {
                        "source_id": prop.source_id,
                        "id_edr": prop.id_edr,
                        "genre": "utilisateur_different",
                        "empreinte": prop.empreinte,
                    }
                ]
            },
        )
        assert st_dec == 200
    finally:
        app.dependency_overrides.clear()


# --- Corrections relecture Codync (points 1 a 5) ---

def test_p1_date_observation_derniere_vue_figee_machine_eteinte_40_jours():
    eng = _engine_memoire()
    with Session(eng) as session:
        alex = _creer_salarie(session, prenom="Alex", nom="Demo", matricule="ZZ-TEST-001")
        camille = _creer_salarie(session, prenom="Camille", nom="Exemple", matricule="ZZ-TEST-040")
        asset = _creer_materiel(
            session, identifiant="ZZ-TEST-PC-040", serie="SN-ZZ-040", attributaire=alex
        )
        edr_socle.enregistrer_reglages(
            session,
            {
                "actif": True,
                "mode": "api",
                "suivre_dernier_utilisateur": True,
                "seuil_dernier_utilisateur_jours": 7,
                "conservation_dernier_utilisateur_jours": 30,
            },
        )
        session.commit()

        t0 = datetime(2026, 12, 1, 10, 0, 0)
        machine_figee = edr_import.MachineLue(
            id_edr="ep-eteinte",
            nom_hote="ZZ-TEST-PC-040",
            numero_serie="SN-ZZ-040",
            uuid_materiel=None,
            os_nom="Windows 11",
            derniere_vue_le=t0,
            cves=(),
            logiciels=(),
            dernier_utilisateur_id=camille.id,
        )

        # 10 lectures sur 40 jours (t0, t0+4j, ..., t0+36j, t0+40j), derniere_vue_le figee a t0
        for i in range(11):
            t_lec = t0 + timedelta(days=i * 4)
            edr_import.enregistrer_cliche_api(
                session,
                [machine_figee],
                nom_source="API EDR",
                cves_total=0,
                cves_ignorees=0,
                logiciels_total=0,
                sans_date=0,
                confirmer_disparitions=True,
                acteur="systeme",
                lire_cves=False,
                lire_logiciels=False,
                suivre_dernier_utilisateur=True,
                maintenant=t_lec,
            )
            session.commit()
            sv = session.exec(select(EdrSuivi).where(EdrSuivi.id_edr == "ep-eteinte")).one()
            ch = edr_changements.calculer_changements(session, Scope(globale=True), maintenant=t_lec)
            assert not any(p.genre == "utilisateur_different" for p in ch.propositions)
            if i * 4 <= 30:
                assert sv.dernier_utilisateur_id == camille.id
                assert sv.dernier_utilisateur_premiere_vue_le == t0
                assert sv.dernier_utilisateur_derniere_vue_le == t0
                if i == 0:
                    # Decision utilisateur_different posee pendant la fenetre : devra etre effacee a l'echeance
                    session.add(
                        EdrDecision(
                            source_id=sv.source_id,
                            id_edr="ep-eteinte",
                            genre="utilisateur_different",
                            empreinte="emp-figee",
                            decision="ignore",
                        )
                    )
                    session.commit()
            else:
                assert sv.dernier_utilisateur_id is None
                assert sv.dernier_utilisateur_premiere_vue_le is None
                assert sv.dernier_utilisateur_derniere_vue_le is None
                assert (
                    session.exec(
                        select(EdrDecision).where(
                            EdrDecision.id_edr == "ep-eteinte",
                            EdrDecision.genre == "utilisateur_different",
                        )
                    ).first()
                    is None
                )

        # Si derniere_vue_le est absente (None), rien n'est garde et une observation existante + decision sont effacees
        t1 = t0 + timedelta(days=50)
        machine_ok = edr_import.MachineLue(
            id_edr="ep-eteinte",
            nom_hote="ZZ-TEST-PC-040",
            numero_serie="SN-ZZ-040",
            uuid_materiel=None,
            os_nom="Windows 11",
            derniere_vue_le=t1,
            cves=(),
            logiciels=(),
            dernier_utilisateur_id=camille.id,
        )
        edr_import.enregistrer_cliche_api(
            session,
            [machine_ok],
            nom_source="API EDR",
            cves_total=0,
            cves_ignorees=0,
            logiciels_total=0,
            sans_date=0,
            confirmer_disparitions=True,
            acteur="systeme",
            suivre_dernier_utilisateur=True,
            maintenant=t1,
        )
        session.commit()
        sv = session.exec(select(EdrSuivi).where(EdrSuivi.id_edr == "ep-eteinte")).one()
        assert sv.dernier_utilisateur_id == camille.id
        session.add(
            EdrDecision(
                source_id=sv.source_id,
                id_edr="ep-eteinte",
                genre="utilisateur_different",
                empreinte="emp-sans-date",
                decision="ignore",
            )
        )
        session.commit()

        machine_sans_date = edr_import.MachineLue(
            id_edr="ep-eteinte",
            nom_hote="ZZ-TEST-PC-040",
            numero_serie="SN-ZZ-040",
            uuid_materiel=None,
            os_nom="Windows 11",
            derniere_vue_le=None,
            cves=(),
            logiciels=(),
            dernier_utilisateur_id=camille.id,
        )
        edr_import.enregistrer_cliche_api(
            session,
            [machine_sans_date],
            nom_source="API EDR",
            cves_total=0,
            cves_ignorees=0,
            logiciels_total=0,
            sans_date=1,
            confirmer_disparitions=True,
            acteur="systeme",
            suivre_dernier_utilisateur=True,
            maintenant=t1 + timedelta(days=1),
        )
        session.commit()
        session.refresh(sv)
        assert sv.dernier_utilisateur_id is None
        assert sv.dernier_utilisateur_premiere_vue_le is None
        assert sv.dernier_utilisateur_derniere_vue_le is None
        assert (
            session.exec(
                select(EdrDecision).where(
                    EdrDecision.id_edr == "ep-eteinte",
                    EdrDecision.genre == "utilisateur_different",
                )
            ).first()
            is None
        )


def test_p2_homonyme_sorti_refuse_moteur_et_sync(monkeypatch):
    eng = _engine_memoire()
    monkeypatch.setattr(db, "engine", eng)
    monkeypatch.setattr(edr_sync, "engine", eng)
    monkeypatch.setattr(audit, "engine_annexe", eng)
    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "edr.exemple.test")
    monkeypatch.setenv("KIKAN_EDR_CLIENT_ID", "cid-demo")
    monkeypatch.setenv("KIKAN_EDR_CLIENT_SECRET", "csec-demo")
    monkeypatch.setenv("KIKAN_EDR_ACCOUNT_ID", "acc-demo")
    with Session(eng) as session:
        actif = _creer_salarie(session, prenom="Camille", nom="Exemple", matricule="ZZ-TEST-ACTIF", statut="actif")
        sorti = _creer_salarie(
            session,
            prenom="Camille",
            nom="Exemple",
            matricule="ZZ-TEST-SORTI",
            statut="sorti",
            date_sortie=date(2026, 6, 1),
        )
        _creer_materiel(session, identifiant="ZZ-TEST-PC-042", serie="SN-ZZ-042")
        edr_socle.enregistrer_reglages(
            session,
            {
                "actif": True,
                "mode": "api",
                "url_api": "https://edr.exemple.test",
                "suivre_dernier_utilisateur": True,
            },
        )
        session.commit()

        # Moteur : actif + sorti homonymes -> refuse par nom affiche
        idx = edr_moteur.construire_index_salaries_actifs([actif, sorti])
        assert (
            edr_moteur.resoudre_salarie_edr(
                sam_account_name=None,
                last_user=None,
                display_name="Camille Exemple",
                index=idx,
                comptes_ignores=(),
            )
            is None
        )
        # Matricule de l'actif reste reconnu
        assert (
            edr_moteur.resoudre_salarie_edr(
                sam_account_name="ZZ-TEST-ACTIF",
                last_user=None,
                display_name="Camille Exemple",
                index=idx,
                comptes_ignores=(),
            )
            == actif.id
        )

    # Cycle edr_sync : ne doit pas filtrer sur statut == actif avant construire_index_salaries_actifs
    t_now = datetime.utcnow().replace(microsecond=0)

    class _ConnecteurHomonyme:
        liste_blanche = adapt.LISTE_BLANCHE

        def collecter(self, client, **kwargs):
            idx_recu = kwargs.get("index_salaries")
            uid = edr_moteur.resoudre_salarie_edr(
                sam_account_name=None,
                last_user=None,
                display_name="Camille Exemple",
                index=idx_recu,
                comptes_ignores=kwargs.get("comptes_ignores") or (),
            )
            return adapt.CollecteEdrApi(
                machines=[
                    edr_import.MachineLue(
                        id_edr="ep-homo",
                        nom_hote="ZZ-TEST-PC-042",
                        numero_serie="SN-ZZ-042",
                        uuid_materiel=None,
                        os_nom="Windows 11",
                        derniere_vue_le=t_now,
                        cves=(),
                        logiciels=(),
                        dernier_utilisateur_id=uid,
                    )
                ],
                cves_total=0,
                cves_ignorees=0,
                logiciels_total=0,
                sans_date=0,
                etat_cves="non_lue",
                etat_logiciels="non_lue",
            )

    res = edr_sync._executer_cycle_sans_session_ouverte(
        acteur="systeme",
        confirmer_disparitions=True,
        action_audit="edr_api_sync",
        ip=None,
        connecteur=_ConnecteurHomonyme(),
    )
    assert res["statut"] == "ok"
    with Session(eng) as session:
        sv = session.exec(select(EdrSuivi).where(EdrSuivi.id_edr == "ep-homo")).one()
        assert sv.dernier_utilisateur_id is None


def test_p3_verrouillage_users_for_key_share_avant_edr_machines_et_salarie_supprime():
    from sqlalchemy import event
    from sqlalchemy.dialects import postgresql

    eng = _engine_memoire()
    with Session(eng) as session:
        u1 = _creer_salarie(session, prenom="Alex", nom="Demo", matricule="ZZ-TEST-001")
        u2 = _creer_salarie(session, prenom="Camille", nom="Exemple", matricule="ZZ-TEST-002")
        _creer_materiel(session, identifiant="ZZ-TEST-PC-043", serie="SN-ZZ-043")
        _creer_materiel(session, identifiant="ZZ-TEST-PC-044", serie="SN-ZZ-044")
        edr_socle.enregistrer_reglages(
            session,
            {"actif": True, "mode": "api", "suivre_dernier_utilisateur": True},
        )
        session.commit()

        t_now = datetime(2026, 12, 10, 10, 0, 0)
        machines = [
            edr_import.MachineLue(
                id_edr="ep-p3-1",
                nom_hote="ZZ-TEST-PC-043",
                numero_serie="SN-ZZ-043",
                uuid_materiel=None,
                os_nom="Windows 11",
                derniere_vue_le=t_now,
                cves=(),
                logiciels=(),
                dernier_utilisateur_id=u2.id,
            ),
            edr_import.MachineLue(
                id_edr="ep-p3-2",
                nom_hote="ZZ-TEST-PC-044",
                numero_serie="SN-ZZ-044",
                uuid_materiel=None,
                os_nom="Windows 11",
                derniere_vue_le=t_now,
                cves=(),
                logiciels=(),
                dernier_utilisateur_id=999999,  # salarie supprime entre-temps
            ),
        ]

        requetes: list[str] = []

        def _cap(conn, cursor, statement, parameters, context, executemany):
            requetes.append(" ".join(statement.split()))

        event.listen(eng, "before_cursor_execute", _cap)
        try:
            statut, _compte, _alerte = edr_import.enregistrer_cliche_api(
                session,
                machines,
                nom_source="API EDR",
                cves_total=0,
                cves_ignorees=0,
                logiciels_total=0,
                sans_date=0,
                confirmer_disparitions=True,
                acteur="systeme",
                suivre_dernier_utilisateur=True,
                maintenant=t_now,
            )
            session.commit()
        finally:
            event.remove(eng, "before_cursor_execute", _cap)

        assert statut == "ok"
        idx_users = next(
            (i for i, q in enumerate(requetes) if "FROM users" in q and "ORDER BY users.id" in q),
            None,
        )
        idx_machines = next(
            (i for i, q in enumerate(requetes) if "FROM edr_machines" in q and "ORDER BY edr_machines.id" in q),
            None,
        )
        assert idx_users is not None, f"Requete users ORDER BY id absente : {requetes}"
        assert idx_machines is not None
        assert idx_users < idx_machines, "users doit etre verrouille AVANT edr_machines"

        # Salarie supprime (999999) ignore sans erreur, salarie actif (u2) garde
        sv1 = session.exec(select(EdrSuivi).where(EdrSuivi.id_edr == "ep-p3-1")).one()
        sv2 = session.exec(select(EdrSuivi).where(EdrSuivi.id_edr == "ep-p3-2")).one()
        assert sv1.dernier_utilisateur_id == u2.id
        assert sv2.dernier_utilisateur_id is None

        # Verification SQL PostgreSQL FOR KEY SHARE sur le helper
        stmt_pg = edr_import._requete_verrou_salaries_edr([u2.id, u1.id])
        sql_pg = str(stmt_pg.compile(dialect=postgresql.dialect()))
        assert "FOR KEY SHARE" in sql_pg
        assert "ORDER BY users.id" in sql_pg


def test_p4_donnees_restantes_asset_id_vide_et_suppression_decision_rgpd_expiration():
    eng = _engine_memoire()
    with Session(eng) as session:
        camille = _creer_salarie(session, prenom="Camille", nom="Exemple", matricule="ZZ-TEST-040")
        sacha = _creer_salarie(session, prenom="Sacha", nom="Fictif", matricule="ZZ-TEST-041")
        lou = _creer_salarie(session, prenom="Lou", nom="Test", matricule="ZZ-TEST-042")
        a1 = _creer_materiel(session, identifiant="ZZ-TEST-PC-040", serie="SN-ZZ-040")
        a2 = _creer_materiel(session, identifiant="ZZ-TEST-PC-041", serie="SN-ZZ-041")
        edr_socle.enregistrer_reglages(
            session,
            {
                "actif": True,
                "mode": "api",
                "suivre_dernier_utilisateur": True,
                "conservation_dernier_utilisateur_jours": 10,
            },
        )
        t0 = datetime(2026, 12, 1, 10, 0, 0)
        src = EdrSource(nom="API EDR", mode="api", derniere_lecture_le=t0, dernier_statut="ok")
        session.add(src)
        session.flush()

        # 4a : suivi non rattache (asset_id=None) avec observation + decision utilisateur_different
        sv_detache = EdrSuivi(
            source_id=src.id,
            id_edr="ep-detache",
            asset_id=None,
            dernier_utilisateur_id=camille.id,
            dernier_utilisateur_premiere_vue_le=t0,
            dernier_utilisateur_derniere_vue_le=t0 + timedelta(days=2),
        )
        dec_detache = EdrDecision(
            source_id=src.id,
            id_edr="ep-detache",
            genre="utilisateur_different",
            empreinte="emp-det",
            decision="ignore",
        )
        dec_autre_genre = EdrDecision(
            source_id=src.id,
            id_edr="ep-detache",
            genre="nom_change",
            empreinte="emp-nom",
            decision="ignore",
        )

        # 4b : effacement RGPD d'un salarie (sacha)
        sv_rgpd = EdrSuivi(
            source_id=src.id,
            id_edr="ep-rgpd",
            asset_id=a1.id,
            dernier_utilisateur_id=sacha.id,
            dernier_utilisateur_premiere_vue_le=t0,
            dernier_utilisateur_derniere_vue_le=t0 + timedelta(days=2),
        )
        dec_rgpd = EdrDecision(
            source_id=src.id,
            id_edr="ep-rgpd",
            genre="utilisateur_different",
            empreinte="emp-rgpd",
            decision="ignore",
        )
        dec_rgpd_autre = EdrDecision(
            source_id=src.id,
            id_edr="ep-rgpd",
            genre="nom_change",
            empreinte="emp-rgpd-nom",
            decision="ignore",
        )

        # 4c : expiration (lou)
        sv_exp = EdrSuivi(
            source_id=src.id,
            id_edr="ep-exp",
            asset_id=a2.id,
            dernier_utilisateur_id=lou.id,
            dernier_utilisateur_premiere_vue_le=t0,
            dernier_utilisateur_derniere_vue_le=t0 + timedelta(days=1),
        )
        dec_exp = EdrDecision(
            source_id=src.id,
            id_edr="ep-exp",
            genre="utilisateur_different",
            empreinte="emp-exp",
            decision="ignore",
        )
        session.add_all([sv_detache, dec_detache, dec_autre_genre, sv_rgpd, dec_rgpd, dec_rgpd_autre, sv_exp, dec_exp])
        session.commit()

        # 4a : lecture EDR -> asset_id vide efface observation + decision utilisateur_different (garde nom_change)
        edr_import._mettre_a_jour_dernier_utilisateur_suivis(
            session,
            int(src.id),
            [
                edr_import.MachineLue(
                    id_edr="ep-detache",
                    nom_hote="ZZ-TEST-DET",
                    numero_serie=None,
                    uuid_materiel=None,
                    os_nom="Windows 11",
                    derniere_vue_le=t0 + timedelta(days=3),
                    cves=(),
                    logiciels=(),
                    dernier_utilisateur_id=camille.id,
                )
            ],
            t0 + timedelta(days=3),
        )
        session.commit()
        session.refresh(sv_detache)
        assert sv_detache.dernier_utilisateur_id is None
        assert sv_detache.dernier_utilisateur_premiere_vue_le is None
        assert sv_detache.dernier_utilisateur_derniere_vue_le is None
        assert (
            session.exec(
                select(EdrDecision).where(
                    EdrDecision.id_edr == "ep-detache",
                    EdrDecision.genre == "utilisateur_different",
                )
            ).first()
            is None
        )
        assert (
            session.exec(
                select(EdrDecision).where(
                    EdrDecision.id_edr == "ep-detache",
                    EdrDecision.genre == "nom_change",
                )
            ).first()
            is not None
        )

        # 4b : effacement RGPD de sacha -> supprime observation + decision utilisateur_different (garde nom_change)
        supprimer_salarie_dans_transaction(session, sacha)
        session.commit()
        session.refresh(sv_rgpd)
        assert sv_rgpd.dernier_utilisateur_id is None
        assert (
            session.exec(
                select(EdrDecision).where(
                    EdrDecision.id_edr == "ep-rgpd",
                    EdrDecision.genre == "utilisateur_different",
                )
            ).first()
            is None
        )
        assert (
            session.exec(
                select(EdrDecision).where(
                    EdrDecision.id_edr == "ep-rgpd",
                    EdrDecision.genre == "nom_change",
                )
            ).first()
            is not None
        )

        # 4c : expiration -> supprime observation + decision utilisateur_different
        nb = edr_socle.purger_dernier_utilisateur_expire(session, t0 + timedelta(days=20))
        assert nb == 1
        session.refresh(sv_exp)
        assert sv_exp.dernier_utilisateur_id is None
        assert (
            session.exec(
                select(EdrDecision).where(
                    EdrDecision.id_edr == "ep-exp",
                    EdrDecision.genre == "utilisateur_different",
                )
            ).first()
            is None
        )


def test_p5_statuts_materiel_admissibles_remise_echange_et_non_restitue_reforme():
    eng = _engine_memoire()
    with Session(eng) as session:
        alex = _creer_salarie(session, prenom="Alex", nom="Demo", matricule="ZZ-TEST-001")
        camille = _creer_salarie(session, prenom="Camille", nom="Exemple", matricule="ZZ-TEST-040")

        a_stock = _creer_materiel(session, identifiant="ZZ-PC-STK", serie="SN-STK", statut=AssetStatus.stock)
        a_rendu = _creer_materiel(session, identifiant="ZZ-PC-RND", serie="SN-RND", statut=AssetStatus.rendu)
        a_affecte = _creer_materiel(
            session, identifiant="ZZ-PC-AFF", serie="SN-AFF", statut=AssetStatus.affecte, attributaire=alex
        )
        a_non_rest = _creer_materiel(
            session, identifiant="ZZ-PC-NR", serie="SN-NR", statut=AssetStatus.non_restitue
        )
        a_reforme = _creer_materiel(session, identifiant="ZZ-PC-REF", serie="SN-REF", statut=AssetStatus.reforme)

        edr_socle.enregistrer_reglages(
            session,
            {
                "actif": True,
                "mode": "api",
                "suivre_dernier_utilisateur": True,
                "seuil_dernier_utilisateur_jours": 7,
            },
        )
        session.commit()

        t0 = datetime(2026, 12, 1, 10, 0, 0)
        t1 = t0 + timedelta(days=8)

        def _machines(dt):
            return [
                edr_import.MachineLue(
                    id_edr=f"ep-{s}",
                    nom_hote=f"ZZ-PC-{s}",
                    numero_serie=f"SN-{s}",
                    uuid_materiel=None,
                    os_nom="Windows 11",
                    derniere_vue_le=dt,
                    cves=(),
                    logiciels=(),
                    dernier_utilisateur_id=camille.id,
                )
                for s in ("STK", "RND", "AFF", "NR", "REF")
            ]

        for dt in (t0, t1):
            edr_import.enregistrer_cliche_api(
                session,
                _machines(dt),
                nom_source="API EDR",
                cves_total=0,
                cves_ignorees=0,
                logiciels_total=0,
                sans_date=0,
                confirmer_disparitions=True,
                acteur="systeme",
                suivre_dernier_utilisateur=True,
                maintenant=dt,
            )
            session.commit()

        suivis = {sv.id_edr: sv for sv in session.exec(select(EdrSuivi)).all()}
        # Admissibles : stock, rendu (remise), affecte avec attributaire (echange)
        assert suivis["ep-STK"].dernier_utilisateur_id == camille.id
        assert suivis["ep-RND"].dernier_utilisateur_id == camille.id
        assert suivis["ep-AFF"].dernier_utilisateur_id == camille.id
        # Refuses : non_restitue, reforme -> rien garde en base
        assert suivis["ep-NR"].dernier_utilisateur_id is None
        assert suivis["ep-REF"].dernier_utilisateur_id is None

        ch = edr_changements.calculer_changements(session, Scope(globale=True), maintenant=t1)
        props = {p.id_edr: p for p in ch.propositions if p.genre == "utilisateur_different"}
        assert set(props.keys()) == {"ep-STK", "ep-RND", "ep-AFF"}
        assert props["ep-STK"].asset_statut == "stock"
        assert props["ep-RND"].asset_statut == "rendu"
        assert props["ep-AFF"].asset_statut == "affecte"
        assert "ep-NR" not in props
        assert "ep-REF" not in props

        # Meme si une observation etait deja presente en base sur un materiel non_restitue, calculer_changements ne la propose pas
        sv_nr = suivis["ep-NR"]
        sv_nr.dernier_utilisateur_id = camille.id
        sv_nr.dernier_utilisateur_premiere_vue_le = t0
        sv_nr.dernier_utilisateur_derniere_vue_le = t1
        session.add(sv_nr)
        session.commit()
        ch2 = edr_changements.calculer_changements(session, Scope(globale=True), maintenant=t1)
        assert not any(p.genre == "utilisateur_different" and p.asset_id == a_non_rest.id for p in ch2.propositions)
        assert a_stock.id and a_rendu.id and a_affecte.id and a_reforme.id


# --- Retouches finales etape 7 (lots IN, decision A->B, matricule contradictoire) ---

def test_retouche_a_supprimer_decisions_utilisateur_different_en_lots():
    eng = _engine_memoire()
    with Session(eng) as session:
        src = EdrSource(nom="API EDR", mode="api", dernier_statut="ok")
        session.add(src)
        session.flush()
        for idx in (0, 499, 500, 549):
            session.add(
                EdrDecision(
                    source_id=src.id,
                    id_edr=f"ep-lot-{idx:04d}",
                    genre="utilisateur_different",
                    empreinte=f"emp-{idx}",
                    decision="ignore",
                )
            )
        # Decision d'un autre genre : ne doit pas etre touchee
        session.add(
            EdrDecision(
                source_id=src.id,
                id_edr="ep-lot-0000",
                genre="plus_vue",
                empreinte="emp-autre",
                decision="ignore",
            )
        )
        session.commit()

        tailles_delete: list[int] = []

        def _ecouter(conn, cursor, statement, parameters, context, executemany):
            if "DELETE FROM edr_decisions" in statement:
                n = len(parameters) if isinstance(parameters, (list, tuple, dict)) else 0
                tailles_delete.append(n)

        sa.event.listen(eng, "before_cursor_execute", _ecouter)
        try:
            paires = [(src.id, f"ep-lot-{i:04d}") for i in range(550)]
            nb = edr_socle.supprimer_decisions_utilisateur_different(session, paires)
            session.commit()
        finally:
            sa.event.remove(eng, "before_cursor_execute", _ecouter)

        assert nb == 4
        assert len(tailles_delete) >= 2
        assert all(n <= 510 for n in tailles_delete)
        restantes = session.exec(select(EdrDecision)).all()
        assert len(restantes) == 1
        assert restantes[0].genre == "plus_vue"


def test_retouche_b_changement_utilisateur_a_vers_b_supprime_decision_a_mais_meme_user_la_garde():
    eng = _engine_memoire()
    with Session(eng) as session:
        alex = _creer_salarie(session, prenom="Alex", nom="Demo", matricule="ZZ-TEST-B1")
        user_a = _creer_salarie(session, prenom="Camille", nom="Un", matricule="ZZ-TEST-B2")
        user_b = _creer_salarie(session, prenom="Dominique", nom="Deux", matricule="ZZ-TEST-B3")
        _creer_materiel(session, identifiant="ZZ-PC-AB", serie="SN-AB", attributaire=alex)
        edr_socle.enregistrer_reglages(
            session,
            {
                "actif": True,
                "mode": "api",
                "suivre_dernier_utilisateur": True,
                "seuil_dernier_utilisateur_jours": 7,
                "conservation_dernier_utilisateur_jours": 30,
            },
        )
        session.commit()

        t0 = datetime(2026, 12, 1, 10, 0, 0)

        def _sync(uid: int, dt: datetime):
            m = edr_import.MachineLue(
                id_edr="ep-ab",
                nom_hote="ZZ-PC-AB",
                numero_serie="SN-AB",
                uuid_materiel=None,
                os_nom="Windows 11",
                derniere_vue_le=dt,
                cves=(),
                logiciels=(),
                dernier_utilisateur_id=uid,
            )
            edr_import.enregistrer_cliche_api(
                session,
                [m],
                nom_source="API EDR",
                cves_total=0,
                cves_ignorees=0,
                logiciels_total=0,
                sans_date=0,
                confirmer_disparitions=True,
                acteur="systeme",
                suivre_dernier_utilisateur=True,
                maintenant=dt,
            )
            session.commit()

        # Observation de A puis pose d'une decision utilisateur_different pour A
        _sync(user_a.id, t0)
        sv = session.exec(select(EdrSuivi).where(EdrSuivi.id_edr == "ep-ab")).one()
        assert sv.dernier_utilisateur_id == user_a.id
        session.add(
            EdrDecision(
                source_id=sv.source_id,
                id_edr="ep-ab",
                genre="utilisateur_different",
                empreinte="emp-user-a",
                decision="ignore",
            )
        )
        session.commit()

        # Nouvelle observation du MEME utilisateur A : la decision ne doit PAS etre supprimee
        _sync(user_a.id, t0 + timedelta(days=2))
        dec_meme = session.exec(
            select(EdrDecision).where(
                EdrDecision.id_edr == "ep-ab",
                EdrDecision.genre == "utilisateur_different",
            )
        ).first()
        assert dec_meme is not None
        assert dec_meme.empreinte == "emp-user-a"

        # Passage a un autre utilisateur B : la decision de A doit etre supprimee
        _sync(user_b.id, t0 + timedelta(days=4))
        session.refresh(sv)
        assert sv.dernier_utilisateur_id == user_b.id
        dec_apres = session.exec(
            select(EdrDecision).where(
                EdrDecision.id_edr == "ep-ab",
                EdrDecision.genre == "utilisateur_different",
            )
        ).first()
        assert dec_apres is None


def test_retouche_c_matricule_sorti_ou_ambigu_ne_bascule_pas_sur_nom_affiche():
    from types import SimpleNamespace

    index = edr_moteur.construire_index_salaries_actifs(
        [
            SimpleNamespace(id=1, matricule="ZZ-SORTI-01", prenom="Ancien", nom="Salarie", statut="sorti"),
            SimpleNamespace(id=2, matricule="ZZ-ACTIF-01", prenom="Camille", nom="Exemple", statut="actif"),
            SimpleNamespace(id=3, matricule="ZZ-DUP-01", prenom="Alpha", nom="Doublon", statut="actif"),
            SimpleNamespace(id=4, matricule="ZZ-DUP-01", prenom="Beta", nom="Doublon", statut="actif"),
            SimpleNamespace(id=5, matricule="ZZ-ACTIF-02", prenom="Dominique", nom="Unique", statut="actif"),
        ]
    )
    # Matricule d'un salarie sorti : resultat definitif None, pas de bascule sur display_name
    assert (
        edr_moteur.resoudre_salarie_edr(
            sam_account_name="CORP\\ZZ-SORTI-01",
            last_user=None,
            display_name="Camille Exemple",
            index=index,
            comptes_ignores=(),
        )
        is None
    )
    # Matricule ambigu : resultat definitif None, pas de bascule sur display_name
    assert (
        edr_moteur.resoudre_salarie_edr(
            sam_account_name="ZZ-DUP-01",
            last_user=None,
            display_name="Dominique Unique",
            index=index,
            comptes_ignores=(),
        )
        is None
    )
    # Login inconnu (absent de par_matricule) : bascule normale sur display_name
    assert (
        edr_moteur.resoudre_salarie_edr(
            sam_account_name="login_hors_matricule",
            last_user=None,
            display_name="Camille Exemple",
            index=index,
            comptes_ignores=(),
        )
        == 2
    )


# --- Corrections second avis T2 (points 1 a 3) ---


def test_t2_p1_portee_salarie_reconnu_et_attributaire_hors_entite(monkeypatch):
    from app import anti_flood
    from app.models import utcnow
    from app.scope import scope_dep

    eng = _engine_memoire()
    monkeypatch.setattr(db, "engine", eng)
    monkeypatch.setattr(audit, "engine_annexe", eng)
    monkeypatch.setattr(anti_flood, "consommer", lambda *a, **kw: True)
    t_now = utcnow() - timedelta(hours=1)
    t0 = t_now - timedelta(days=10)

    with Session(eng) as session:
        ent_a = Entite(code="ZZ-ENT-A", nom="Entite Alpha")
        ent_b = Entite(code="ZZ-ENT-B", nom="Entite Beta")
        session.add_all([ent_a, ent_b])
        session.flush()

        acc_it = Account(
            username="zz-it-portee",
            password_hash=hash_password("MotDePasse-Test-1234!"),
            role="informatique",
            actif=True,
        )
        session.add(acc_it)

        user_a = _creer_salarie(
            session, prenom="Alice", nom="EntiteAlpha", matricule="ZZ-MAT-A", entite_id=ent_a.id
        )
        user_b = User(
            id=900123,
            prenom="Benoit",
            nom="EntiteBeta",
            matricule="ZZ-MAT-B",
            email="benoit.entitebeta@exemple.test",
            statut="actif",
            entite_id=ent_b.id,
        )
        holder_b = User(
            id=900456,
            prenom="Celine",
            nom="DetenteurBeta",
            matricule="ZZ-MAT-HB",
            email="celine.detenteurbeta@exemple.test",
            statut="actif",
            entite_id=ent_b.id,
        )
        session.add_all([user_b, holder_b])
        session.flush()

        # Cas 1 : materiel en A, salarie reconnu en B
        asset_1 = _creer_materiel(
            session, identifiant="ZZ-PC-A1", serie="ZZ-SN-A1", statut=AssetStatus.stock, entite_id=ent_a.id
        )
        # Cas 2 : materiel en A, attributaire actuel en B, salarie reconnu en A
        asset_2 = _creer_materiel(
            session,
            identifiant="ZZ-PC-A2",
            serie="ZZ-SN-A2",
            statut=AssetStatus.affecte,
            entite_id=ent_a.id,
            attributaire=holder_b,
        )

        edr_socle.enregistrer_reglages(
            session,
            {
                "actif": True,
                "mode": "api",
                "suivre_dernier_utilisateur": True,
                "seuil_dernier_utilisateur_jours": 7,
                "conservation_dernier_utilisateur_jours": 30,
            },
        )
        src = EdrSource(nom="ZZ-TEST-PORTEE", mode="api", derniere_lecture_le=t_now, dernier_statut="ok")
        session.add(src)
        session.flush()

        for id_edr, nom_hote, sn, asset_obj, reconnu in [
            ("ep-rec-b", "ZZ-PC-A1", "ZZ-SN-A1", asset_1, user_b),
            ("ep-attr-b", "ZZ-PC-A2", "ZZ-SN-A2", asset_2, user_a),
        ]:
            session.add(
                EdrMachine(
                    source_id=src.id,
                    id_edr=id_edr,
                    nom_hote=nom_hote,
                    numero_serie=sn,
                    os_type="desktop",
                    derniere_vue_le=t_now,
                )
            )
            session.add(
                EdrSuivi(
                    source_id=src.id,
                    id_edr=id_edr,
                    asset_id=asset_obj.id,
                    dernier_utilisateur_id=reconnu.id,
                    dernier_utilisateur_premiere_vue_le=t0,
                    dernier_utilisateur_derniere_vue_le=t_now,
                )
            )
        session.commit()
        session.refresh(acc_it)
        ent_a_id = int(ent_a.id)
        src_id = int(src.id)
        user_b_id = int(user_b.id)
        holder_b_id = int(holder_b.id)

        # Un compte global voit bien les 2 propositions
        ch_global = edr_changements.calculer_changements(session, Scope(globale=True), maintenant=t_now)
        props_glob = {p.id_edr: p for p in ch_global.propositions if p.genre == "utilisateur_different"}
        assert set(props_glob.keys()) == {"ep-rec-b", "ep-attr-b"}

    app.dependency_overrides[get_session] = _override_session_pour(eng)
    app.dependency_overrides[auth.get_current_account] = lambda: acc_it
    try:
        # Compte limite a l'entite A : ni proposition, ni nom, ni identifiant, ni compteur
        app.dependency_overrides[scope_dep] = lambda: Scope(False, frozenset({ent_a_id}))
        st_a, brut_a = _appeler_asgi("/edr/changements", "GET")
        assert st_a == 200
        corps_a = json.loads(brut_a.decode("utf-8"))
        assert corps_a["total_propositions"] == 0
        assert corps_a["nb_masquees"] == 0
        assert corps_a["compteurs_par_genre"] == {}
        assert corps_a["propositions"] == []
        texte_a = brut_a.decode("utf-8")
        assert "EntiteBeta" not in texte_a
        assert "DetenteurBeta" not in texte_a
        assert str(user_b_id) not in texte_a
        assert str(holder_b_id) not in texte_a

        # Reference : refus pour une proposition inexistante
        st_inex_ign, brut_inex_ign = _appeler_asgi(
            "/edr/changements/ignorer",
            "POST",
            {"lignes": [{"source_id": src_id, "id_edr": "ep-inexistant", "genre": "utilisateur_different", "empreinte": "0" * 64}]},
        )
        st_inex_pt, brut_inex_pt = _appeler_asgi(
            "/edr/changements/plus-tard",
            "POST",
            {"lignes": [{"source_id": src_id, "id_edr": "ep-inexistant", "genre": "utilisateur_different", "empreinte": "0" * 64}]},
        )
        assert st_inex_ign == 404
        assert st_inex_pt == 404

        # Ignorer et Plus tard sur les 2 propositions hors portee -> meme 404, aucune ecriture
        for id_edr in ("ep-rec-b", "ep-attr-b"):
            p = props_glob[id_edr]
            payload = {
                "lignes": [
                    {
                        "source_id": p.source_id,
                        "id_edr": p.id_edr,
                        "genre": "utilisateur_different",
                        "empreinte": p.empreinte,
                    }
                ]
            }
            st_ign, brut_ign = _appeler_asgi("/edr/changements/ignorer", "POST", payload)
            assert st_ign == st_inex_ign
            assert brut_ign == brut_inex_ign
            st_pt, brut_pt = _appeler_asgi("/edr/changements/plus-tard", "POST", payload)
            assert st_pt == st_inex_pt
            assert brut_pt == brut_inex_pt

        with Session(eng) as session:
            assert session.exec(select(EdrDecision)).all() == []

        # Compte global via HTTP : voit toujours les 2 propositions
        app.dependency_overrides[scope_dep] = lambda: Scope(True)
        st_g, brut_g = _appeler_asgi("/edr/changements", "GET")
        assert st_g == 200
        corps_g = json.loads(brut_g.decode("utf-8"))
        assert corps_g["total_propositions"] == 2
        assert corps_g["compteurs_par_genre"].get("utilisateur_different") == 2
    finally:
        app.dependency_overrides.clear()


def test_t2_p2_purge_option_coupee_efface_decision_restante_sans_observation():
    eng = _engine_memoire()
    t0 = datetime(2026, 12, 10, 8, 0, 0)

    with Session(eng) as session:
        edr_socle.enregistrer_reglages(
            session,
            {"actif": True, "mode": "api", "suivre_dernier_utilisateur": False},
        )
        src = EdrSource(nom="ZZ-TEST-PURGE-DEC", mode="api", derniere_lecture_le=t0, dernier_statut="ok")
        session.add(src)
        session.flush()
        # Aucune observation dans edr_suivi, uniquement une decision restante
        session.add(
            EdrDecision(
                source_id=src.id,
                id_edr="ep-orphelin",
                genre="utilisateur_different",
                empreinte="emp-orphelin",
                decision="ignore",
            )
        )
        session.commit()

    with Session(eng) as session:
        nb = edr_socle.purger_dernier_utilisateur_expire(session, t0)
        assert nb >= 1

    # Verifie dans une nouvelle session que la suppression est bien commitee et tracee par compteurs
    with Session(eng) as session:
        restantes = session.exec(
            select(EdrDecision).where(EdrDecision.genre == "utilisateur_different")
        ).all()
        assert restantes == []
        traces = session.exec(select(AuditLog).where(AuditLog.action == "edr_purge")).all()
        assert len(traces) == 1
        assert "0" in (traces[0].detail or "")
        assert "1" in (traces[0].detail or "")

        # Second appel a vide -> 0 et pas de nouvelle trace
        assert edr_socle.purger_dernier_utilisateur_expire(session, t0) == 0
        assert len(session.exec(select(AuditLog).where(AuditLog.action == "edr_purge")).all()) == 1


def test_t2_p3_resoudre_salarie_deux_identifiants_et_illisible_sans_repli():
    from types import SimpleNamespace

    index = edr_moteur.construire_index_salaries_actifs(
        [
            SimpleNamespace(id=1, matricule="ZZ-SORTI-01", prenom="Ancien", nom="Salarie", statut="sorti"),
            SimpleNamespace(id=2, matricule="ZZ-ACTIF-01", prenom="Camille", nom="Exemple", statut="actif"),
            SimpleNamespace(id=5, matricule="ZZ-ACTIF-02", prenom="Dominique", nom="Unique", statut="actif"),
        ]
    )
    # 1. Les deux identifiants sont examines : sam inconnu + last_user connu -> salarie du last_user (pas display_name)
    assert (
        edr_moteur.resoudre_salarie_edr(
            sam_account_name="login_inconnu",
            last_user="CORP\\ZZ-ACTIF-01",
            display_name="Dominique Unique",
            index=index,
            comptes_ignores=(),
        )
        == 2
    )
    # 2. Deux cles connues qui designent le meme salarie -> salarie
    assert (
        edr_moteur.resoudre_salarie_edr(
            sam_account_name="ZZ-ACTIF-01",
            last_user="CORP\\ZZ-ACTIF-01",
            display_name="Dominique Unique",
            index=index,
            comptes_ignores=(),
        )
        == 2
    )
    # 3. Deux cles connues divergentes -> None (sans repli sur display_name)
    assert (
        edr_moteur.resoudre_salarie_edr(
            sam_account_name="ZZ-ACTIF-01",
            last_user="ZZ-ACTIF-02",
            display_name="Camille Exemple",
            index=index,
            comptes_ignores=(),
        )
        is None
    )
    # 4. Une cle connue inactive + une cle connue active -> None (sans repli)
    assert (
        edr_moteur.resoudre_salarie_edr(
            sam_account_name="ZZ-SORTI-01",
            last_user="ZZ-ACTIF-01",
            display_name="Camille Exemple",
            index=index,
            comptes_ignores=(),
        )
        is None
    )
    # 5. Identifiant non vide mais illisible (trop long, type inattendu, domaine nu) -> None sans repli sur display_name
    trop_long = "a" * (edr_moteur.MAX_LONGUEUR_IDENTIFIANT_UTILISATEUR_EDR + 10)
    for sam, lu in [
        (trop_long, None),
        (None, trop_long),
        (12345, None),
        (None, ["inattendu"]),
        ("CORP\\", None),
        (None, "CORP\\"),
    ]:
        assert (
            edr_moteur.resoudre_salarie_edr(
                sam_account_name=sam,
                last_user=lu,
                display_name="Camille Exemple",
                index=index,
                comptes_ignores=(),
            )
            is None
        ), f"Attendu None pour sam={sam!r}, last_user={lu!r}"
