# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Tests unitaires TDD du lot 3 des durees (revues d'acces et rappels, A13-A20) :
bornes, repli sur valeur illisible, plafond preavis, coherence et validation stricte des entiers.
"""
from datetime import date, datetime, timedelta

import pytest
from pydantic import ValidationError

from app import rapport_alerte, revue_periode as rp
from app.routers import mail_admin, revue_periode as revue_periode_router

AUJOURDHUI = date(2026, 11, 29)


def test_repli_delais_revue_defauts_et_illisibles():
    assert rp.lire_preavis_jours(None) == 7
    assert rp.lire_preavis_jours("1") == 1
    assert rp.lire_preavis_jours("90") == 90
    for bad in ("0", "91", "-1", "", "abc", "7.5", "1000000000000", "\u00b2"):
        assert rp.lire_preavis_jours(bad) == 7

    assert rp.lire_retrait_delai_jours(None) == 7
    assert rp.lire_retrait_delai_jours("1") == 1
    assert rp.lire_retrait_delai_jours("30") == 30
    for bad in ("0", "31", "-3", "", "abc", "\u00b2"):
        assert rp.lire_retrait_delai_jours(bad) == 7

    assert rp.lire_delai_date_limite_jours(None) == 30
    assert rp.lire_delai_date_limite_jours("7") == 7
    assert rp.lire_delai_date_limite_jours("90") == 90
    for bad in ("6", "91", "0", "", "abc", "\u00b2"):
        assert rp.lire_delai_date_limite_jours(bad) == 30

    assert rp.lire_allongement_signale_jours(None) == 30
    assert rp.lire_allongement_signale_jours("30") == 30
    assert rp.lire_allongement_signale_jours("180") == 180
    for bad in ("7", "29", "181", "0", "", "abc", "\u00b2"):
        assert rp.lire_allongement_signale_jours(bad) == 30

    assert rp.lire_rapport_alerte_heures(None) == 24
    assert rp.lire_rapport_alerte_heures("1") == 1
    assert rp.lire_rapport_alerte_heures("24") == 24
    for bad in ("0", "25", "-1", "", "abc", "\u00b2"):
        assert rp.lire_rapport_alerte_heures(bad) == 24


def test_etat_rappel_date_limite_plafond_et_rapport_alerte():
    assert rp.preavis_applique(90, 1) == 14
    assert rp.preavis_applique(90, 3) == 42
    assert rp.preavis_applique(7, 1) == 7
    assert rp.etat(date(2026, 12, 13), AUJOURDHUI, False, preavis_jours=14)["etat"] == "bientot_due"
    assert rp.etat(date(2026, 12, 14), AUJOURDHUI, False, preavis_jours=14)["etat"] == "a_jour"
    assert rp.rappel_du(date(2026, 12, 13), AUJOURDHUI, preavis_jours=14)
    assert not rp.rappel_du(date(2026, 12, 14), AUJOURDHUI, preavis_jours=14)
    assert rp.date_limite_proposee(None, AUJOURDHUI, delai_jours=45) == date(2027, 1, 13)
    assert rp.date_limite_proposee(date(2026, 10, 1), AUJOURDHUI, delai_jours=45) == date(2027, 1, 13)

    now = datetime(2026, 11, 29, 12, 0, 0)
    assert rapport_alerte.alerte_due(now - timedelta(hours=3), now, delai=timedelta(hours=2))
    assert not rapport_alerte.alerte_due(now - timedelta(hours=1), now, delai=timedelta(hours=2))
    _, corps = rapport_alerte.message(42, now, "https://kikan.exemple.test", heures=4)
    assert "4" in corps


def test_incompatibilite_preavis_date_limite_uniquement():
    rp.valider_coherence_delais(preavis_jours=29, delai_date_limite_jours=30)
    rp.valider_coherence_delais(preavis_jours=89, delai_date_limite_jours=90)
    with pytest.raises(ValueError):
        rp.valider_coherence_delais(preavis_jours=30, delai_date_limite_jours=30)
    with pytest.raises(ValueError):
        rp.valider_coherence_delais(preavis_jours=35, delai_date_limite_jours=30)


def test_coherence_delais_base_deja_incoherente():
    # Base deja incoherente (35 >= 30) : inchanges -> autorise (permet de changer periode ou autre delai).
    rp.valider_coherence_delais(
        preavis_jours=35, delai_date_limite_jours=30,
        preavis_actuel=35, delai_date_limite_actuel=30,
    )
    # Changer le preavis en restant incoherent -> refuse.
    with pytest.raises(ValueError):
        rp.valider_coherence_delais(
            preavis_jours=40, delai_date_limite_jours=30,
            preavis_actuel=35, delai_date_limite_actuel=30,
        )
    # Corriger le preavis (< 30) -> accepte.
    rp.valider_coherence_delais(
        preavis_jours=20, delai_date_limite_jours=30,
        preavis_actuel=35, delai_date_limite_actuel=30,
    )
    # Changer le delai de date limite en restant incoherent -> refuse ; en corrigeant -> accepte.
    with pytest.raises(ValueError):
        rp.valider_coherence_delais(
            preavis_jours=35, delai_date_limite_jours=35,
            preavis_actuel=35, delai_date_limite_actuel=30,
        )
    rp.valider_coherence_delais(
        preavis_jours=35, delai_date_limite_jours=40,
        preavis_actuel=35, delai_date_limite_actuel=30,
    )


def test_executer_periode_concurrence_entre_comparaison_et_verrou(monkeypatch):
    from types import SimpleNamespace
    from app import arrivees, revues_rgpd_actions, revues_rgpd_actions_regles as rev_regles
    from app.confirmation_regles import empreinte_etat

    etat_db = {
        "preavis_jours": 7,
        "retrait_delai_jours": 7,
        "delai_date_limite_jours": 30,
        "allongement_signale_jours": 30,
        "rapport_alerte_heures": 24,
    }
    ecritures = []

    monkeypatch.setattr(revues_rgpd_actions.revue_acces, "periode_mois", lambda _s: 12)
    monkeypatch.setattr(revues_rgpd_actions.revue_acces, "delais_regles", lambda _s: dict(etat_db))
    monkeypatch.setattr(revue_periode_router.revue_acces, "delais_regles", lambda _s: dict(etat_db))
    monkeypatch.setattr(revue_periode_router.appsettings, "put", lambda _s, k, v: ecritures.append((k, v)))

    # Simulation initiale : demande de passer rapport_alerte_heures a 8.
    situation, contenu = revues_rgpd_actions._situation_periode(
        None, rev_regles.REVUE_PERIODE, {"rapport_alerte_heures": 8}
    )
    etat_attendu = empreinte_etat(situation)

    # Un autre compte modifie le meme delai (24 -> 12) entre la comparaison et le verrou.
    def verrouiller_avec_concurrence(_s, _cles):
        etat_db["rapport_alerte_heures"] = 12
        return []

    monkeypatch.setattr(revue_periode_router.appsettings, "verrouiller", verrouiller_avec_concurrence)

    with pytest.raises(arrivees.Refus) as exc_info:
        revues_rgpd_actions._executer_periode(
            None, rev_regles.REVUE_PERIODE, contenu, SimpleNamespace(username="admin"), "api:1", etat_attendu
        )
    assert exc_info.value.code == 409
    assert ecritures == []


@pytest.mark.parametrize("champ, mauvais", [
    ("preavis_jours", True),
    ("preavis_jours", False),
    ("preavis_jours", 7.0),
    ("preavis_jours", "7"),
    ("preavis_jours", ""),
    ("preavis_jours", "\u00b2"),
    ("preavis_jours", 0),
    ("preavis_jours", 91),
    ("preavis_jours", 10**30),
    ("preavis_jours", None),
    ("retrait_delai_jours", True),
    ("retrait_delai_jours", 0),
    ("retrait_delai_jours", 31),
    ("retrait_delai_jours", None),
    ("delai_date_limite_jours", 6),
    ("delai_date_limite_jours", 91),
    ("delai_date_limite_jours", None),
    ("allongement_signale_jours", 29),
    ("allongement_signale_jours", 181),
    ("allongement_signale_jours", None),
    ("rapport_alerte_heures", True),
    ("rapport_alerte_heures", 0),
    ("rapport_alerte_heures", 25),
    ("rapport_alerte_heures", None),
])
def test_validation_stricte_periode_in(champ, mauvais):
    with pytest.raises(ValidationError):
        revue_periode_router.PeriodeIn(**{champ: mauvais})


@pytest.mark.parametrize("champ, mauvais", [
    ("relance_renouv_jours", True),
    ("relance_renouv_jours", False),
    ("relance_renouv_jours", 30.0),
    ("relance_renouv_jours", "30"),
    ("relance_renouv_jours", ""),
    ("relance_renouv_jours", "\u00b2"),
    ("relance_renouv_jours", 0),
    ("relance_renouv_jours", 181),
    ("relance_renouv_jours", 10**30),
    ("relance_renouv_jours", None),
    ("relance_jours", True),
    ("relance_jours", False),
    ("relance_jours", 7.5),
    ("relance_jours", "7"),
    ("relance_jours", ""),
    ("relance_jours", "\u00b2"),
    ("relance_jours", 0),
    ("relance_jours", 31),
    ("relance_jours", 10**30),
    ("relance_jours", None),
    ("securite_dpo_heures", True),
    ("securite_dpo_heures", 0),
    ("securite_dpo_heures", 13),
    ("securite_dpo_heures", None),
])
def test_validation_stricte_mail_config_in(champ, mauvais):
    with pytest.raises(ValidationError):
        mail_admin.MailConfigIn(**{champ: mauvais})


def test_v1_contrat_et_schemas_durees():
    from app import exploitation_actions_regles as exp_regles, revues_rgpd_actions_regles as rev_regles
    from app.routers import api_v1

    assert tuple(int(p) for p in api_v1.API_V1_VERSION.split(".")) >= (1, 87, 0)
    assert {"relance_renouv_jours", "relance_jours", "securite_dpo_heures"} <= set(exp_regles.REGLAGES_EMAILS)
    champs_revue = {c for c, _ in rev_regles.CHAMPS[rev_regles.REVUE_PERIODE]}
    assert {
        "preavis_jours", "retrait_delai_jours", "delai_date_limite_jours",
        "allongement_signale_jours", "rapport_alerte_heures",
    } <= champs_revue

    ok_p = api_v1.PeriodeRevueIn(preavis_jours=14, rapport_alerte_heures=6)
    assert ok_p.periode_mois is None and ok_p.preavis_jours == 14 and ok_p.rapport_alerte_heures == 6
    for bad in ({}, {"preavis_jours": True}, {"preavis_jours": None}, {"allongement_signale_jours": 29},
                {"rapport_alerte_heures": 25}):
        with pytest.raises(ValidationError):
            api_v1.PeriodeRevueIn(**bad)

    ok_m = api_v1.ReglagesRappelsIn(relance_renouv_jours=15, relance_jours=5, securite_dpo_heures=6)
    assert ok_m.securite_dpo_heures == 6
    for bad in ({"relance_renouv_jours": True}, {"securite_dpo_heures": 0}, {"securite_dpo_heures": 13},
                {"securite_dpo_heures": None}):
        with pytest.raises(ValidationError):
            api_v1.ReglagesRappelsIn(**bad)
