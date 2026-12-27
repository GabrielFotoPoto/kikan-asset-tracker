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

"""Lot 6 : reglages globaux des previsions, statistiques, renouvellements et echeances.

ASCII strict : les accents sont ecrits en echappements unicode.
"""
import os
import secrets
from datetime import date
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlmodel import Session, SQLModel, create_engine, select

from app import appsettings, durees_reglages, echeance_regles, parametrage_service
from app.arrivees import Refus
from app.audit import JournalOccupe
from app.models import AuditLog, Role, Setting
from app.routers import parametres_durees, previsions, renouvellements, stats
from app.scope import GLOBAL, Scope


@pytest.fixture
def engine():
    eng = create_engine("sqlite://")
    SQLModel.metadata.create_all(eng)
    yield eng
    eng.dispose()


def _compte(role=Role.informatique):
    return SimpleNamespace(username="tech.test", role=role)


def _ecrire_brut(engine, cle, valeur):
    with Session(engine) as s:
        appsettings.put(s, cle, valeur)
        s.commit()


def test_defauts_absents_inchanges(engine):
    with Session(engine) as s:
        assert durees_reglages.lire_previsions_max_mois(s) == 60
        assert durees_reglages.lire_fenetre_defaut_mois(s) == 12
        assert durees_reglages.lire_echeance_max_mois(s) == 60
        assert durees_reglages.lire_horizon_defaut_mois(s) == 3
        assert durees_reglages.lire_horizon_max_mois(s) == 24
        assert durees_reglages.lire_horizon_renouvellement(s) == (3, 24)
        assert durees_reglages.reglages_previsions(s)["previsions_max_mois"] == 60
        assert durees_reglages.reglages_previsions(s)["fenetre_defaut_mois"] == 12
        assert durees_reglages.reglages_renouvellements(s)["echeance_max_mois"] == 60
        assert durees_reglages.reglages_renouvellements(s)["horizon_defaut_mois"] == 3
        assert durees_reglages.reglages_renouvellements(s)["horizon_max_mois"] == 24


@pytest.mark.parametrize("brut", ["", "abc", "\u00b2", "9" * 40, "0", "-5", "999999"])
def test_valeur_illisible_en_base_repli_au_defaut(engine, brut):
    for cle, lecteur, defaut in (
        (durees_reglages.PREVISIONS_MAX_KEY, durees_reglages.lire_previsions_max_mois, 60),
        (durees_reglages.FENETRE_DEFAUT_KEY, durees_reglages.lire_fenetre_defaut_mois, 12),
        (durees_reglages.ECHEANCE_MAX_KEY, durees_reglages.lire_echeance_max_mois, 60),
        (durees_reglages.HORIZON_DEFAUT_KEY, durees_reglages.lire_horizon_defaut_mois, 3),
        (durees_reglages.HORIZON_MAX_KEY, durees_reglages.lire_horizon_max_mois, 24),
    ):
        _ecrire_brut(engine, cle, brut)
        with Session(engine) as s:
            assert lecteur(s) == defaut, (cle, brut)


@pytest.mark.parametrize("param, valeur", [
    ("previsions_max_mois", 11), ("previsions_max_mois", 121), ("previsions_max_mois", 0),
    ("fenetre_defaut_mois", 0), ("fenetre_defaut_mois", 61), ("fenetre_defaut_mois", "\u00b2"),
    ("previsions_max_mois", True), ("fenetre_defaut_mois", 9 * 10 ** 20),
])
def test_previsions_refuse_hors_bornes_sans_ecriture(engine, param, valeur):
    kwargs = {"previsions_max_mois": 60, "fenetre_defaut_mois": 12}
    kwargs[param] = valeur
    with Session(engine) as s:
        with pytest.raises(Refus) as refus:
            parametrage_service.enregistrer_durees_previsions(s, profil="informatique", **kwargs)
        assert refus.value.code == 422
        assert appsettings.get(s, durees_reglages.PREVISIONS_MAX_KEY) is None
        assert appsettings.get(s, durees_reglages.FENETRE_DEFAUT_KEY) is None


def test_previsions_defaut_plus_grand_que_maximum_422_clair(engine):
    with Session(engine) as s:
        with pytest.raises(Refus) as refus:
            parametrage_service.enregistrer_durees_previsions(
                s, previsions_max_mois=12, fenetre_defaut_mois=60, profil="informatique",
            )
        assert refus.value.code == 422
        assert "d\u00e9faut" in refus.value.message and "maximum" in refus.value.message
        assert appsettings.get(s, durees_reglages.PREVISIONS_MAX_KEY) is None
        assert appsettings.get(s, durees_reglages.FENETRE_DEFAUT_KEY) is None


def test_previsions_relation_porte_sur_les_valeurs_envoyees(engine):
    _ecrire_brut(engine, durees_reglages.PREVISIONS_MAX_KEY, "120")
    _ecrire_brut(engine, durees_reglages.FENETRE_DEFAUT_KEY, "60")
    with Session(engine) as s:
        with pytest.raises(Refus) as refus:
            parametrage_service.enregistrer_durees_previsions(
                s, previsions_max_mois=12, fenetre_defaut_mois=60, profil="informatique",
            )
        assert refus.value.code == 422
        assert "maximum" in refus.value.message
        assert appsettings.get(s, durees_reglages.PREVISIONS_MAX_KEY) == "120"
        assert appsettings.get(s, durees_reglages.FENETRE_DEFAUT_KEY) == "60"


def test_verrouiller_selectionne_les_cles_existantes(engine):
    _ecrire_brut(engine, durees_reglages.PREVISIONS_MAX_KEY, "80")
    _ecrire_brut(engine, durees_reglages.FENETRE_DEFAUT_KEY, "6")
    with Session(engine) as s:
        lignes = appsettings.verrouiller(
            s, [durees_reglages.PREVISIONS_MAX_KEY, durees_reglages.FENETRE_DEFAUT_KEY,
                durees_reglages.ECHEANCE_MAX_KEY],
        )
        assert [(ligne.key, ligne.value) for ligne in lignes] == [
            (durees_reglages.FENETRE_DEFAUT_KEY, "6"),
            (durees_reglages.PREVISIONS_MAX_KEY, "80"),
        ]


@pytest.mark.parametrize("champ, valeur", [
    ("echeance_max_mois", 11), ("echeance_max_mois", 121),
    ("horizon_defaut_mois", 0), ("horizon_defaut_mois", 13),
    ("horizon_max_mois", 11), ("horizon_max_mois", 61),
    ("echeance_max_mois", "abc"), ("horizon_max_mois", True), ("horizon_defaut_mois", 10 ** 30),
])
def test_renouvellements_refuse_hors_bornes_sans_ecriture(engine, champ, valeur):
    kwargs = {"echeance_max_mois": 60, "horizon_defaut_mois": 3, "horizon_max_mois": 24}
    kwargs[champ] = valeur
    with Session(engine) as s:
        with pytest.raises(Refus) as refus:
            parametrage_service.enregistrer_durees_renouvellements(s, profil="informatique", **kwargs)
        assert refus.value.code == 422
        assert appsettings.get(s, durees_reglages.ECHEANCE_MAX_KEY) is None
        assert appsettings.get(s, durees_reglages.HORIZON_DEFAUT_KEY) is None
        assert appsettings.get(s, durees_reglages.HORIZON_MAX_KEY) is None


def test_profil_sans_role_informatique_refuse_sans_ecriture(engine):
    with Session(engine) as s:
        for profil in ("rh", "lecture", "outil", None):
            with pytest.raises(Refus) as refus:
                parametrage_service.enregistrer_durees_previsions(
                    s, previsions_max_mois=90, fenetre_defaut_mois=12, profil=profil,
                )
            assert refus.value.code == 403
            with pytest.raises(Refus) as refus:
                parametrage_service.enregistrer_durees_renouvellements(
                    s, echeance_max_mois=90, horizon_defaut_mois=3, horizon_max_mois=24, profil=profil,
                )
            assert refus.value.code == 403
        assert appsettings.get(s, durees_reglages.PREVISIONS_MAX_KEY) is None
        assert appsettings.get(s, durees_reglages.ECHEANCE_MAX_KEY) is None


def test_ecriture_valide_tracee_dans_la_transaction(engine):
    with Session(engine) as s:
        r = parametres_durees.enregistrer_parametres_previsions(
            parametres_durees.PrevisionsParametresIn(previsions_max_mois=120, fenetre_defaut_mois=24),
            session=s, account=_compte(),
        )
        assert r["previsions_max_mois"] == 120 and r["fenetre_defaut_mois"] == 24
    with Session(engine) as s:
        assert appsettings.get(s, durees_reglages.PREVISIONS_MAX_KEY) == "120"
        assert appsettings.get(s, durees_reglages.FENETRE_DEFAUT_KEY) == "24"
        traces = s.exec(select(AuditLog).where(AuditLog.action == "previsions_parametres_maj")).all()
        assert len(traces) == 1 and traces[0].target == "parametres/previsions"
    with Session(engine) as s:
        r = parametres_durees.enregistrer_parametres_renouvellements(
            parametres_durees.RenouvellementsParametresIn(
                echeance_max_mois=120, horizon_defaut_mois=6, horizon_max_mois=60,
            ), session=s, account=_compte(),
        )
        assert r["echeance_max_mois"] == 120 and r["horizon_defaut_mois"] == 6 and r["horizon_max_mois"] == 60
    with Session(engine) as s:
        assert appsettings.get(s, durees_reglages.ECHEANCE_MAX_KEY) == "120"
        assert appsettings.get(s, durees_reglages.HORIZON_DEFAUT_KEY) == "6"
        assert appsettings.get(s, durees_reglages.HORIZON_MAX_KEY) == "60"
        traces = s.exec(select(AuditLog).where(AuditLog.action == "renouvellements_parametres_maj")).all()
        assert len(traces) == 1 and traces[0].target == "parametres/renouvellements"


def test_routes_refusent_profil_non_informatique_et_relation_claire(engine):
    with Session(engine) as s:
        for route, data in (
            (parametres_durees.enregistrer_parametres_previsions,
             parametres_durees.PrevisionsParametresIn(previsions_max_mois=90, fenetre_defaut_mois=12)),
            (parametres_durees.enregistrer_parametres_renouvellements,
             parametres_durees.RenouvellementsParametresIn(echeance_max_mois=90, horizon_defaut_mois=3,
                                                           horizon_max_mois=24)),
        ):
            with pytest.raises(HTTPException) as refus:
                route(data, session=s, account=_compte(Role.rh))
            assert refus.value.status_code == 403
        with pytest.raises(HTTPException) as refus:
            parametres_durees.enregistrer_parametres_previsions(
                parametres_durees.PrevisionsParametresIn(previsions_max_mois=12, fenetre_defaut_mois=60),
                session=s, account=_compte(),
            )
        assert refus.value.status_code == 422
        assert "maximum" in refus.value.detail
        assert appsettings.get(s, durees_reglages.PREVISIONS_MAX_KEY) is None
        for valeur in (True, "\u00b2", "", None):
            with pytest.raises(ValidationError):
                parametres_durees.PrevisionsParametresIn(previsions_max_mois=valeur, fenetre_defaut_mois=12)


def test_journal_bloque_503_et_rien_ecrit(engine, monkeypatch):
    def bloque(*args, **kwargs):
        raise JournalOccupe()
    monkeypatch.setattr(parametres_durees, "audit_scelle", bloque)
    with Session(engine) as s:
        with pytest.raises(JournalOccupe) as exc:
            parametres_durees.enregistrer_parametres_previsions(
                parametres_durees.PrevisionsParametresIn(previsions_max_mois=90, fenetre_defaut_mois=12),
                session=s, account=_compte(),
            )
        assert exc.value.status_code == 503
    with Session(engine) as s:
        assert appsettings.get(s, durees_reglages.PREVISIONS_MAX_KEY) is None
        assert s.exec(select(AuditLog).where(AuditLog.action == "previsions_parametres_maj")).all() == []


def test_previsions_page_suit_reglage_et_garde_max_absolu(engine, monkeypatch):
    _ecrire_brut(engine, durees_reglages.PREVISIONS_MAX_KEY, "120")
    _ecrire_brut(engine, durees_reglages.FENETRE_DEFAUT_KEY, "6")
    monkeypatch.setattr(previsions, "jour_local", lambda: date(2026, 2, 15))
    with Session(engine) as s:
        assert previsions._periode(None, None, s) == (date(2026, 2, 1), date(2026, 7, 31))
        assert previsions._periode(date(2026, 1, 1), date(2027, 1, 1), s) == (date(2026, 1, 1), date(2027, 1, 1))
        with pytest.raises(HTTPException) as refus:
            previsions._periode(date(2026, 1, 1), date(2036, 2, 1), s)
        assert refus.value.status_code == 422 and "120 mois" in refus.value.detail
    assert previsions._periode(None, None) == (date(2026, 2, 1), date(2027, 1, 31))


def test_previsions_max_brut_99999_garde_la_periode_bornee(engine, monkeypatch):
    _ecrire_brut(engine, durees_reglages.PREVISIONS_MAX_KEY, "99999")
    monkeypatch.setattr(previsions, "jour_local", lambda: date(2026, 2, 15))
    with Session(engine) as s:
        assert durees_reglages.lire_previsions_max_mois(s) == durees_reglages.PREVISIONS_MAX_DEFAUT
        with pytest.raises(HTTPException) as refus:
            previsions._periode(date(2026, 1, 1), date(2036, 2, 1), s)
        assert refus.value.status_code == 422 and "60 mois" in refus.value.detail


def test_periode_borne_la_fenetre_defaut_au_maximum(engine, monkeypatch):
    _ecrire_brut(engine, durees_reglages.PREVISIONS_MAX_KEY, "12")
    _ecrire_brut(engine, durees_reglages.FENETRE_DEFAUT_KEY, "24")
    monkeypatch.setattr(previsions, "jour_local", lambda: date(2026, 2, 15))
    with Session(engine) as s:
        assert previsions._periode(None, None, s) == (date(2026, 2, 1), date(2027, 1, 31))
        with pytest.raises(HTTPException) as refus:
            previsions._periode(date(2026, 1, 1), date(2027, 2, 1), s)
        assert refus.value.status_code == 422 and "12 mois" in refus.value.detail


def test_stats_page_suit_reglage_sans_dates(engine, monkeypatch):
    _ecrire_brut(engine, durees_reglages.FENETRE_DEFAUT_KEY, "6")
    monkeypatch.setattr(stats, "jour_local", lambda: date(2026, 2, 15))
    with Session(engine) as s:
        res = stats.calculer(s, Scope(GLOBAL))
        assert res["renouvellements"]["du"] == "2026-02-15"
        assert res["renouvellements"]["au"] == echeance_regles.ajouter_mois(date(2026, 2, 15), 6).isoformat()
        assert stats.calculer(s, Scope(GLOBAL), du=date(2026, 2, 1), au=date(2026, 2, 28))["renouvellements"]["au"] == "2026-02-28"


def test_renouvellements_horizon_defaut_priorite_et_bornes(engine):
    _ecrire_brut(engine, durees_reglages.HORIZON_DEFAUT_KEY, "6")
    _ecrire_brut(engine, durees_reglages.HORIZON_MAX_KEY, "60")
    with Session(engine) as s:
        assert renouvellements.resoudre_horizon(s, None) == 6
        assert renouvellements.resoudre_horizon(s, 0) == 0
        assert renouvellements.resoudre_horizon(s, 60) == 60
        for invalide in (-1, 61):
            with pytest.raises(HTTPException) as refus:
                renouvellements.resoudre_horizon(s, invalide)
            assert refus.value.status_code == 422
    _ecrire_brut(engine, durees_reglages.HORIZON_DEFAUT_KEY, "3")
    _ecrire_brut(engine, durees_reglages.HORIZON_MAX_KEY, "24")
    with Session(engine) as s:
        with pytest.raises(HTTPException) as refus:
            renouvellements.resoudre_horizon(s, 25)
        assert refus.value.status_code == 422


def test_echeance_limite_suit_reglage(engine):
    jour = date(2026, 11, 30)
    assert echeance_regles.echeance_max(jour) == date(2031, 11, 30)
    assert echeance_regles.refus_saisie(date(2031, 12, 1), jour) == (400, echeance_regles.TROP_LOIN)
    assert echeance_regles.refus_saisie(date(2036, 11, 30), jour, max_mois=120) is None
    assert echeance_regles.refus_saisie(date(2036, 12, 1), jour, max_mois=120) == (
        400, "La nouvelle \u00e9ch\u00e9ance ne peut pas d\u00e9passer 120 mois",
    )
    _ecrire_brut(engine, durees_reglages.ECHEANCE_MAX_KEY, "18")
    with Session(engine) as s:
        assert durees_reglages.lire_echeance_max_mois(s) == 18
