# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Claude, Anthropic).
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
"""Purge des machines des sources EDR qui ne sont plus lues (source coupee, sans lecture reussie depuis N jours).

SQLite memoire, donnees fictives ZZ-TEST-* / DEMO-*, aucun appel reseau. ASCII strict.
"""
from datetime import date, datetime, timedelta
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import appsettings, edr_import, edr_socle, reminders  # noqa: F401
from app.models import (
    Account,
    Asset,
    AuditLog,
    CertfrAvisPropose,
    EdrMachine,
    EdrMachineCve,
    EdrMachineLogiciel,
    EdrSource,
    Ticket,
    utcnow,
)
from test_edr_import import _creer_jeton, env_test  # noqa: F401

NOW = datetime(2026, 12, 31, 8, 0, 0)
CHAMP = "conservation_sans_lecture_jours"


def _regler(s, **valeurs):
    edr_socle.enregistrer_reglages(s, valeurs)
    s.commit()


def _source(s, nom="ZZ-TEST-SRC", mode="csv", lue_il_y_a=None):
    lue = None if lue_il_y_a is None else NOW - timedelta(days=lue_il_y_a)
    src = EdrSource(nom=nom, mode=mode, derniere_lecture_le=lue, dernier_statut=None if lue is None else "ok")
    s.add(src)
    s.flush()
    return src


def _machine(s, src, ident="DEMO-PC-01"):
    m = EdrMachine(source_id=src.id, id_edr=ident, nom_hote=ident, derniere_vue_le=NOW - timedelta(days=100))
    s.add(m)
    s.flush()
    s.add(EdrMachineCve(machine_id=m.id, cve_id="CVE-2026-90001"))
    s.add(EdrMachineLogiciel(machine_id=m.id, produit="Outil Demo", version="1.0"))
    s.commit()
    return m


def _restantes(s):
    return (
        len(s.exec(select(EdrMachine)).all()),
        len(s.exec(select(EdrMachineCve)).all()),
        len(s.exec(select(EdrMachineLogiciel)).all()),
    )


@pytest.fixture()
def session(env_test):
    with Session(env_test["engine"]) as s:
        yield s


def test_defaut_et_bornes_du_reglage(session):
    assert edr_socle.lire_reglages(session)[CHAMP] == 30
    appsettings.put(session, edr_socle.CLE_CONSERVATION_SANS_LECTURE_JOURS, "illisible")
    assert edr_socle.lire_reglages(session)[CHAMP] == 365


def test_source_coupee_non_lue_effacee_avec_trace_sans_nom(session):
    _regler(session, actif=False)
    src = _source(session, lue_il_y_a=31)
    _machine(session, src)
    assert edr_import.purger_sources_non_lues(session, NOW) == 1
    assert _restantes(session) == (0, 0, 0)
    assert session.get(EdrSource, src.id) is not None
    (trace,) = session.exec(select(AuditLog).where(AuditLog.action == "edr_purge")).all()
    assert "machines supprimees : 1" in trace.detail
    assert "DEMO-" not in trace.detail and "ZZ-TEST" not in trace.detail and "CVE-" not in trace.detail


def test_source_du_mode_non_retenu_effacee(session):
    _regler(session, actif=True, mode="csv")
    _machine(session, _source(session, mode="api", lue_il_y_a=31))
    assert edr_import.purger_sources_non_lues(session, NOW) == 1
    assert _restantes(session) == (0, 0, 0)


def test_lue_depuis_moins_de_n_jours_conservee(session):
    _regler(session, actif=False)
    _machine(session, _source(session, lue_il_y_a=29))
    assert edr_import.purger_sources_non_lues(session, NOW) == 0
    assert _restantes(session) == (1, 1, 1)


def test_delai_regle_respecte(session):
    _regler(session, actif=False, conservation_sans_lecture_jours=90)
    _machine(session, _source(session, lue_il_y_a=60))
    assert edr_import.purger_sources_non_lues(session, NOW) == 0
    _regler(session, conservation_sans_lecture_jours=45)
    assert edr_import.purger_sources_non_lues(session, NOW) == 1


@pytest.mark.parametrize("mode", ["csv", "api"])
def test_source_active_dont_les_lectures_echouent_conservee(session, mode):
    _regler(session, actif=True, mode=mode)
    src = _source(session, mode=mode, lue_il_y_a=400)
    src.dernier_statut = "erreur"
    session.add(src)
    _machine(session, src)
    assert edr_import.purger_sources_non_lues(session, NOW) == 0
    assert _restantes(session) == (1, 1, 1)


def test_source_jamais_lue_sans_erreur(session):
    _regler(session, actif=False)
    src = _source(session)
    session.commit()
    assert edr_import.purger_sources_non_lues(session, NOW) == 0
    assert session.get(EdrSource, src.id) is not None


def test_plafond_par_passage(session, monkeypatch):
    monkeypatch.setattr(edr_socle, "PURGE_LOT_MAX", 1)
    _regler(session, actif=False)
    src = _source(session, lue_il_y_a=31)
    _machine(session, src, "DEMO-PC-01")
    _machine(session, src, "DEMO-PC-02")
    assert edr_import.purger_sources_non_lues(session, NOW) == 1
    assert edr_import.purger_sources_non_lues(session, NOW) == 1


def test_parc_tickets_et_avis_jamais_effaces(session):
    session.add(Asset(categorie="PC", type="PC Portable", numero_serie="DEMO-SN-1", identifiant_interne="DEMO-PC-01"))
    session.add(Ticket(reference="DEMO-T1", titre="DEMO ticket", nature_code="incident"))
    session.add(CertfrAvisPropose(reference="CERTFR-2026-AVI-0001", type="AVI", titre="DEMO avis",
                                  publie_le=date(2026, 12, 1), lu_le=NOW))
    _regler(session, actif=False)
    _machine(session, _source(session, lue_il_y_a=31))
    assert edr_import.purger_sources_non_lues(session, NOW) == 1
    assert len(session.exec(select(Asset)).all()) == 1
    assert len(session.exec(select(Ticket)).all()) == 1
    assert len(session.exec(select(CertfrAvisPropose)).all()) == 1


def test_planificateur_lance_la_purge(monkeypatch):
    import inspect

    assert "edr_import.purger_sources_non_lues" in inspect.getsource(reminders.tick)


@pytest.mark.parametrize("valeur", [6, 366, True, "30", 1.5])
@pytest.mark.parametrize("chemin", ["/edr/reglages", "/v1/edr/reglages"])
def test_api_valeur_invalide_422(env_test, chemin, valeur):
    tok = _creer_jeton(env_test["engine"], ["edr_lecture", "edr_ecriture"])
    r = env_test["client"].put(chemin, headers={"Authorization": f"Bearer {tok}"}, json={CHAMP: valeur})
    assert r.status_code == 422, r.text


def test_api_baisse_confirmee_a_l_ecran_refusee_sur_v1(env_test):
    client = env_test["client"]
    tok = _creer_jeton(env_test["engine"], ["edr_lecture", "edr_ecriture"])
    h = {"Authorization": f"Bearer {tok}"}
    assert client.get("/v1/edr/reglages", headers=h).json()[CHAMP] == 30
    assert client.put("/v1/edr/reglages", headers=h, json={CHAMP: 15}).status_code == 422
    assert client.put("/v1/edr/reglages?dry_run=true", headers=h, json={CHAMP: 15}).status_code == 422
    assert client.put("/v1/edr/reglages", headers=h, json={CHAMP: 60}).json()[CHAMP] == 60
    assert client.put("/edr/reglages", json={CHAMP: 15}).status_code == 409
    perimee = client.put("/edr/reglages", json={CHAMP: 15, CHAMP + "_actuelle": 30})
    assert perimee.status_code == 409
    ok = client.put("/edr/reglages", json={CHAMP: 15, CHAMP + "_actuelle": 60})
    assert ok.status_code == 200 and ok.json()[CHAMP] == 15


def test_api_droits_identiques_aux_autres_reglages(env_test):
    client = env_test["client"]
    env_test["compte_courant"]["compte"] = Account(id=2, username="zz-test-rh", role="rh", active=True)
    reference = client.put("/edr/reglages", json={"conservation_jours": 45})
    reponse = client.put("/edr/reglages", json={CHAMP: 45})
    assert (reponse.status_code, reponse.json()) == (reference.status_code, reference.json())
    tok = _creer_jeton(env_test["engine"], ["edr_lecture"])
    refus = client.put("/v1/edr/reglages", headers={"Authorization": f"Bearer {tok}"}, json={CHAMP: 45})
    assert refus.status_code == 403


def _source_lue(engine, jours=40, mode="csv"):
    with Session(engine) as s:
        src = _source(s, mode=mode)
        src.derniere_lecture_le = utcnow() - timedelta(days=jours)
        _machine(s, src)


def _purger(engine, dans_jours):
    with Session(engine) as s:
        return edr_import.purger_sources_non_lues(s, utcnow() + timedelta(days=dans_jours))


def _coupure_brute(engine):
    with Session(engine) as s:
        return appsettings.get(s, edr_socle.CLE_COUPURE_LE)


@pytest.mark.parametrize("coupure", [{"actif": False}, {"mode": "api"}], ids=["desactivation", "changement_de_mode"])
@pytest.mark.parametrize("chemin", ["/edr/reglages", "/v1/edr/reglages"])
def test_delai_compte_depuis_la_coupure(env_test, chemin, coupure):
    client, engine = env_test["client"], env_test["engine"]
    tok = _creer_jeton(engine, ["edr_lecture", "edr_ecriture"])
    h = {"Authorization": f"Bearer {tok}"}
    assert client.put(chemin, headers=h, json={"actif": True, "mode": "csv"}).status_code == 200
    _source_lue(engine)
    reponse = client.put(chemin, headers=h, json=coupure)
    assert reponse.status_code == 200, reponse.text
    assert _purger(engine, 0) == 0
    assert _purger(engine, 29) == 0
    assert _purger(engine, 31) == 1


@pytest.mark.parametrize("valeurs", [{"actif": False}, {"mode": "api"}, {"seuil_alerte_heures": 72}])
def test_date_de_coupure_inchangee_sans_nouvelle_coupure(env_test, monkeypatch, valeurs):
    with Session(env_test["engine"]) as s:
        _regler(s, actif=True, mode="api")
        monkeypatch.setattr(edr_socle, "utcnow", lambda: NOW - timedelta(days=10))
        _regler(s, actif=False)
        monkeypatch.setattr(edr_socle, "utcnow", lambda: NOW)
        _regler(s, **valeurs)
    assert _coupure_brute(env_test["engine"]) == (NOW - timedelta(days=10)).isoformat()


def test_reactivation_ne_date_pas_de_coupure(env_test):
    with Session(env_test["engine"]) as s:
        _regler(s, actif=True, mode="csv")
    assert _coupure_brute(env_test["engine"]) is None


def test_dry_run_n_ecrit_aucune_date(env_test):
    client, engine = env_test["client"], env_test["engine"]
    tok = _creer_jeton(engine, ["edr_lecture", "edr_ecriture"])
    h = {"Authorization": f"Bearer {tok}"}
    assert client.put("/edr/reglages", json={"actif": True}).status_code == 200
    for valeurs in ({"actif": False}, {"mode": "api"}):
        assert client.put("/v1/edr/reglages?dry_run=true", headers=h, json=valeurs).status_code == 200
    assert _coupure_brute(engine) is None


@pytest.mark.parametrize("illisible", ["illisible", "", "2026-12-31T08:00:00+00:00"])
def test_date_de_coupure_illisible_derniere_lecture_seule(session, illisible):
    _regler(session, actif=False)
    appsettings.put(session, edr_socle.CLE_COUPURE_LE, illisible)
    _machine(session, _source(session, lue_il_y_a=31))
    assert edr_import.purger_sources_non_lues(session, NOW) == 1


def test_date_de_coupure_ni_modifiable_ni_exposee(env_test):
    client = env_test["client"]
    assert client.put("/edr/reglages", json={"actif": True}).status_code == 200
    coupee = client.put("/edr/reglages", json={"actif": False})
    assert "coupure" not in coupee.text
    assert client.put("/edr/reglages", json={"coupure_le": "2020-01-01T00:00:00"}).status_code == 422
    assert edr_socle.CLE_COUPURE_LE in edr_socle.CLES_REGLAGES
