# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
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

"""Lot 6 : equivalents /v1 des durees de previsions, statistiques et renouvellements.

ASCII strict : les accents sont ecrits en echappements unicode.
"""
import os
import secrets
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlmodel import Session, SQLModel, create_engine, select

from app import appsettings, confirmation_regles, confirmations, durees_reglages, parametrage_api
from app.models import AuditLog, Setting
from app.routers import api_v1
from app.scope import GLOBAL, Scope


@pytest.fixture
def session():
    eng = create_engine("sqlite://")
    SQLModel.metadata.create_all(eng)
    with Session(eng) as s:
        yield s


def _auth(droits, *, global_=True, assistant=False, actor="api:test"):
    def need(droit):
        if droit not in droits:
            raise HTTPException(403, "Droit insuffisant")
    return SimpleNamespace(need=need, has=lambda d: d in droits,
                           scope=Scope(GLOBAL) if global_ else Scope(globale=False, ids=frozenset({1}),
                                                                     ancestors=frozenset()),
                           assistant=assistant, actor=actor, account=None, delegation=None, token=None)


@pytest.mark.parametrize("modele, kwargs", [
    (api_v1.ParametresPrevisionsIn, {"previsions_max_mois": 60, "fenetre_defaut_mois": 12}),
    (api_v1.ParametresRenouvellementsIn, {"echeance_max_mois": 60, "horizon_defaut_mois": 3, "horizon_max_mois": 24}),
])
def test_modeles_v1_valides(modele, kwargs):
    assert modele(**kwargs).model_dump() == kwargs


@pytest.mark.parametrize("modele, kwargs", [
    (api_v1.ParametresPrevisionsIn, {"previsions_max_mois": 11, "fenetre_defaut_mois": 12}),
    (api_v1.ParametresPrevisionsIn, {"previsions_max_mois": 121, "fenetre_defaut_mois": 12}),
    (api_v1.ParametresPrevisionsIn, {"previsions_max_mois": 60, "fenetre_defaut_mois": 0}),
    (api_v1.ParametresPrevisionsIn, {"previsions_max_mois": True, "fenetre_defaut_mois": 12}),
    (api_v1.ParametresPrevisionsIn, {"previsions_max_mois": "\u00b2", "fenetre_defaut_mois": 12}),
    (api_v1.ParametresPrevisionsIn, {"previsions_max_mois": 60, "fenetre_defaut_mois": ""}),
    (api_v1.ParametresPrevisionsIn, {"previsions_max_mois": 60}),
    (api_v1.ParametresPrevisionsIn, {"previsions_max_mois": 60, "fenetre_defaut_mois": 12, "x": 1}),
    (api_v1.ParametresRenouvellementsIn, {"echeance_max_mois": 11, "horizon_defaut_mois": 3, "horizon_max_mois": 24}),
    (api_v1.ParametresRenouvellementsIn, {"echeance_max_mois": 60, "horizon_defaut_mois": 0, "horizon_max_mois": 24}),
    (api_v1.ParametresRenouvellementsIn, {"echeance_max_mois": 60, "horizon_defaut_mois": 3, "horizon_max_mois": 61}),
    (api_v1.ParametresRenouvellementsIn, {"echeance_max_mois": "abc", "horizon_defaut_mois": 3,
                                          "horizon_max_mois": 24}),
])
def test_modeles_v1_refusent_hors_bornes_ou_types(modele, kwargs):
    with pytest.raises(ValidationError):
        modele(**kwargs)


def test_v1_lecture_droit_portee_et_bornes(session):
    auth = _auth({"parametrage_lecture"})
    p = api_v1.lire_parametres_previsions_v1(auth=auth, session=session)
    assert (p["previsions_max_mois"], p["fenetre_defaut_mois"]) == (60, 12)
    assert p["bornes"]["previsions_max_mois"] == {"min": 12, "max": 120, "defaut": 60}
    r = api_v1.lire_parametres_renouvellements_v1(auth=auth, session=session)
    assert (r["echeance_max_mois"], r["horizon_defaut_mois"], r["horizon_max_mois"]) == (60, 3, 24)
    assert r["bornes"]["horizon_max_mois"] == {"min": 12, "max": 60, "defaut": 24}
    for route in (api_v1.lire_parametres_previsions_v1, api_v1.lire_parametres_renouvellements_v1):
        with pytest.raises(HTTPException) as refus:
            route(auth=_auth(set()), session=session)
        assert refus.value.status_code == 403
        with pytest.raises(HTTPException) as refus:
            route(auth=_auth({"parametrage_lecture"}, global_=False), session=session)
        assert refus.value.status_code == 403


def test_v1_ecriture_valide_une_trace_et_relation(session, monkeypatch):
    monkeypatch.setattr(api_v1, "_profil", lambda *a, **k: "informatique")
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: "127.0.0.1")
    auth = _auth({"parametrage_ecriture"})
    rep = api_v1.modifier_parametres_previsions_v1(
        None, api_v1.ParametresPrevisionsIn(previsions_max_mois=120, fenetre_defaut_mois=24),
        auth=auth, session=session,
    )
    assert (rep["previsions_max_mois"], rep["fenetre_defaut_mois"]) == (120, 24)
    assert appsettings.get(session, durees_reglages.PREVISIONS_MAX_KEY) == "120"
    traces = session.exec(select(AuditLog).where(AuditLog.action == "api_parametres_previsions")).all()
    assert len(traces) == 1 and traces[0].target == "parametres/previsions"
    rep = api_v1.modifier_parametres_renouvellements_v1(
        None, api_v1.ParametresRenouvellementsIn(
            echeance_max_mois=90, horizon_defaut_mois=6, horizon_max_mois=60),
        auth=auth, session=session,
    )
    assert (rep["echeance_max_mois"], rep["horizon_defaut_mois"], rep["horizon_max_mois"]) == (90, 6, 60)
    traces = session.exec(select(AuditLog).where(AuditLog.action == "api_parametres_renouvellements")).all()
    assert len(traces) == 1 and traces[0].target == "parametres/renouvellements"
    with pytest.raises(HTTPException) as refus:
        api_v1.modifier_parametres_previsions_v1(
            None, api_v1.ParametresPrevisionsIn(previsions_max_mois=12, fenetre_defaut_mois=60),
            auth=auth, session=session,
        )
    assert refus.value.status_code == 422 and "maximum" in refus.value.detail


def test_v1_refus_sans_droit_portee_ou_simulation(session, monkeypatch):
    donnees = api_v1.ParametresPrevisionsIn(previsions_max_mois=90, fenetre_defaut_mois=12)
    monkeypatch.setattr(api_v1, "_profil", lambda *a, **k: "informatique")
    for auth in (_auth(set()), _auth({"parametrage_ecriture"}, global_=False),
                 _auth({"parametrage_ecriture"}, assistant=True)):
        with pytest.raises(HTTPException) as refus:
            api_v1.modifier_parametres_previsions_v1(None, donnees, auth=auth, session=session)
        assert refus.value.status_code == 403
        assert appsettings.get(session, durees_reglages.PREVISIONS_MAX_KEY) is None


def test_genres_confirmation_et_carte(session):
    for genre, action in (("parametres_previsions", "api_parametres_previsions"),
                          ("parametres_renouvellements", "api_parametres_renouvellements")):
        assert confirmation_regles.DROIT_ECRITURE[genre] == "parametrage_ecriture"
        assert confirmation_regles.action_clic(genre) == action
        assert confirmation_regles.cible_de(genre, {}) == f"parametres/{genre.split('_')[1]}"
    assert confirmation_regles.operation_de("parametres_previsions", "modifie") == "parametres_previsions.modifier"
    assert confirmation_regles.operation_de("parametres_renouvellements", "modifie") == "parametres_renouvellements.modifier"
    assert confirmation_regles.CONFIRMABLES[("PUT", "/v1/parametres/previsions")] == "parametres_previsions"
    assert confirmation_regles.CONFIRMABLES[("PUT", "/v1/parametres/renouvellements")] == "parametres_renouvellements"
    res = confirmations._ecrire_parametrage(
        session, "parametres_previsions",
        {"previsions_max_mois": 120, "fenetre_defaut_mois": 24}, Scope(GLOBAL), "informatique", "tech.test",
    )
    assert res["resultat"] == "modifie" and res["previsions_max_mois"] == 120
    assert appsettings.get(session, durees_reglages.PREVISIONS_MAX_KEY) == "120"
    conf = SimpleNamespace(resultat="modifie", operation="parametres_previsions.modifier", id="abcd1234",
                           empreinte="abcd1234ef567890", delegation_id="deleg")
    action, cible, detail = confirmations._audit_clic("parametres_previsions", conf, {}, res, "abcd1234")
    assert (action, cible) == ("api_parametres_previsions", "parametres/previsions")
    assert "previsions_max_mois=60->120" in detail
    assert parametrage_api.modifier_parametres_renouvellements(
        session, Scope(GLOBAL), {"echeance_max_mois": 90, "horizon_defaut_mois": 6, "horizon_max_mois": 36},
        profil="informatique",
    )["horizon_max_mois"] == 36


def test_v1_renouvellements_horizon_suit_reglage_et_garde_priorite(session):
    appsettings.put(session, durees_reglages.HORIZON_DEFAUT_KEY, "6")
    appsettings.put(session, durees_reglages.HORIZON_MAX_KEY, "60")
    session.flush()
    auth = _auth({"renouvellements_lecture"})
    assert api_v1.renouvellements_v1(horizon_mois=None, entite_id=None, auth=auth,
                                     session=session)["horizon_mois"] == 6
    assert api_v1.renouvellements_v1(horizon_mois=0, entite_id=None, auth=auth,
                                     session=session)["horizon_mois"] == 0
    assert api_v1.renouvellements_v1(horizon_mois=60, entite_id=None, auth=auth,
                                     session=session)["horizon_mois"] == 60
    with pytest.raises(HTTPException) as refus:
        api_v1.renouvellements_v1(horizon_mois=61, entite_id=None, auth=auth, session=session)
    assert refus.value.status_code == 422
