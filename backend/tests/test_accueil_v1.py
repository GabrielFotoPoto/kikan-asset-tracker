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

"""Lot 7 : equivalents /v1 du reglage des sortis recents (droits, portee, bornes, confirmation, trace)."""
import os
import secrets
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlmodel import Session, SQLModel, create_engine, select

from app import appsettings, confirmation_regles, confirmations, parametrage_api
from app.accueil_service import JOURS_SORTIS_RECENTS_KEY
from app.models import AuditLog, Setting
from app.routers import api_v1
from app.scope import GLOBAL, Scope
from app.codes_erreurs import code_pour_message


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

    return SimpleNamespace(
        need=need, has=lambda d: d in droits,
        scope=Scope(GLOBAL) if global_ else Scope(globale=False, ids=frozenset({1}), ancestors=frozenset()),
        assistant=assistant, actor=actor, account=None, delegation=None, token=None,
    )


@pytest.mark.parametrize("valeur", [6, 366, "\u00b2", "", None, True, 90.5])
def test_modele_v1_refuse_valeur_hors_bornes_ou_invalide(valeur):
    with pytest.raises(ValidationError):
        api_v1.ParametresAccueilIn(jours_sortis_recents=valeur)


@pytest.mark.parametrize("valeur", [7, 45, 365])
def test_modele_v1_accepte_entier_dans_les_bornes(valeur):
    assert api_v1.ParametresAccueilIn(jours_sortis_recents=valeur).jours_sortis_recents == valeur


def test_v1_lecture_droit_et_portee(session):
    auth = _auth({"parametrage_lecture"})
    assert api_v1.lire_parametres_accueil_v1(auth=auth, session=session) == {
        "jours_sortis_recents": 90, "min": 7, "max": 365, "defaut": 90,
    }
    with pytest.raises(HTTPException) as refus:
        api_v1.lire_parametres_accueil_v1(auth=_auth(set()), session=session)
    assert refus.value.status_code == 403
    with pytest.raises(HTTPException) as refus:
        api_v1.lire_parametres_accueil_v1(auth=_auth({"parametrage_lecture"}, global_=False), session=session)
    assert refus.value.status_code == 403


def test_v1_ecriture_sans_droit_ou_portee_ou_confirmation_refusee_sans_ecriture(session, monkeypatch):
    donnees = api_v1.ParametresAccueilIn(jours_sortis_recents=45)
    cas = [
        (_auth(set()), False),
        (_auth({"parametrage_ecriture"}), True),
        (_auth({"parametrage_ecriture"}, assistant=True), False),
    ]
    for auth, porte_limitee in cas:
        if porte_limitee is True:
            auth = _auth({"parametrage_ecriture"}, global_=False)
        monkeypatch.setattr(api_v1, "_profil", lambda *a, **k: "informatique")
        with pytest.raises(HTTPException) as refus:
            api_v1.modifier_parametres_accueil_v1(None, donnees, auth=auth, session=session)
        assert refus.value.status_code == 403, auth
        assert session.get(Setting, JOURS_SORTIS_RECENTS_KEY) is None


def test_v1_ecriture_valide_une_trace_dans_la_transaction(session, monkeypatch):
    auth = _auth({"parametrage_ecriture"})
    monkeypatch.setattr(api_v1, "_profil", lambda *a, **k: "informatique")
    monkeypatch.setattr(api_v1, "client_ip", lambda _request: "127.0.0.1")
    reponse = api_v1.modifier_parametres_accueil_v1(
        None, api_v1.ParametresAccueilIn(jours_sortis_recents=45), auth=auth, session=session,
    )
    assert reponse["jours_sortis_recents"] == 45
    assert appsettings.get(session, JOURS_SORTIS_RECENTS_KEY) == "45"
    traces = session.exec(select(AuditLog).where(AuditLog.action == "api_parametres_accueil")).all()
    assert len(traces) == 1
    assert traces[0].target == "parametres/accueil"
    assert "jours_sortis_recents : 90 -> 45" in traces[0].detail
    assert code_pour_message("Nombre de jours pour les sortis r\u00e9cents hors bornes (7 \u00e0 365 jours)") == \
        "accueil_jours_sortis_hors_bornes"


def test_parametrage_api_wrapper_retourne_etat_et_diff(session):
    resultat = parametrage_api.modifier_parametres_accueil(
        session, Scope(GLOBAL), {"jours_sortis_recents": 30}, profil="informatique",
    )
    assert resultat["resultat"] == "modifie" and resultat["id"] == 0
    assert resultat["jours_sortis_recents"] == 30
    assert resultat["diffs"] == "jours_sortis_recents : 90 -> 30"
    assert appsettings.get(session, JOURS_SORTIS_RECENTS_KEY) == "30"


def test_genre_confirmation_et_carte(session):
    assert confirmation_regles.CONFIRMABLES[("PUT", "/v1/parametres/accueil")] == "parametres_accueil"
    assert confirmation_regles.operation_de("parametres_accueil", "modifie") == "parametres_accueil.modifier"
    assert confirmation_regles.cible_de("parametres_accueil", {"jours_sortis_recents": 45}) == "parametres/accueil"
    assert confirmation_regles.action_clic("parametres_accueil") == "api_parametres_accueil"
    lignes = confirmation_regles.recapitulatif("parametres_accueil.modifier", {"jours_sortis_recents": 45})
    assert [(l["champ"], l["valeur"]) for l in lignes] == [("jours_sortis_recents", "45")]
    resultat = confirmations._ecrire_parametrage(
        session, "parametres_accueil", {"jours_sortis_recents": 45}, Scope(GLOBAL), "informatique", "tech.test",
    )
    assert resultat["resultat"] == "modifie" and resultat["jours_sortis_recents"] == 45
    assert appsettings.get(session, JOURS_SORTIS_RECENTS_KEY) == "45"
    conf = SimpleNamespace(resultat="modifie", operation="parametres_accueil.modifier", id="abcd1234",
                           empreinte="abcd1234ef567890", delegation_id="deleg")
    action, cible, detail = confirmations._audit_clic("parametres_accueil", conf, {}, resultat, "abcd1234")
    assert (action, cible) == ("api_parametres_accueil", "parametres/accueil")
    assert "jours_sortis_recents : 90 -> 45" in detail
