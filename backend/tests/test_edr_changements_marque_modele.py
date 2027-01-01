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
"""Tests unitaires TDD du complement marque et modele EDR (PR 5/10).

Couvre :
- Liste blanche stricte par motif (GET /nebula/v1/endpoints/{uuid}/assets uniquement)
- Identifiants pieges (../, %2f, ?, #, espace, trop long) refuses sans appel reseau
- Minimisation, nettoyage et bornes (100 car.) sur computer_info.manufacturer / model
- Reponses sans marque/modele, mal formees, trop grosses ou 404 : jamais 500 ni valeur brute en log
- C26 : EDR injoignable ou 429 -> aucune fiche creee, message reessayer ou decocher
- C27 : identifiant hors format -> aucun appel pour elle, ligne signalee
- Plafond 25 lignes avec option, refus mode CSV, refus hors nouvelle_machine
- Securite : droits/portee avant tout appel, aucun verrou pendant le reseau,
  verrou + session.expire_all() + comparaison empreinte_acceptation (409) apres reseau.
SQLite memoire, faux connecteur/client, ASCII strict."""
import asyncio
from datetime import datetime
import json
import logging
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

from fastapi import HTTPException  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import (  # noqa: E402
    appsettings,
    auth,
    db,
    edr_changements,
    edr_connecteur_oauth_curseur as adaptateur,
    edr_socle,
    edr_sync,
    main,
)
from app.models import (  # noqa: E402
    Account,
    Asset,
    AssetType,
    AuditLog,
    EdrMachine,
    EdrSource,
    EdrSuivi,
    Entite,
    Role,
)
from app.scope import Scope  # noqa: E402

_SCOPE_TOUT = Scope(globale=True)
_NOW = datetime(2026, 12, 31, 12, 0, 0)
_UUID_1 = "9256034b-7967-4253-a5d9-260663e4fa4f"
_UUID_2 = "11111111-2222-4333-8444-555555555555"


@pytest.fixture
def env(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "edr.exemple.test")
    monkeypatch.setenv("KIKAN_EDR_CLIENT_ID", "demo-client")
    monkeypatch.setenv("KIKAN_EDR_CLIENT_SECRET", "demo-secret")
    monkeypatch.setenv("KIKAN_EDR_ACCOUNT_ID", "demo-account")

    with Session(engine) as s:
        e1 = Entite(code="ZZ-TEST-EA", nom="ZZ-TEST-Entite-A")
        e2 = Entite(code="ZZ-TEST-EB", nom="ZZ-TEST-Entite-B")
        s.add_all([e1, e2])
        s.flush()
        e1_id, e2_id = int(e1.id), int(e2.id)

        s.add(AssetType(nom="PC portable", actif=True))
        it = Account(username="zz_test_it", password_hash="x", role=Role.informatique, actif=True)
        rh = Account(username="zz_test_rh", password_hash="x", role=Role.rh, actif=True)
        s.add_all([it, rh])
        s.flush()
        it_id, rh_id = int(it.id), int(rh.id)
        s.commit()

    return {"engine": engine, "e1_id": e1_id, "e2_id": e2_id, "it_id": it_id, "rh_id": rh_id}


def _activer_source(session: Session, *, mode: str = "api") -> EdrSource:
    appsettings.put(session, edr_socle.CLE_ACTIF, "1")
    appsettings.put(session, edr_socle.CLE_MODE, mode)
    appsettings.put(session, edr_socle.CLE_URL_API, "https://edr.exemple.test")
    src = EdrSource(
        nom="ZZ-TEST-Source-EDR",
        mode=mode,
        derniere_lecture_le=_NOW,
        dernier_statut="ok",
    )
    session.add(src)
    session.flush()
    return src


def _ajouter_machine(
    session: Session,
    src: EdrSource,
    *,
    id_edr: str,
    nom_hote: str,
    numero_serie: str | None = None,
) -> EdrMachine:
    m = EdrMachine(
        source_id=src.id,
        id_edr=id_edr,
        nom_hote=nom_hote,
        numero_serie=numero_serie,
        os_nom="Windows 11",
        os_type="desktop",
        os_version="24H2",
        derniere_vue_le=_NOW,
        premiere_vue_le=_NOW,
    )
    session.add(m)
    session.flush()
    return m


class _FauxClientEdr:
    """Faux client HTTP respectant exactement la liste blanche et les motifs de ClientHttpEdr."""

    def __init__(self, reponses: dict[tuple[str, str], tuple[int, bytes] | Exception]):
        self.reponses = reponses
        self.appels: list[tuple[str, str]] = []

    def requete(self, methode: str, chemin: str, *, headers=None, body=None, partie: str = "api"):
        meth = (methode or "").upper()
        chemin_propre = edr_sync._normaliser_chemin_strict(chemin)
        autorise = (meth, chemin_propre) in adaptateur.LISTE_BLANCHE or any(
            m == meth and motif.fullmatch(chemin_propre) is not None
            for m, motif in adaptateur.MOTIFS_LISTE_BLANCHE
        )
        if not autorise:
            raise edr_sync.CheminInterditEdrError(f"Chemin interdit: {meth} {chemin_propre}")
        self.appels.append((meth, chemin_propre))
        rep = self.reponses.get((meth, chemin_propre))
        if isinstance(rep, Exception):
            raise rep
        if rep is None:
            return 404, b""
        return rep


# --- 1. Liste blanche stricte et identifiants pieges ---

def test_liste_blanche_motif_assets_get_seul_et_identifiants_pieges(monkeypatch):
    monkeypatch.setenv("KIKAN_EDR_HOTE_AUTORISE", "edr.exemple.test")
    appels_dns: list[str] = []
    monkeypatch.setattr(
        edr_sync.netguard,
        "resoudre_cible",
        lambda *a, **kw: appels_dns.append("dns") or (_ for _ in ()).throw(AssertionError("DNS ne doit pas etre appele")),
    )

    assert adaptateur.est_id_endpoint_valide(_UUID_1) is True
    assert adaptateur.est_id_endpoint_valide(_UUID_1.upper()) is True

    pieges = [
        "",
        "edr-pc-001",
        "../users",
        f"{_UUID_1}/../users",
        f"{_UUID_1}%2fassets",
        f"{_UUID_1}?foo=1",
        f"{_UUID_1}#frag",
        f"{_UUID_1} ",
        "a" * 120,
        f"{_UUID_1}/drives/1/reveal",
    ]
    for mauvais in pieges:
        assert adaptateur.est_id_endpoint_valide(mauvais) is False, mauvais

    client = edr_sync.ClientHttpEdr(
        "https://edr.exemple.test",
        liste_blanche=adaptateur.LISTE_BLANCHE,
        motifs_liste_blanche=adaptateur.MOTIFS_LISTE_BLANCHE,
    )
    chemins_interdits = [
        ("POST", f"/nebula/v1/endpoints/{_UUID_1}/assets"),
        ("PUT", f"/nebula/v1/endpoints/{_UUID_1}/assets"),
        ("DELETE", f"/nebula/v1/endpoints/{_UUID_1}/assets"),
        ("GET", f"/nebula/v1/endpoints/{_UUID_1}"),
        ("GET", f"/nebula/v1/endpoints/{_UUID_1}/drives/v1/reveal"),
        ("GET", "/nebula/v1/endpoints/not-a-uuid/assets"),
        ("GET", "/nebula/v1/endpoints/../users/assets"),
        ("GET", f"/nebula/v1/endpoints/{_UUID_1}%2f../assets"),
        ("GET", f"/nebula/v1/endpoints/{_UUID_1}/assets?x=1"),
        ("GET", f"/nebula/v1/endpoints/{_UUID_1}/assets#frag"),
        ("GET", f"/nebula/v1/endpoints/{_UUID_1} /assets"),
    ]
    for meth, chemin in chemins_interdits:
        with pytest.raises(edr_sync.CheminInterditEdrError):
            client.requete(meth, chemin, partie="materiel")
    assert appels_dns == []


# --- 2. Connecteur : minimisation, nettoyage, reponses degrades ---

def test_connecteur_minimisation_nettoyage_et_bornes():
    marque_longue = "  Demo\x00Marque\t\n" + ("X" * 120)
    modele_sale = "  Latitude\x07  5440\r\nPro  "
    corps = json.dumps({
        "computer_info": {
            "manufacturer": marque_longue,
            "model": modele_sale,
            "champ_secret": "NE-PAS-STOCKER",
        },
        "nics": [{"ip": "192.0.2.10", "mac": "00:11:22:33:44:55"}],
        "drives": [{"name": "C:", "encryption": 1}],
        "object_sid": "S-1-5-21-000",
    }).encode("utf-8")
    client = _FauxClientEdr({
        ("POST", adaptateur.CHEMIN_TOKEN): (200, b'{"access_token": "tok-demo"}'),
        ("GET", f"/nebula/v1/endpoints/{_UUID_1}/assets"): (200, corps),
    })
    conn = adaptateur.ConnecteurOAuthCurseur()
    res = conn.lire_marque_modele(
        client,
        client_id="cid",
        client_secret="csec",
        account_id="acc",
        ids_endpoints=[_UUID_1],
    )
    info = res[_UUID_1]
    assert info.marque is not None
    assert len(info.marque) == 100
    assert "\x00" not in info.marque and "\t" not in info.marque
    assert info.marque.startswith("DemoMarque ")
    assert info.modele == "Latitude 5440 Pro"
    assert info.avertissement is None
    assert client.appels == [
        ("POST", adaptateur.CHEMIN_TOKEN),
        ("GET", f"/nebula/v1/endpoints/{_UUID_1}/assets"),
    ]


@pytest.mark.parametrize(
    "reponse_endpoint",
    [
        (200, b"{}"),
        (200, b'{"computer_info": null}'),
        (200, b'{"computer_info": {"manufacturer": 123, "model": ["x"]}}'),
        (200, b"{json-invalide-VALEUR-BRUTE-SECRETE"),
        (404, b""),
        edr_sync.ReponseTropVolumineuseEdrError("trop gros"),
        edr_sync.ReponseInvalideEdrError("compresse"),
    ],
)
def test_connecteur_reponses_degradees_jamais_500_ni_valeur_brute_en_log(reponse_endpoint, caplog):
    client = _FauxClientEdr({
        ("POST", adaptateur.CHEMIN_TOKEN): (200, b'{"access_token": "tok-demo"}'),
        ("GET", f"/nebula/v1/endpoints/{_UUID_1}/assets"): reponse_endpoint,
    })
    conn = adaptateur.ConnecteurOAuthCurseur()
    with caplog.at_level(logging.DEBUG):
        res = conn.lire_marque_modele(
            client,
            client_id="cid",
            client_secret="csec",
            account_id="acc",
            ids_endpoints=[_UUID_1],
        )
    info = res[_UUID_1]
    assert info.marque is None
    assert info.modele is None
    assert "VALEUR-BRUTE-SECRETE" not in caplog.text


# --- 3. Sans option : comportement inchange, 0 appel EDR ---

def test_sans_option_aucun_appel_edr(env, monkeypatch):
    def _interdit(*a, **kw):
        raise AssertionError("Aucun appel EDR ne doit avoir lieu sans l'option")

    monkeypatch.setattr(edr_changements, "_lire_marque_modele_edr", _interdit)
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        _ajouter_machine(s, src, id_edr=_UUID_1, nom_hote="ZZ-TEST-PC-01", numero_serie="DEMO-SN-01")
        s.commit()

        calc = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW)
        p = calc.propositions[0]
        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id,
                    id_edr=p.id_edr,
                    genre=p.genre,
                    empreinte=p.empreinte_acceptation,
                    type="PC portable",
                    entite_id=env["e1_id"],
                )
            ]
        )
        code, bilan = edr_changements.accepter_changements(
            s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code == 200
        assert bilan.nb_crees == 1
        asset = s.get(Asset, bilan.resultats[0].asset_id)
        assert asset is not None
        assert asset.marque is None
        assert asset.modele is None


# --- 4. Avec option : succes, minimisation, audit ---

def test_avec_option_ecrit_marque_modele_et_audit(env, monkeypatch):
    appels: list[list[str]] = []

    def _faux_lecture(reglages, ids_endpoints, **kw):
        appels.append(list(ids_endpoints))
        return {
            _UUID_1: adaptateur.MarqueModeleEdr(marque="DemoMarque", modele="Latitude 5440"),
        }

    monkeypatch.setattr(edr_changements, "_lire_marque_modele_edr", _faux_lecture)
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        _ajouter_machine(s, src, id_edr=_UUID_1, nom_hote="ZZ-TEST-PC-02", numero_serie="DEMO-SN-02")
        s.commit()

        p = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]
        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id,
                    id_edr=p.id_edr,
                    genre=p.genre,
                    empreinte=p.empreinte_acceptation,
                    type="PC portable",
                    entite_id=env["e1_id"],
                )
            ],
            completer_marque_modele=True,
        )
        code, bilan = edr_changements.accepter_changements(
            s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code == 200
        assert appels == [[_UUID_1]]
        assert bilan.nb_crees == 1
        assert bilan.resultats[0].marque == "DemoMarque"
        assert bilan.resultats[0].modele == "Latitude 5440"
        asset = s.get(Asset, bilan.resultats[0].asset_id)
        assert asset is not None
        assert asset.marque == "DemoMarque"
        assert asset.modele == "Latitude 5440"
        logs = s.exec(select(AuditLog).where(AuditLog.action == "edr_changement_accepte")).all()
        assert len(logs) == 1
        assert "marque: None -> DemoMarque" in (logs[0].detail or "")
        assert "modele: None -> Latitude 5440" in (logs[0].detail or "")


# --- 5. C26 : EDR en 429 ou injoignable -> 0 fiche creee, message clair ---

@pytest.mark.parametrize(
    "exc_edr,statut_attendu",
    [
        (edr_sync.LimiteDebitEdrError("HTTP 429"), 429),
        (edr_sync.ReseauEdrError("injoignable"), 503),
        (edr_sync.DelaiEdrError("timeout"), 503),
    ],
)
def test_c26_edr_429_ou_injoignable_aucune_fiche_creee(env, monkeypatch, exc_edr, statut_attendu):
    def _echec(*a, **kw):
        raise exc_edr

    monkeypatch.setattr(edr_changements, "_lire_marque_modele_edr", _echec)
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        _ajouter_machine(s, src, id_edr=_UUID_1, nom_hote="ZZ-TEST-PC-03", numero_serie="DEMO-SN-03")
        s.commit()

        p = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]
        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id,
                    id_edr=p.id_edr,
                    genre=p.genre,
                    empreinte=p.empreinte_acceptation,
                    type="PC portable",
                    entite_id=env["e1_id"],
                )
            ],
            completer_marque_modele=True,
        )
        with pytest.raises(HTTPException) as exc:
            edr_changements.accepter_changements(
                s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
            )
        assert exc.value.status_code == statut_attendu
        detail_bas = str(exc.value.detail).lower()
        assert "aucune fiche" in detail_bas
        assert "essayez" in detail_bas or "reessayer" in detail_bas
        assert "coch" in detail_bas
        assert s.exec(select(Asset)).all() == []
        assert s.exec(select(EdrSuivi)).all() == []


# --- 6. C27 : Identifiant hors format -> aucun appel pour elle, ligne signalee ---

def test_c27_identifiant_hors_format_aucun_appel_et_ligne_signalee(env, monkeypatch):
    appels: list[list[str]] = []

    def _faux_lecture(reglages, ids_endpoints, **kw):
        appels.append(list(ids_endpoints))
        return {
            _UUID_1: adaptateur.MarqueModeleEdr(marque="DemoMarque", modele="Modele 14"),
        }

    monkeypatch.setattr(edr_changements, "_lire_marque_modele_edr", _faux_lecture)
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        _ajouter_machine(s, src, id_edr=_UUID_1, nom_hote="ZZ-TEST-PC-OK", numero_serie="DEMO-SN-OK")
        _ajouter_machine(s, src, id_edr="DEMO-HORS-FORMAT-1", nom_hote="ZZ-TEST-PC-BAD", numero_serie="DEMO-SN-BAD")
        s.commit()

        props = {p.id_edr: p for p in edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions}
        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=props[_UUID_1].source_id,
                    id_edr=_UUID_1,
                    genre="nouvelle_machine",
                    empreinte=props[_UUID_1].empreinte_acceptation,
                    type="PC portable",
                    entite_id=env["e1_id"],
                ),
                edr_changements.LigneAcceptationEdrIn(
                    source_id=props["DEMO-HORS-FORMAT-1"].source_id,
                    id_edr="DEMO-HORS-FORMAT-1",
                    genre="nouvelle_machine",
                    empreinte=props["DEMO-HORS-FORMAT-1"].empreinte_acceptation,
                    type="PC portable",
                    entite_id=env["e1_id"],
                ),
            ],
            completer_marque_modele=True,
        )
        code, bilan = edr_changements.accepter_changements(
            s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code == 200
        assert appels == [[_UUID_1]]
        par_id = {r.id_edr: r for r in bilan.resultats}
        assert par_id[_UUID_1].marque == "DemoMarque"
        assert par_id[_UUID_1].modele == "Modele 14"
        assert par_id[_UUID_1].message is None
        assert par_id["DEMO-HORS-FORMAT-1"].marque is None
        assert par_id["DEMO-HORS-FORMAT-1"].modele is None
        assert par_id["DEMO-HORS-FORMAT-1"].message is not None
        assert "hors format" in par_id["DEMO-HORS-FORMAT-1"].message.lower()


def test_c27_tous_identifiants_hors_format_zero_appel_reseau(env, monkeypatch):
    def _interdit(*a, **kw):
        raise AssertionError("Aucun appel reseau (meme token) si aucun id valide")

    monkeypatch.setattr(edr_changements, "_lire_marque_modele_edr", _interdit)
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        _ajouter_machine(s, src, id_edr="../piege", nom_hote="ZZ-TEST-PC-PIEGE", numero_serie="DEMO-SN-P")
        s.commit()

        p = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]
        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id,
                    id_edr=p.id_edr,
                    genre="nouvelle_machine",
                    empreinte=p.empreinte_acceptation,
                    type="PC portable",
                    entite_id=env["e1_id"],
                )
            ],
            completer_marque_modele=True,
        )
        code, bilan = edr_changements.accepter_changements(
            s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code == 200
        assert bilan.nb_crees == 1
        assert bilan.resultats[0].message is not None
        assert "hors format" in bilan.resultats[0].message.lower()


# --- 7. Limite serveur de 25, mode CSV, genre ---

def test_plafond_25_avec_option_refuse_26_sans_appel(env, monkeypatch):
    monkeypatch.setattr(
        edr_changements,
        "_lire_marque_modele_edr",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("Aucun appel EDR au-dela de 25")),
    )
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        lignes = []
        for i in range(26):
            uid = f"00000000-0000-4000-8000-{i + 1:012d}"
            _ajouter_machine(s, src, id_edr=uid, nom_hote=f"ZZ-TEST-PC-{i:02d}", numero_serie=f"DEMO-SN-{i:02d}")
            lignes.append(
                edr_changements.LigneAcceptationEdrIn(
                    source_id=src.id,
                    id_edr=uid,
                    genre="nouvelle_machine",
                    empreinte="a" * 64,
                    type="PC portable",
                    entite_id=env["e1_id"],
                )
            )
        s.commit()

        demande = edr_changements.AccepterChangementsEdrIn(lignes=lignes, completer_marque_modele=True)
        with pytest.raises(HTTPException) as exc:
            edr_changements.accepter_changements(
                s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
            )
        assert exc.value.status_code == 422
        assert "25" in str(exc.value.detail)


def test_option_mode_csv_refusee_422_sans_appel(env, monkeypatch):
    monkeypatch.setattr(
        edr_changements,
        "_lire_marque_modele_edr",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("Aucun appel EDR en mode CSV")),
    )
    with Session(env["engine"]) as s:
        src = _activer_source(s, mode="csv")
        _ajouter_machine(s, src, id_edr=_UUID_1, nom_hote="ZZ-TEST-CSV", numero_serie="DEMO-SN-CSV")
        s.commit()

        p = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]
        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id,
                    id_edr=p.id_edr,
                    genre="nouvelle_machine",
                    empreinte=p.empreinte_acceptation,
                    type="PC portable",
                    entite_id=env["e1_id"],
                )
            ],
            completer_marque_modele=True,
        )
        with pytest.raises(HTTPException) as exc:
            edr_changements.accepter_changements(
                s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
            )
        assert exc.value.status_code == 422


# --- 8. Securite : droits/portee avant appel, aucun verrou pendant reseau, expire_all + 409 ---

def _appeler_asgi(app, path: str, method: str = "POST", corps: dict | None = None) -> tuple[int, bytes]:
    """Appel ASGI minimal, sans httpx ni TestClient."""
    charge = b"" if corps is None else json.dumps(corps).encode("utf-8")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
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


def test_securite_portee_restreinte_et_role_rh_aucun_appel_edr(env, monkeypatch):
    monkeypatch.setattr(
        edr_changements,
        "_lire_marque_modele_edr",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("Aucun appel EDR si non autorise")),
    )
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        _ajouter_machine(s, src, id_edr=_UUID_1, nom_hote="ZZ-TEST-SEC", numero_serie="DEMO-SN-SEC")
        s.commit()

        p = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]
        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id,
                    id_edr=p.id_edr,
                    genre="nouvelle_machine",
                    empreinte=p.empreinte_acceptation,
                    type="PC portable",
                    entite_id=env["e1_id"],
                )
            ],
            completer_marque_modele=True,
        )
        scope_restreint = Scope(globale=False, ids=frozenset({env["e1_id"]}))
        with pytest.raises(HTTPException) as exc:
            edr_changements.accepter_changements(
                s, demande, scope_restreint, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
            )
        assert exc.value.status_code == 404

        # Controle HTTP avec role rh : 404 neutre et 0 appel EDR
        # + temoin anti faux-vert (meme chemin, role informatique, corps vide -> 422)
        rh = s.get(Account, env["rh_id"])
        it = s.get(Account, env["it_id"])

        def _override_session():
            yield s

        main.app.dependency_overrides[db.get_session] = _override_session
        try:
            main.app.dependency_overrides[auth.get_current_account] = lambda: rh
            statut_rh, _ = _appeler_asgi(main.app, "/edr/changements/accepter", "POST", demande.model_dump())
            assert statut_rh == 404

            main.app.dependency_overrides[auth.get_current_account] = lambda: it
            statut_temoin, _ = _appeler_asgi(main.app, "/edr/changements/accepter", "POST", {})
            assert statut_temoin == 422
        finally:
            main.app.dependency_overrides.clear()


def test_securite_aucun_verrou_pendant_reseau_puis_expire_all_et_conflit_409(env, monkeypatch):
    etapes: list[str] = []
    verrou_brique_orig = edr_socle.verrouiller_brique
    verrou_machines_orig = edr_changements.verrouiller_edr_machines

    def _spy_verrou_brique(session):
        etapes.append("verrou_brique")
        return verrou_brique_orig(session)

    def _spy_verrou_machines(session, *a, **kw):
        etapes.append("verrou_machines")
        return verrou_machines_orig(session, *a, **kw)

    monkeypatch.setattr(edr_socle, "verrouiller_brique", _spy_verrou_brique)
    monkeypatch.setattr(edr_changements, "verrouiller_edr_machines", _spy_verrou_machines)

    with Session(env["engine"]) as s:
        src = _activer_source(s)
        m = _ajouter_machine(s, src, id_edr=_UUID_2, nom_hote="ZZ-TEST-CONC", numero_serie="DEMO-SN-CONC")
        machine_id = int(m.id)
        s.commit()

        p = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]

        expire_orig = s.expire_all

        def _spy_expire():
            etapes.append("expire_all")
            return expire_orig()

        monkeypatch.setattr(s, "expire_all", _spy_expire)

        def _faux_lecture_avec_mutation_concurrente(reglages, ids_endpoints, **kw):
            # Aucun verrou ne doit avoir ete pris avant/pendant l'appel reseau !
            assert "verrou_brique" not in etapes
            assert "verrou_machines" not in etapes
            etapes.append("appel_reseau")
            # Un autre acteur modifie la machine pendant l'appel reseau
            with Session(env["engine"]) as s2:
                m2 = s2.get(EdrMachine, machine_id)
                assert m2 is not None
                m2.nom_hote = "ZZ-TEST-CONC-MODIFIE"
                s2.add(m2)
                s2.commit()
            return {_UUID_2: adaptateur.MarqueModeleEdr(marque="DemoMarque", modele="Modele X")}

        monkeypatch.setattr(edr_changements, "_lire_marque_modele_edr", _faux_lecture_avec_mutation_concurrente)

        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id,
                    id_edr=p.id_edr,
                    genre="nouvelle_machine",
                    empreinte=p.empreinte_acceptation,
                    type="PC portable",
                    entite_id=env["e1_id"],
                )
            ],
            completer_marque_modele=True,
        )
        code, bilan = edr_changements.accepter_changements(
            s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code == 409
        assert bilan.nb_crees == 0
        assert bilan.nb_conflits == 1
        assert bilan.resultats[0].statut == "conflit"
        assert bilan.resultats[0].proposition_actuelle is not None
        assert bilan.resultats[0].proposition_actuelle.nom_hote == "ZZ-TEST-CONC-MODIFIE"
        assert etapes.index("appel_reseau") < etapes.index("verrou_brique")
        assert etapes.index("verrou_brique") < etapes.index("verrou_machines")
        assert etapes.index("verrou_machines") < etapes.index("expire_all")
        assert s.exec(select(Asset)).all() == []


# --- 9. Corrections revue Codync (TDD) ---

def test_delai_max_lecture_marque_modele_40s_et_depassement_503(env, monkeypatch):
    assert hasattr(edr_changements, "DUREE_MAX_LECTURE_MARQUE_MODELE_SEC")
    assert edr_changements.DUREE_MAX_LECTURE_MARQUE_MODELE_SEC <= 40.0
    assert edr_changements.DUREE_MAX_LECTURE_MARQUE_MODELE_SEC == 40.0

    # Simuler un depassement de l'echeance de 40 s dans ClientHttpEdr sans reseau reel
    temps = [1000.0]
    monkeypatch.setattr(edr_sync.time, "monotonic", lambda: temps[0])

    orig_init = edr_sync.ClientHttpEdr.__init__
    durees_capturees: list[float] = []

    def _spy_init(self, *args, **kwargs):
        durees_capturees.append(kwargs.get("duree_max_sec"))
        return orig_init(self, *args, **kwargs)

    monkeypatch.setattr(edr_sync.ClientHttpEdr, "__init__", _spy_init)

    def _faux_obtenir_jeton(self, client, client_id, client_secret):
        # Avance l'horloge au-dela du plafond de 40 s avant la requete GET assets
        temps[0] += 41.0
        return "tok-demo"

    monkeypatch.setattr(adaptateur.ConnecteurOAuthCurseur, "_obtenir_jeton", _faux_obtenir_jeton)

    with Session(env["engine"]) as s:
        src = _activer_source(s)
        _ajouter_machine(s, src, id_edr=_UUID_1, nom_hote="ZZ-TEST-TIMEOUT", numero_serie="DEMO-SN-TO")
        s.commit()

        p = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]
        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id,
                    id_edr=p.id_edr,
                    genre="nouvelle_machine",
                    empreinte=p.empreinte_acceptation,
                    type="PC portable",
                    entite_id=env["e1_id"],
                )
            ],
            completer_marque_modele=True,
        )
        with pytest.raises(HTTPException) as exc:
            edr_changements.accepter_changements(
                s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
            )
        assert exc.value.status_code == 503
        assert durees_capturees == [40.0]
        assert s.exec(select(Asset)).all() == []


def test_appels_edr_zero_pour_uuid_inconnu_empreinte_perimee_et_conflit_422(env, monkeypatch):
    appels: list[list[str]] = []

    def _spy_lecture(reglages, ids_endpoints, **kw):
        appels.append(list(ids_endpoints))
        return {}

    monkeypatch.setattr(edr_changements, "_lire_marque_modele_edr", _spy_lecture)

    uuid_inconnu = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    uuid_conflit_1 = "22222222-2222-4222-8222-222222222221"
    uuid_conflit_2 = "22222222-2222-4222-8222-222222222222"

    with Session(env["engine"]) as s:
        src = _activer_source(s)
        _ajouter_machine(s, src, id_edr=_UUID_1, nom_hote="ZZ-TEST-VALID", numero_serie="DEMO-SN-VAL")
        _ajouter_machine(s, src, id_edr=uuid_conflit_1, nom_hote="ZZ-TEST-DUP-1", numero_serie="DEMO-SN-DUP")
        _ajouter_machine(s, src, id_edr=uuid_conflit_2, nom_hote="ZZ-TEST-DUP-2", numero_serie="DEMO-SN-DUP")
        s.commit()

        props = {p.id_edr: p for p in edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions}

        # 1. UUID inconnu -> 409, zero appel EDR
        dem_inconnu = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=src.id,
                    id_edr=uuid_inconnu,
                    genre="nouvelle_machine",
                    empreinte="a" * 64,
                    type="PC portable",
                    entite_id=env["e1_id"],
                )
            ],
            completer_marque_modele=True,
        )
        code, bilan = edr_changements.accepter_changements(
            s, dem_inconnu, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code == 409
        assert bilan.nb_conflits == 1
        assert appels == []

        # 2. Empreinte perimee -> 409, zero appel EDR
        dem_perimee = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=src.id,
                    id_edr=_UUID_1,
                    genre="nouvelle_machine",
                    empreinte="b" * 64,
                    type="PC portable",
                    entite_id=env["e1_id"],
                )
            ],
            completer_marque_modele=True,
        )
        code, bilan = edr_changements.accepter_changements(
            s, dem_perimee, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code == 409
        assert bilan.nb_conflits == 1
        assert appels == []

        # 3. Lot avec conflit (C15) -> 422, zero appel EDR
        dem_conflit = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=src.id,
                    id_edr=_UUID_1,
                    genre="nouvelle_machine",
                    empreinte=props[_UUID_1].empreinte_acceptation,
                    type="PC portable",
                    entite_id=env["e1_id"],
                ),
                edr_changements.LigneAcceptationEdrIn(
                    source_id=src.id,
                    id_edr=uuid_conflit_1,
                    genre="nouvelle_machine",
                    empreinte="c" * 64,
                    type="PC portable",
                    entite_id=env["e1_id"],
                ),
            ],
            completer_marque_modele=True,
        )
        with pytest.raises(HTTPException) as exc:
            edr_changements.accepter_changements(
                s, dem_conflit, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
            )
        assert exc.value.status_code == 422
        assert appels == []


def test_appels_edr_lot_mixte_seule_ligne_valable_appelee(env, monkeypatch):
    appels: list[list[str]] = []

    def _faux_lecture(reglages, ids_endpoints, **kw):
        appels.append(list(ids_endpoints))
        return {
            _UUID_1: adaptateur.MarqueModeleEdr(marque="DemoMarque", modele="Modele Mixte"),
        }

    monkeypatch.setattr(edr_changements, "_lire_marque_modele_edr", _faux_lecture)
    uuid_inconnu = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"

    with Session(env["engine"]) as s:
        src = _activer_source(s)
        _ajouter_machine(s, src, id_edr=_UUID_1, nom_hote="ZZ-TEST-MIX-1", numero_serie="DEMO-SN-M1")
        _ajouter_machine(s, src, id_edr=_UUID_2, nom_hote="ZZ-TEST-MIX-2", numero_serie="DEMO-SN-M2")
        s.commit()

        props = {p.id_edr: p for p in edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions}
        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=src.id,
                    id_edr=_UUID_1,
                    genre="nouvelle_machine",
                    empreinte=props[_UUID_1].empreinte_acceptation,
                    type="PC portable",
                    entite_id=env["e1_id"],
                ),
                edr_changements.LigneAcceptationEdrIn(
                    source_id=src.id,
                    id_edr=_UUID_2,
                    genre="nouvelle_machine",
                    empreinte="f" * 64,
                    type="PC portable",
                    entite_id=env["e1_id"],
                ),
                edr_changements.LigneAcceptationEdrIn(
                    source_id=src.id,
                    id_edr=uuid_inconnu,
                    genre="nouvelle_machine",
                    empreinte="e" * 64,
                    type="PC portable",
                    entite_id=env["e1_id"],
                ),
            ],
            completer_marque_modele=True,
        )
        code, bilan = edr_changements.accepter_changements(
            s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code == 409
        assert appels == [[_UUID_1]]
        assert bilan.nb_crees == 1
        assert bilan.nb_conflits == 2
        par_id = {r.id_edr: r for r in bilan.resultats}
        assert par_id[_UUID_1].statut == "cree"
        assert par_id[_UUID_1].marque == "DemoMarque"
        assert par_id[_UUID_1].modele == "Modele Mixte"
        assert par_id[_UUID_2].statut == "conflit"
        assert par_id[uuid_inconnu].statut == "conflit"


@pytest.mark.parametrize(
    "mutation",
    ["source_desactivee", "mode_csv", "type_desactive", "entite_supprimee"],
)
def test_controles_reverifies_sous_verrou_apres_reseau(env, monkeypatch, mutation):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        _ajouter_machine(s, src, id_edr=_UUID_1, nom_hote="ZZ-TEST-REVERIF", numero_serie="DEMO-SN-RV")
        s.commit()

        p = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]

        def _faux_lecture_avec_mutation(reglages, ids_endpoints, **kw):
            with Session(env["engine"]) as s2:
                if mutation == "source_desactivee":
                    appsettings.put(s2, edr_socle.CLE_ACTIF, "0")
                elif mutation == "mode_csv":
                    appsettings.put(s2, edr_socle.CLE_MODE, "csv")
                elif mutation == "type_desactive":
                    tp = s2.exec(select(AssetType).where(AssetType.nom == "PC portable")).first()
                    assert tp is not None
                    tp.actif = False
                    s2.add(tp)
                elif mutation == "entite_supprimee":
                    ent = s2.get(Entite, env["e1_id"])
                    assert ent is not None
                    s2.delete(ent)
                s2.commit()
            return {_UUID_1: adaptateur.MarqueModeleEdr(marque="DemoMarque", modele="Modele RV")}

        monkeypatch.setattr(edr_changements, "_lire_marque_modele_edr", _faux_lecture_avec_mutation)

        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id,
                    id_edr=p.id_edr,
                    genre="nouvelle_machine",
                    empreinte=p.empreinte_acceptation,
                    type="PC portable",
                    entite_id=env["e1_id"],
                )
            ],
            completer_marque_modele=True,
        )
        with pytest.raises(HTTPException) as exc:
            edr_changements.accepter_changements(
                s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
            )
        assert exc.value.status_code == 422
        assert s.exec(select(Asset)).all() == []


def test_connecteur_reponse_200_sans_marque_ni_modele_avertissement_et_fiche_creee(env, monkeypatch):
    client = _FauxClientEdr({
        ("POST", adaptateur.CHEMIN_TOKEN): (200, b'{"access_token": "tok-demo"}'),
        ("GET", f"/nebula/v1/endpoints/{_UUID_1}/assets"): (200, b'{"computer_info": {}}'),
    })
    conn = adaptateur.ConnecteurOAuthCurseur()
    res = conn.lire_marque_modele(
        client,
        client_id="cid",
        client_secret="csec",
        account_id="acc",
        ids_endpoints=[_UUID_1],
    )
    info = res[_UUID_1]
    assert info.marque is None
    assert info.modele is None
    assert info.avertissement is not None
    assert "marque" in info.avertissement.lower()

    monkeypatch.setattr(edr_changements, "_lire_marque_modele_edr", lambda *a, **kw: res)
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        _ajouter_machine(s, src, id_edr=_UUID_1, nom_hote="ZZ-TEST-VIDE", numero_serie="DEMO-SN-VIDE")
        s.commit()

        p = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]
        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id,
                    id_edr=p.id_edr,
                    genre="nouvelle_machine",
                    empreinte=p.empreinte_acceptation,
                    type="PC portable",
                    entite_id=env["e1_id"],
                )
            ],
            completer_marque_modele=True,
        )
        code, bilan = edr_changements.accepter_changements(
            s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code == 200
        assert bilan.nb_crees == 1
        assert bilan.resultats[0].statut == "cree"
        assert bilan.resultats[0].marque is None
        assert bilan.resultats[0].modele is None
        assert bilan.resultats[0].message == info.avertissement


def test_connecteur_nettoyer_marque_modele_supprime_invisibles_et_bidirectionnels():
    corps = json.dumps({
        "computer_info": {
            "manufacturer": "Demo\u200b\u202eMarque\ufeff\u200e",
            "model": "Lat\u2066itude\u200f  5440\u202c",
        }
    }).encode("utf-8")
    client = _FauxClientEdr({
        ("POST", adaptateur.CHEMIN_TOKEN): (200, b'{"access_token": "tok-demo"}'),
        ("GET", f"/nebula/v1/endpoints/{_UUID_1}/assets"): (200, corps),
    })
    conn = adaptateur.ConnecteurOAuthCurseur()
    res = conn.lire_marque_modele(
        client,
        client_id="cid",
        client_secret="csec",
        account_id="acc",
        ids_endpoints=[_UUID_1],
    )
    assert res[_UUID_1].marque == "DemoMarque"
    assert res[_UUID_1].modele == "Latitude 5440"
    assert res[_UUID_1].avertissement is None
