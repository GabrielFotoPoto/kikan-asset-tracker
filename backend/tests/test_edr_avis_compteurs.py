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
"""Tests unitaires et d'integration du lot E5 : lecture des fiches JSON CERT-FR en veille
et compteurs EDR sur la vue Avis a valider. Donnees fictives ZZ-TEST-*. ASCII strict."""
from contextlib import contextmanager
import asyncio
from datetime import date, datetime, timedelta
import importlib.util
import json
import os
import pathlib
import secrets
import time

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

from alembic.migration import MigrationContext  # noqa: E402
from alembic.operations import Operations  # noqa: E402
from fastapi import FastAPI, HTTPException  # noqa: E402
import pytest  # noqa: E402
import sqlalchemy as sa  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

import app  # noqa: E402
from app import (  # noqa: E402
    appsettings,
    auth,
    certfr,
    certfr_veille,
    certfr_veille_service as veille_svc,
    edr_propositions,
    edr_socle,
    tickets as svc_tickets,
)
from app.audit import JournalOccupe  # noqa: E402
from app.db import get_session  # noqa: E402
from app.models import (  # noqa: E402
    Account,
    Asset,
    AssetStatus,
    AssetType,
    AuditLog,
    CertfrAvisPropose,
    EdrMachine,
    EdrMachineCve,
    EdrMachineLogiciel,
    EdrSource,
    Entite,
    Ticket,
    utcnow,
)
from app.routers import certfr_veille as router_avis  # noqa: E402
from app.scope import Scope, scope_dep  # noqa: E402

CHEMIN_MIG_0061 = pathlib.Path(app.__file__).resolve().parent.parent / "migrations" / "versions" / "0061_certfr_avis_edr_fiches.py"
COLONNES_0061 = {"fiche_cves", "fiche_produits", "fiche_tronquee", "fiche_lue_le", "fiche_essais"}


@pytest.fixture()
def env_e5():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        ent_a = Entite(code="ZZ-TEST-A", nom="Entite A")
        ent_b = Entite(code="ZZ-TEST-B", nom="Entite B")
        session.add(ent_a)
        session.add(ent_b)
        tp = AssetType(nom="Poste", ordre=1, actif=True)
        session.add(tp)
        session.flush()
        admin = Account(username="zz-test-it", password_hash="x", role="informatique")
        rh = Account(username="zz-test-rh", password_hash="x", role="rh")
        lect = Account(username="zz-test-lect", password_hash="x", role="lecture")
        dem = Account(username="zz-test-dem", password_hash="x", role="demandeur")
        session.add_all([admin, rh, lect, dem])
        session.commit()
        session.refresh(ent_a)
        session.refresh(ent_b)
        session.refresh(tp)
        session.refresh(admin)
        session.refresh(rh)
        session.refresh(lect)
        session.refresh(dem)
        yield {
            "engine": engine,
            "session": session,
            "ent_a": ent_a,
            "ent_b": ent_b,
            "type_poste": tp,
            "admin": admin,
            "rh": rh,
            "lect": lect,
            "dem": dem,
        }


def _faux_avis(ref: str, *, cves=("CVE-2026-90001",), produits=("Navigateur Demo 12",), cves_total=None, produits_total=None):
    return certfr.AvisCertFr(
        reference=ref,
        type_doc="alerte" if "-ALE-" in ref else "avis",
        url_source=f"https://www.cert.ssi.gouv.fr/avis/{ref}/",
        titre=f"Avis {ref}",
        resume="Resume fictif",
        date_publication="2026-12-25",
        date_revision="2026-12-25",
        date_cloture=None,
        cves=tuple(cves),
        produits=tuple(produits),
        risques=(),
        liens=(),
        avis_editeurs=(),
        revisions=(),
        champs_manquants=(),
        cves_total=cves_total,
        produits_total=produits_total,
    )


def _ajouter_avis(session: Session, ref: str, *, publie_le: date, statut="a_valider", cves=None, produits=None, lue=False, essais=0, tronquee=False):
    avis = CertfrAvisPropose(
        reference=ref,
        type="alerte" if "-ALE-" in ref else "avis",
        titre=f"Titre {ref}",
        resume="Resume fictif",
        publie_le=publie_le,
        lu_le=utcnow(),
        statut=statut,
        fiche_cves=json.dumps(list(cves)) if cves is not None else None,
        fiche_produits=json.dumps(list(produits)) if produits is not None else None,
        fiche_tronquee=tronquee,
        fiche_lue_le=utcnow() if lue else None,
        fiche_essais=essais,
    )
    session.add(avis)
    session.flush()
    return avis


def _creer_cliche_edr(session: Session, env: dict, *, actif=True):
    edr_socle.enregistrer_reglages(
        session,
        {"actif": actif, "mode": "csv", "types_materiel_suivis_ids": [env["type_poste"].id]},
    )
    src = EdrSource(nom="ZZ-TEST-SRC-CSV", mode="csv", derniere_lecture_le=utcnow(), dernier_statut="ok")
    session.add(src)
    session.flush()

    # 3 actifs en entite A (PC-1, PC-2, PC-3) + 1 actif en entite B (PC-B1) + 1 actif PC-A4 sans faille
    a1 = Asset(identifiant_interne="ZZ-TEST-PC-01", numero_serie="ZZ-TEST-SN-01", type="Poste", statut=AssetStatus.affecte, entite_id=env["ent_a"].id)
    a2 = Asset(identifiant_interne="ZZ-TEST-PC-02", numero_serie="ZZ-TEST-SN-02", type="Poste", statut=AssetStatus.affecte, entite_id=env["ent_a"].id)
    a3 = Asset(identifiant_interne="ZZ-TEST-PC-03", numero_serie="ZZ-TEST-SN-03", type="Poste", statut=AssetStatus.affecte, entite_id=env["ent_a"].id)
    a4 = Asset(identifiant_interne="ZZ-TEST-PC-04", numero_serie="ZZ-TEST-SN-04", type="Poste", statut=AssetStatus.affecte, entite_id=env["ent_a"].id)
    ab1 = Asset(identifiant_interne="ZZ-TEST-PC-B1", numero_serie="ZZ-TEST-SN-B1", type="Poste", statut=AssetStatus.affecte, entite_id=env["ent_b"].id)
    session.add_all([a1, a2, a3, a4, ab1])
    session.flush()

    now = utcnow()
    m1 = EdrMachine(source_id=src.id, id_edr="edr-1", nom_hote="ZZ-TEST-PC-01", numero_serie="ZZ-TEST-SN-01", derniere_vue_le=now)
    m2 = EdrMachine(source_id=src.id, id_edr="edr-2", nom_hote="ZZ-TEST-PC-02", numero_serie="ZZ-TEST-SN-02", derniere_vue_le=now)
    m3 = EdrMachine(source_id=src.id, id_edr="edr-3", nom_hote="ZZ-TEST-PC-03", numero_serie="ZZ-TEST-SN-03", derniere_vue_le=now)
    m4 = EdrMachine(source_id=src.id, id_edr="edr-4", nom_hote="ZZ-TEST-PC-04", numero_serie="ZZ-TEST-SN-04", derniere_vue_le=now)
    mb1 = EdrMachine(source_id=src.id, id_edr="edr-b1", nom_hote="ZZ-TEST-PC-B1", numero_serie="ZZ-TEST-SN-B1", derniere_vue_le=now)
    m_hors = EdrMachine(source_id=src.id, id_edr="edr-hors", nom_hote="ZZ-TEST-HORS-01", numero_serie="ZZ-TEST-SN-HORS", derniere_vue_le=now)
    session.add_all([m1, m2, m3, m4, mb1, m_hors])
    session.flush()

    # m1, m2, mb1 ont CVE-2026-90001 ; m3 a produit Navigateur Demo ; m_hors a CVE-2026-90001
    session.add_all([
        EdrMachineCve(machine_id=m1.id, cve_id="CVE-2026-90001"),
        EdrMachineCve(machine_id=m2.id, cve_id="CVE-2026-90001"),
        EdrMachineCve(machine_id=mb1.id, cve_id="CVE-2026-90001"),
        EdrMachineCve(machine_id=m_hors.id, cve_id="CVE-2026-90001"),
        EdrMachineLogiciel(machine_id=m3.id, editeur="Demo", produit="Navigateur Demo", version="12.0"),
    ])
    session.commit()
    return src


def test_migration_0061_upgrade_downgrade():
    assert CHEMIN_MIG_0061.exists(), "Migration 0061 absente"
    spec = importlib.util.spec_from_file_location("mig_0061", CHEMIN_MIG_0061)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "0061"
    assert mod.down_revision == "0060"

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with eng.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE certfr_avis_proposes ("
            "id INTEGER PRIMARY KEY, reference VARCHAR(30) NOT NULL, type VARCHAR(8) NOT NULL, "
            "titre VARCHAR(300) NOT NULL, resume VARCHAR(500) NOT NULL, publie_le DATE NOT NULL, "
            "lu_le DATETIME NOT NULL, statut VARCHAR(16) NOT NULL)"
        )
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            mod.upgrade()
        cols_up = {c["name"] for c in sa.inspect(conn).get_columns("certfr_avis_proposes")}
        assert COLONNES_0061.issubset(cols_up)

        with Operations.context(ctx):
            mod.downgrade()
        cols_down = {c["name"] for c in sa.inspect(conn).get_columns("certfr_avis_proposes")}
        assert COLONNES_0061.isdisjoint(cols_down)


def test_reglage_veille_fiches_max_defaut_et_bornes(env_e5):
    session = env_e5["session"]
    assert svc_tickets.veille_fiches_max(session) == 20
    params = svc_tickets.charger_parametres(session)
    assert params["correctif_veille_fiches_max"] == 20

    svc_tickets.sauver_parametres(session, "zz-test-it", None, None, correctif_veille_fiches_max=0)
    assert svc_tickets.veille_fiches_max(session) == 0

    svc_tickets.sauver_parametres(session, "zz-test-it", None, None, correctif_veille_fiches_max=50)
    assert svc_tickets.veille_fiches_max(session) == 50

    with pytest.raises(HTTPException) as exc_neg:
        svc_tickets.sauver_parametres(session, "zz-test-it", None, None, correctif_veille_fiches_max=-1)
    assert exc_neg.value.status_code == 422

    with pytest.raises(HTTPException) as exc_trop:
        svc_tickets.sauver_parametres(session, "zz-test-it", None, None, correctif_veille_fiches_max=51)
    assert exc_trop.value.status_code == 422


def _activer_veille(session: Session, active: bool = True) -> None:
    from app import appsettings

    appsettings.put(session, svc_tickets.CORRECTIF_IMPORT_KEY, "1")
    appsettings.put(session, veille_svc.CLE_VEILLE, "1" if active else "0")


def test_veille_plafond_20_puis_5_et_desactive(env_e5, monkeypatch):
    session = env_e5["session"]
    engine = env_e5["engine"]
    monkeypatch.setattr(veille_svc, "engine", engine)
    _activer_veille(session, True)
    edr_socle.enregistrer_reglages(session, {"actif": True, "mode": "csv"})
    base_date = date(2026, 12, 1)
    for i in range(1, 26):
        _ajouter_avis(session, f"CERTFR-2026-AVI-{9000 + i}", publie_le=base_date + timedelta(days=i))
    session.commit()

    appels: list[str] = []

    def faux_recuperer(ref, *, hote="www.cert.ssi.gouv.fr", timeout_sec=10.0, max_octets=512 * 1024):
        appels.append(ref)
        return _faux_avis(ref)

    monkeypatch.setattr(certfr, "recuperer_avis", faux_recuperer)

    # Cycle 1 : plafond 20 -> 20 fiches demandees (les plus recentes d'abord)
    n1 = veille_svc._enrichir_fiches_edr("www.cert.ssi.gouv.fr", maintenant=utcnow())
    assert n1 == 20
    assert len(appels) == 20
    assert appels[0] == "CERTFR-2026-AVI-9025"

    # Cycle 2 : les 5 restantes
    n2 = veille_svc._enrichir_fiches_edr("www.cert.ssi.gouv.fr", maintenant=utcnow())
    assert n2 == 5
    assert len(appels) == 25

    # Source EDR desactivee -> 0 appel meme avec nouvel avis sans fiche
    _ajouter_avis(session, "CERTFR-2026-AVI-9099", publie_le=date(2026, 12, 30))
    edr_socle.enregistrer_reglages(session, {"actif": False})
    session.commit()
    assert veille_svc._enrichir_fiches_edr("www.cert.ssi.gouv.fr", maintenant=utcnow()) == 0
    assert len(appels) == 25


def test_veille_serveur_lent_rend_la_main_et_echec_3_essais(env_e5, monkeypatch):
    session = env_e5["session"]
    engine = env_e5["engine"]
    monkeypatch.setattr(veille_svc, "engine", engine)
    _activer_veille(session, True)
    edr_socle.enregistrer_reglages(session, {"actif": True, "mode": "csv"})
    _ajouter_avis(session, "CERTFR-2026-AVI-9101", publie_le=date(2026, 12, 26))
    _ajouter_avis(session, "CERTFR-2026-AVI-9102", publie_le=date(2026, 12, 25))
    _ajouter_avis(session, "CERTFR-2026-AVI-9103", publie_le=date(2026, 12, 24))
    session.commit()

    def lent(ref, *, hote="www.cert.ssi.gouv.fr", timeout_sec=10.0, max_octets=512 * 1024):
        time.sleep(0.06)
        return _faux_avis(ref)

    monkeypatch.setattr(certfr, "recuperer_avis", lent)
    t0 = time.monotonic()
    lus = veille_svc._enrichir_fiches_edr("www.cert.ssi.gouv.fr", maintenant=utcnow(), limite_duree_sec=0.05)
    duree = time.monotonic() - t0
    assert lus == 1
    assert duree < 0.5

    # Echec 3 fois (404) sur 9102 -> ne la redemande plus au 4e cycle, tandis que 9103 reussit
    appels_9102 = 0

    def mixte(ref, *, hote="www.cert.ssi.gouv.fr", timeout_sec=10.0, max_octets=512 * 1024):
        nonlocal appels_9102
        if ref == "CERTFR-2026-AVI-9102":
            appels_9102 += 1
            raise certfr.AvisIntrouvableCertFrError()
        return _faux_avis(ref)

    monkeypatch.setattr(certfr, "recuperer_avis", mixte)
    for _ in range(4):
        veille_svc._enrichir_fiches_edr("www.cert.ssi.gouv.fr", maintenant=utcnow())
    assert appels_9102 == 3
    session.expire_all()
    a9102 = session.exec(select(CertfrAvisPropose).where(CertfrAvisPropose.reference == "CERTFR-2026-AVI-9102")).one()
    a9103 = session.exec(select(CertfrAvisPropose).where(CertfrAvisPropose.reference == "CERTFR-2026-AVI-9103")).one()
    assert a9102.fiche_lue_le is None
    assert a9102.fiche_essais == 3
    assert a9103.fiche_lue_le is not None


def test_veille_avis_ecarte_pendant_lecture_ne_rien_ecrire(env_e5, monkeypatch):
    session = env_e5["session"]
    engine = env_e5["engine"]
    monkeypatch.setattr(veille_svc, "engine", engine)
    _activer_veille(session, True)
    edr_socle.enregistrer_reglages(session, {"actif": True, "mode": "csv"})
    _ajouter_avis(session, "CERTFR-2026-AVI-9201", publie_le=date(2026, 12, 26))
    session.commit()

    def ecarte_en_vol(ref, *, hote="www.cert.ssi.gouv.fr", timeout_sec=10.0, max_octets=512 * 1024):
        with Session(engine) as s2:
            veille_svc.ecarter(s2, [ref], env_e5["admin"].id)
            s2.commit()
        return _faux_avis(ref)

    monkeypatch.setattr(certfr, "recuperer_avis", ecarte_en_vol)
    lus = veille_svc._enrichir_fiches_edr("www.cert.ssi.gouv.fr", maintenant=utcnow())
    assert lus == 0
    session.expire_all()
    avis = session.exec(select(CertfrAvisPropose).where(CertfrAvisPropose.reference == "CERTFR-2026-AVI-9201")).one()
    assert avis.statut == "ecarte"
    assert avis.fiche_lue_le is None
    assert avis.fiche_cves is None


def test_e5_01_e5_02_portee_entite_et_audit_fail_closed(env_e5, monkeypatch):
    session = env_e5["session"]
    _creer_cliche_edr(session, env_e5, actif=True)

    # Avis 1 (E5-01) : 3 CVE (m1, m2, mb1 + m_hors = 4 a portee globale ; 2 en entite A) + 1 produit (m3)
    _ajouter_avis(
        session,
        "CERTFR-2026-ALE-901",
        publie_le=date(2026, 12, 25),
        cves=["CVE-2026-90001"],
        produits=["Navigateur Demo"],
        lue=True,
    )
    # Avis 2 (E5-02) : aucune correspondance fiable
    _ajouter_avis(
        session,
        "CERTFR-2026-AVI-9015",
        publie_le=date(2026, 12, 24),
        cves=["CVE-2026-99999"],
        produits=["Pare-feu Materiel Demo"],
        lue=True,
    )
    # Avis 3 : fiche non lue -> jamais aucune_correspondance_fiable
    _ajouter_avis(
        session,
        "CERTFR-2026-AVI-9016",
        publie_le=date(2026, 12, 23),
        lue=False,
    )
    session.commit()

    refs = ["CERTFR-2026-ALE-901", "CERTFR-2026-AVI-9015", "CERTFR-2026-AVI-9016"]

    # 1. Portee globale
    res_global = edr_propositions.compter_avis_edr(
        session, env_e5["admin"], refs, scope=Scope(globale=True)
    )
    par_ref = {c.reference: c for c in res_global.compteurs}
    assert res_global.source_active is True
    assert res_global.machines_kikan_total == 5
    assert res_global.machines_kikan_couvertes == 5
    assert res_global.nb_hors_inventaire == 1

    # E5-01 : 4 CVE (3 Kikan + 1 hors inventaire) et 1 produit, aucun ticket cree
    assert par_ref["CERTFR-2026-ALE-901"].nb_concerne_cve == 4
    assert par_ref["CERTFR-2026-ALE-901"].nb_a_verifier_produit == 1
    assert par_ref["CERTFR-2026-ALE-901"].nb_hors_inventaire == 1
    assert par_ref["CERTFR-2026-ALE-901"].aucune_correspondance_fiable is False
    assert len(session.exec(select(Ticket)).all()) == 0

    # E5-02 : aucune correspondance fiable
    assert par_ref["CERTFR-2026-AVI-9015"].nb_concerne_cve == 0
    assert par_ref["CERTFR-2026-AVI-9015"].nb_a_verifier_produit == 0
    assert par_ref["CERTFR-2026-AVI-9015"].aucune_correspondance_fiable is True

    # Fiche non lue : jamais aucune correspondance fiable
    assert par_ref["CERTFR-2026-AVI-9016"].etat_fiche == "en_attente"
    assert par_ref["CERTFR-2026-AVI-9016"].aucune_correspondance_fiable is False

    # Aucune fuite de nom de machine ni de CVE dans la reponse JSON ni dans l'audit
    corps_json = res_global.model_dump_json()
    assert "ZZ-TEST-PC" not in corps_json
    assert "CVE-2026-90001" not in corps_json
    traces = session.exec(select(AuditLog).where(AuditLog.action == "edr_avis_compteurs_lecture")).all()
    assert len(traces) == 1
    assert "ZZ-TEST-PC" not in (traces[0].detail or "")
    assert "CVE-2026-90001" not in (traces[0].detail or "")

    # 2. Portee limitee a l'entite A : ni entite B (mb1) ni hors inventaire (m_hors) ne sont comptes
    res_ent_a = edr_propositions.compter_avis_edr(
        session, env_e5["admin"], refs, scope=Scope(globale=False, ids=frozenset({env_e5["ent_a"].id}))
    )
    par_ref_a = {c.reference: c for c in res_ent_a.compteurs}
    assert res_ent_a.machines_kikan_total == 4
    assert res_ent_a.machines_kikan_couvertes == 4
    assert res_ent_a.nb_hors_inventaire == 0
    assert par_ref_a["CERTFR-2026-ALE-901"].nb_concerne_cve == 2
    assert par_ref_a["CERTFR-2026-ALE-901"].nb_a_verifier_produit == 1
    assert par_ref_a["CERTFR-2026-ALE-901"].nb_hors_inventaire == 0

    # 2b. Budget temps depasse -> calcul partiel (tronque=True, aucune_correspondance_fiable=False)
    res_partiel = edr_propositions.compter_avis_edr(
        session, env_e5["admin"], ["CERTFR-2026-AVI-9015"], scope=Scope(globale=True), max_duree_page_sec=0.0
    )
    assert res_partiel.compteurs[0].tronque is True
    assert "duree_page" in res_partiel.compteurs[0].motifs_troncature
    assert res_partiel.compteurs[0].aucune_correspondance_fiable is False

    # 3. Audit fail-closed -> 503 sans donnee
    def audit_ko(*args, **kwargs):
        raise JournalOccupe()

    monkeypatch.setattr(edr_propositions, "audit_scelle", audit_ko)
    with pytest.raises(JournalOccupe):
        edr_propositions.compter_avis_edr(session, env_e5["admin"], refs, scope=Scope(globale=True))


async def _post_asgi(app_asgi, path: str, body: dict) -> int:
    payload = json.dumps(body).encode("utf-8")
    envoye = False
    status_recu = 0

    async def receive():
        nonlocal envoye
        if envoye:
            return {"type": "http.request", "body": b"", "more_body": False}
        envoye = True
        return {"type": "http.request", "body": payload, "more_body": False}

    async def send(msg):
        nonlocal status_recu
        if msg["type"] == "http.response.start":
            status_recu = msg["status"]

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": [(b"content-type", b"application/json")],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }
    await app_asgi(scope, receive, send)
    return status_recu


@pytest.mark.parametrize("cle_compte", ["rh", "lect", "dem"])
def test_route_compteurs_edr_roles_non_informatique_404_neutre(env_e5, cle_compte):
    test_app = FastAPI()
    test_app.include_router(router_avis.router)
    compte = env_e5[cle_compte]
    test_app.dependency_overrides[get_session] = lambda: env_e5["session"]
    test_app.dependency_overrides[auth.get_current_account] = lambda: compte
    test_app.dependency_overrides[scope_dep] = lambda: Scope(globale=True)

    status = asyncio.run(
        _post_asgi(test_app, "/correctifs/avis/compteurs-edr", {"references": ["CERTFR-2026-AVI-9999"]})
    )
    assert status == 404


def test_lot_b_p1_csv_sans_donnees_et_zero_machine_visible_jamais_fiable(env_e5):
    session = env_e5["session"]
    edr_socle.enregistrer_reglages(session, {"actif": True, "mode": "csv"})
    _ajouter_avis(
        session,
        "CERTFR-2026-AVI-9301",
        publie_le=date(2026, 12, 25),
        cves=["CVE-2026-99001"],
        produits=["Produit Inconnu 1"],
        lue=True,
    )
    session.commit()

    # 1. Mode CSV sans aucun import : etat_cves=non_lue, etat_logiciels=non_lue, jamais fiable
    res_vide = edr_propositions.compter_avis_edr(
        session, env_e5["admin"], ["CERTFR-2026-AVI-9301"], scope=Scope(globale=True)
    )
    assert res_vide.etat_cves == "non_lue"
    assert res_vide.etat_logiciels == "non_lue"
    assert res_vide.compteurs[0].aucune_correspondance_fiable is False

    # 2. Mode CSV avec machine et CVE mais aucun logiciel -> etat_cves=lue, etat_logiciels=non_lue, pas fiable
    src = EdrSource(nom="ZZ-TEST-CSV-SANS-LOG", mode="csv", derniere_lecture_le=utcnow())
    session.add(src)
    session.flush()
    mach = EdrMachine(source_id=src.id, id_edr="ZZ-TEST-CSV-M1", nom_hote="ZZ-TEST-CSV-PC1", derniere_vue_le=utcnow())
    session.add(mach)
    session.flush()
    session.add(EdrMachineCve(machine_id=mach.id, cve_id="CVE-2026-90099"))
    session.commit()

    res_partiel = edr_propositions.compter_avis_edr(
        session, env_e5["admin"], ["CERTFR-2026-AVI-9301"], scope=Scope(globale=True)
    )
    assert res_partiel.etat_cves == "lue"
    assert res_partiel.etat_logiciels == "non_lue"
    assert res_partiel.compteurs[0].aucune_correspondance_fiable is False

    # 3. Ajout d'un logiciel -> etat_cves=lue, etat_logiciels=lue ; mais sur une portee sans machine visible -> jamais fiable
    session.add(EdrMachineLogiciel(machine_id=mach.id, produit="Autre App", version="1.0"))
    session.commit()

    res_global = edr_propositions.compter_avis_edr(
        session, env_e5["admin"], ["CERTFR-2026-AVI-9301"], scope=Scope(globale=True)
    )
    assert res_global.etat_cves == "lue"
    assert res_global.etat_logiciels == "lue"
    assert res_global.compteurs[0].aucune_correspondance_fiable is True

    res_portee_vide = edr_propositions.compter_avis_edr(
        session,
        env_e5["admin"],
        ["CERTFR-2026-AVI-9301"],
        scope=Scope(globale=False, ids=frozenset({env_e5["ent_b"].id})),
    )
    assert res_portee_vide.compteurs[0].aucune_correspondance_fiable is False


def test_lot_b_p2_fiche_vide_et_json_illisible(env_e5):
    session = env_e5["session"]
    _creer_cliche_edr(session, env_e5, actif=True)
    _ajouter_avis(session, "CERTFR-2026-AVI-9311", publie_le=date(2026, 12, 25), cves=[], produits=[], lue=True)
    avis_corrompu = CertfrAvisPropose(
        reference="CERTFR-2026-AVI-9312",
        type="avis",
        titre="ZZ-TEST JSON casse",
        resume="Resume fictif",
        publie_le=date(2026, 12, 25),
        lu_le=utcnow(),
        statut=certfr_veille.A_VALIDER,
        fiche_lue_le=utcnow(),
        fiche_cves="{json-invalide",
        fiche_produits="[]",
        fiche_tronquee=False,
        fiche_essais=0,
    )
    session.add(avis_corrompu)
    session.commit()

    res = edr_propositions.compter_avis_edr(
        session,
        env_e5["admin"],
        ["CERTFR-2026-AVI-9311", "CERTFR-2026-AVI-9312"],
        scope=Scope(globale=True),
    )
    par_ref = {c.reference: c for c in res.compteurs}
    assert par_ref["CERTFR-2026-AVI-9311"].etat_fiche == "vide"
    assert par_ref["CERTFR-2026-AVI-9311"].aucune_correspondance_fiable is False
    assert par_ref["CERTFR-2026-AVI-9312"].etat_fiche == "echec"
    assert par_ref["CERTFR-2026-AVI-9312"].aucune_correspondance_fiable is False


def test_lot_b_p5_panne_reseau_ne_compte_pas_et_arrete_apres_2_de_suite(env_e5, monkeypatch):
    session = env_e5["session"]
    engine = env_e5["engine"]
    monkeypatch.setattr(veille_svc, "engine", engine)
    _activer_veille(session, True)
    edr_socle.enregistrer_reglages(session, {"actif": True, "mode": "csv"})
    for i in range(1, 5):
        _ajouter_avis(session, f"CERTFR-2026-AVI-940{i}", publie_le=date(2026, 12, 20 + i))
    session.commit()

    appels: list[str] = []

    def panne(ref, *, hote="www.cert.ssi.gouv.fr", timeout_sec=10.0, max_octets=512 * 1024):
        appels.append(ref)
        if len(appels) == 1:
            raise certfr.DelaiCertFrError()
        raise certfr.CertFrInjoignableError()

    monkeypatch.setattr(certfr, "recuperer_avis", panne)
    lus = veille_svc._enrichir_fiches_edr("www.cert.ssi.gouv.fr", maintenant=utcnow())
    assert lus == 0
    assert len(appels) == 2

    session.expire_all()
    for i in range(1, 5):
        a = session.exec(select(CertfrAvisPropose).where(CertfrAvisPropose.reference == f"CERTFR-2026-AVI-940{i}")).one()
        assert a.fiche_essais == 0
        assert a.fiche_lue_le is None


def test_lot_b_p7_desactivation_pendant_cycle_et_lire_si_due_tolerant(env_e5, monkeypatch):
    from contextlib import contextmanager

    session = env_e5["session"]
    engine = env_e5["engine"]
    monkeypatch.setattr(veille_svc, "engine", engine)
    _activer_veille(session, True)
    edr_socle.enregistrer_reglages(session, {"actif": True, "mode": "csv"})
    _ajouter_avis(session, "CERTFR-2026-AVI-9501", publie_le=date(2026, 12, 26))
    _ajouter_avis(session, "CERTFR-2026-AVI-9502", publie_le=date(2026, 12, 25))
    session.commit()

    appels: list[str] = []

    def coupe_edr_apres_premiere(ref, *, hote="www.cert.ssi.gouv.fr", timeout_sec=10.0, max_octets=512 * 1024):
        appels.append(ref)
        with Session(engine) as s2:
            edr_socle.enregistrer_reglages(s2, {"actif": False})
            s2.commit()
        return _faux_avis(ref)

    monkeypatch.setattr(certfr, "recuperer_avis", coupe_edr_apres_premiere)
    lus = veille_svc._enrichir_fiches_edr("www.cert.ssi.gouv.fr", maintenant=utcnow())
    assert lus == 1
    assert appels == ["CERTFR-2026-AVI-9501"]

    # Reactiver EDR et couper la veille apres 1 fiche (avec 2 avis sans fiche)
    _ajouter_avis(session, "CERTFR-2026-AVI-9503", publie_le=date(2026, 12, 24))
    edr_socle.enregistrer_reglages(session, {"actif": True})
    session.commit()
    appels.clear()

    def coupe_veille_apres_premiere(ref, *, hote="www.cert.ssi.gouv.fr", timeout_sec=10.0, max_octets=512 * 1024):
        appels.append(ref)
        with Session(engine) as s2:
            _activer_veille(s2, False)
            s2.commit()
        return _faux_avis(ref)

    monkeypatch.setattr(certfr, "recuperer_avis", coupe_veille_apres_premiere)
    lus2 = veille_svc._enrichir_fiches_edr("www.cert.ssi.gouv.fr", maintenant=utcnow())
    assert lus2 == 1
    assert appels == ["CERTFR-2026-AVI-9502"]

    # Passage par lire_si_due : une erreur dans _enrichir_fiches_edr laisse les avis enregistres
    _activer_veille(session, True)
    veille_svc._ecrire_etat(session, {"activee_le": "2026-12-01T00:00:00Z"})
    session.commit()

    @contextmanager
    def faux_verrou(_cle):
        yield True

    entree = certfr_veille.EntreeFluxCertFr(
        reference="CERTFR-2026-AVI-9599",
        type_doc="avis",
        annee=2026,
        numero=9599,
        titre="ZZ-TEST Avis conserve malgre panne fiches",
        resume="Resume fictif",
        publie_le=date(2026, 12, 29),
        url_source="https://www.cert.ssi.gouv.fr/avis/CERTFR-2026-AVI-9599/",
    )
    lecture = certfr_veille.ResultatLectureFlux(
        avis=certfr_veille.ResultatFluxCertFr(type_doc="avis", entrees=(entree,)),
        alertes=certfr_veille.ResultatFluxCertFr(type_doc="alerte", entrees=()),
    )
    monkeypatch.setattr(veille_svc, "verrou_unique", faux_verrou)
    monkeypatch.setattr(certfr_veille, "lire_deux_flux", lambda hote: lecture)
    monkeypatch.setattr(veille_svc, "_enrichir_fiches_edr", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("panne fiches")))

    assert veille_svc.lire_si_due(utcnow()) is True
    session.expire_all()
    conserve = session.exec(select(CertfrAvisPropose).where(CertfrAvisPropose.reference == "CERTFR-2026-AVI-9599")).first()
    assert conserve is not None
    assert conserve.statut == certfr_veille.A_VALIDER


def test_etats_parties_csv_machine_disparue_ne_rend_pas_lue(env_e5):
    session = env_e5["session"]
    now = utcnow()
    edr_socle.enregistrer_reglages(
        session,
        {"actif": True, "mode": "csv", "types_materiel_suivis_ids": [env_e5["type_poste"].id]},
    )
    src = EdrSource(nom="ZZ-TEST-SRC-CSV-DISP", mode="csv", derniere_lecture_le=now, dernier_statut="ok")
    session.add(src)
    session.flush()

    m_active = EdrMachine(
        source_id=src.id,
        id_edr="edr-act-1",
        nom_hote="ZZ-TEST-PC-ACT-1",
        numero_serie="ZZ-TEST-SN-ACT-1",
        derniere_vue_le=now,
        disparue_le=None,
    )
    m_disparue = EdrMachine(
        source_id=src.id,
        id_edr="edr-disp-1",
        nom_hote="ZZ-TEST-PC-DISP-1",
        numero_serie="ZZ-TEST-SN-DISP-1",
        derniere_vue_le=now - timedelta(hours=2),
        disparue_le=now - timedelta(hours=1),
    )
    session.add_all([m_active, m_disparue])
    session.flush()

    session.add_all([
        EdrMachineCve(machine_id=m_disparue.id, cve_id="CVE-2026-98001"),
        EdrMachineLogiciel(machine_id=m_active.id, editeur="Demo", produit="Outil Demo", version="1.0"),
    ])
    _ajouter_avis(
        session,
        "CERTFR-2026-AVI-9601",
        publie_le=date(2026, 12, 26),
        cves=["CVE-2026-99999"],
        produits=["Pare-feu Inexistant Demo"],
        lue=True,
    )
    session.commit()

    res = edr_propositions.compter_avis_edr(
        session, env_e5["admin"], ["CERTFR-2026-AVI-9601"], scope=Scope(globale=True)
    )
    assert res.etat_cves == "non_lue"
    assert res.etat_logiciels == "lue"
    assert len(res.compteurs) == 1
    assert res.compteurs[0].aucune_correspondance_fiable is False


def test_etats_parties_csv_deux_sources_une_seule_a_cves(env_e5):
    session = env_e5["session"]
    now = utcnow()
    edr_socle.enregistrer_reglages(
        session,
        {"actif": True, "mode": "csv", "types_materiel_suivis_ids": [env_e5["type_poste"].id]},
    )
    src1 = EdrSource(nom="ZZ-TEST-SRC-CSV-1", mode="csv", derniere_lecture_le=now, dernier_statut="ok")
    src2 = EdrSource(nom="ZZ-TEST-SRC-CSV-2", mode="csv", derniere_lecture_le=now, dernier_statut="ok")
    session.add_all([src1, src2])
    session.flush()

    m1 = EdrMachine(
        source_id=src1.id,
        id_edr="edr-s1-1",
        nom_hote="ZZ-TEST-PC-S1",
        numero_serie="ZZ-TEST-SN-S1",
        derniere_vue_le=now,
    )
    m2 = EdrMachine(
        source_id=src2.id,
        id_edr="edr-s2-1",
        nom_hote="ZZ-TEST-PC-S2",
        numero_serie="ZZ-TEST-SN-S2",
        derniere_vue_le=now,
    )
    session.add_all([m1, m2])
    session.flush()

    session.add_all([
        EdrMachineCve(machine_id=m1.id, cve_id="CVE-2026-98001"),
        EdrMachineLogiciel(machine_id=m1.id, editeur="Demo", produit="Outil Demo A", version="1.0"),
        EdrMachineLogiciel(machine_id=m2.id, editeur="Demo", produit="Outil Demo B", version="2.0"),
    ])
    _ajouter_avis(
        session,
        "CERTFR-2026-AVI-9602",
        publie_le=date(2026, 12, 26),
        cves=["CVE-2026-99999"],
        produits=["Pare-feu Inexistant Demo"],
        lue=True,
    )
    session.commit()

    res = edr_propositions.compter_avis_edr(
        session, env_e5["admin"], ["CERTFR-2026-AVI-9602"], scope=Scope(globale=True)
    )
    assert res.etat_cves == "non_lue"
    assert res.etat_logiciels == "lue"
    assert len(res.compteurs) == 1
    assert res.compteurs[0].aucune_correspondance_fiable is False


def test_etats_parties_csv_deux_sources_completes_aucune_correspondance_fiable(env_e5):
    session = env_e5["session"]
    now = utcnow()
    edr_socle.enregistrer_reglages(
        session,
        {"actif": True, "mode": "csv", "types_materiel_suivis_ids": [env_e5["type_poste"].id]},
    )
    src1 = EdrSource(nom="ZZ-TEST-SRC-CSV-C1", mode="csv", derniere_lecture_le=now, dernier_statut="ok")
    src2 = EdrSource(nom="ZZ-TEST-SRC-CSV-C2", mode="csv", derniere_lecture_le=now, dernier_statut="ok")
    session.add_all([src1, src2])
    session.flush()

    m1 = EdrMachine(
        source_id=src1.id,
        id_edr="edr-c1-1",
        nom_hote="ZZ-TEST-PC-C1",
        numero_serie="ZZ-TEST-SN-C1",
        derniere_vue_le=now,
    )
    m2 = EdrMachine(
        source_id=src2.id,
        id_edr="edr-c2-1",
        nom_hote="ZZ-TEST-PC-C2",
        numero_serie="ZZ-TEST-SN-C2",
        derniere_vue_le=now,
    )
    session.add_all([m1, m2])
    session.flush()

    session.add_all([
        EdrMachineCve(machine_id=m1.id, cve_id="CVE-2026-98001"),
        EdrMachineCve(machine_id=m2.id, cve_id="CVE-2026-98002"),
        EdrMachineLogiciel(machine_id=m1.id, editeur="Demo", produit="Outil Demo A", version="1.0"),
        EdrMachineLogiciel(machine_id=m2.id, editeur="Demo", produit="Outil Demo B", version="2.0"),
    ])
    _ajouter_avis(
        session,
        "CERTFR-2026-AVI-9603",
        publie_le=date(2026, 12, 26),
        cves=["CVE-2026-99999"],
        produits=["Pare-feu Inexistant Demo"],
        lue=True,
    )
    session.commit()

    res = edr_propositions.compter_avis_edr(
        session, env_e5["admin"], ["CERTFR-2026-AVI-9603"], scope=Scope(globale=True)
    )
    assert res.etat_cves == "lue"
    assert res.etat_logiciels == "lue"
    assert len(res.compteurs) == 1
    assert res.compteurs[0].aucune_correspondance_fiable is True


def test_lot_b_http_500_ne_bloque_pas_suivants_et_410_compte_comme_404(env_e5, monkeypatch):
    session = env_e5["session"]
    engine = env_e5["engine"]
    monkeypatch.setattr(veille_svc, "engine", engine)
    _activer_veille(session, True)
    edr_socle.enregistrer_reglages(session, {"actif": True, "mode": "csv"})
    _ajouter_avis(session, "CERTFR-2026-AVI-9703", publie_le=date(2026, 12, 26))
    _ajouter_avis(session, "CERTFR-2026-AVI-9702", publie_le=date(2026, 12, 25))
    _ajouter_avis(session, "CERTFR-2026-AVI-9701", publie_le=date(2026, 12, 24))
    session.commit()

    appels: list[str] = []

    def deux_500_puis_ok(ref, *, hote="www.cert.ssi.gouv.fr", timeout_sec=10.0, max_octets=512 * 1024):
        appels.append(ref)
        if ref in ("CERTFR-2026-AVI-9703", "CERTFR-2026-AVI-9702"):
            raise certfr.ErreurHttpCertFrError()
        return _faux_avis(ref)

    monkeypatch.setattr(certfr, "recuperer_avis", deux_500_puis_ok)
    lus = veille_svc._enrichir_fiches_edr("www.cert.ssi.gouv.fr", maintenant=utcnow())
    assert lus == 1
    assert appels == ["CERTFR-2026-AVI-9703", "CERTFR-2026-AVI-9702", "CERTFR-2026-AVI-9701"]

    session.expire_all()
    a3 = session.exec(select(CertfrAvisPropose).where(CertfrAvisPropose.reference == "CERTFR-2026-AVI-9703")).one()
    a2 = session.exec(select(CertfrAvisPropose).where(CertfrAvisPropose.reference == "CERTFR-2026-AVI-9702")).one()
    a1 = session.exec(select(CertfrAvisPropose).where(CertfrAvisPropose.reference == "CERTFR-2026-AVI-9701")).one()
    assert a3.fiche_essais == 0 and a3.fiche_lue_le is None
    assert a2.fiche_essais == 0 and a2.fiche_lue_le is None
    assert a1.fiche_lue_le is not None

    # Verification 410 dans certfr._telecharger_json -> AvisIntrouvableCertFrError
    class _FausseReponse410:
        status = 410
        headers = {}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    class _FausseSession410:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def get(self, *a, **kw):
            return _FausseReponse410()

    monkeypatch.setattr(certfr.netguard, "probleme_hote", lambda *a, **kw: None)
    monkeypatch.setattr(certfr.aiohttp, "TCPConnector", lambda *a, **kw: object())
    monkeypatch.setattr(certfr.aiohttp, "ClientSession", _FausseSession410)
    with pytest.raises(certfr.AvisIntrouvableCertFrError):
        asyncio.run(
            certfr._telecharger_json(
                "https://www.cert.ssi.gouv.fr/avis/CERTFR-2026-AVI-9703/json/",
                timeout_sec=2.0,
                max_octets=1024,
            )
        )


def test_lot_b_apres_echeance_3s_evalue_uniquement_machines_avec_cve_memes_nombres(env_e5, monkeypatch):
    from app import edr_moteur

    session = env_e5["session"]
    _creer_cliche_edr(session, env_e5, actif=True)
    # _creer_cliche_edr cree 6 machines visibles dont 4 ont CVE-2026-90001 (m1, m2, mb1, m_hors)
    # et 2 sans CVE (m3, m4).
    _ajouter_avis(
        session,
        "CERTFR-2026-AVI-9801",
        publie_le=date(2026, 12, 26),
        cves=["CVE-2026-90001"],
        produits=["Navigateur Demo"],
        lue=True,
    )
    session.commit()

    tailles_evaluees: list[int] = []
    orig = edr_moteur.evaluer_machines_avis

    def espion(machines, avis, **kw):
        tailles_evaluees.append(len(machines))
        return orig(machines, avis, **kw)

    monkeypatch.setattr(edr_moteur, "evaluer_machines_avis", espion)

    res = edr_propositions.compter_avis_edr(
        session,
        env_e5["admin"],
        ["CERTFR-2026-AVI-9801"],
        scope=Scope(globale=True),
        max_duree_page_sec=0.0,
    )
    assert tailles_evaluees == [4]
    assert len(res.compteurs) == 1
    c = res.compteurs[0]
    assert c.tronque is True
    assert "duree_page" in c.motifs_troncature
    assert c.nb_concerne_cve == 4
    assert c.nb_a_verifier_produit == 0
    assert c.nb_hors_inventaire == 1
    assert c.nb_sans_correspondance == 2
    assert c.aucune_correspondance_fiable is False

