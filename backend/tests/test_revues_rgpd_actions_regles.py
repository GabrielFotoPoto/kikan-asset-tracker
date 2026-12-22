# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (ChatGPT, OpenAI).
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

"""Ecritures /v1 des revues et du RGPD (lot 1f, partie 3) : droits, confirmation prouvee, routes exclues, allongement."""
from datetime import date

import pytest

from app import confirmation_regles as conf
from app import revues_rgpd_actions_regles as regles
from app.apitoken import DROITS

ACTUELLES = {"mois": 60, "delai_grace_jours": 30, "retention_tickets_clos_mois": 24, "retention_violations_mois": 60,
             "retention_stats_tickets_mois": 36, "retention_audit_mois": 12, "retention_reprise_audit_mois": 60,
             "retention_vm_disparues_mois": 12}


@pytest.mark.parametrize("role", ["rh", "lecture", "demandeur"])
def test_ecritures_jamais_hors_informatique(role):
    assert conf.droits_effectifs(regles.DROITS, role, role) == frozenset()


def test_ecritures_pour_informatique_et_declarees_cote_jeton():
    assert conf.droits_effectifs(regles.DROITS, "informatique", "informatique") == regles.DROITS
    assert regles.DROITS <= set(DROITS)


def test_chaque_ecriture_est_confirmable_avec_son_droit():
    routes = {genre for genre in conf.CONFIRMABLES.values() if genre in regles.GENRES}
    assert routes == set(regles.GENRES)
    for genre in regles.GENRES:
        operation = regles.OPERATION_DU_GENRE[genre]
        assert operation in conf.OPERATIONS and conf.genre_de(operation) == genre
        assert conf.DROIT_ECRITURE[genre] == regles.DROIT_DU_GENRE[genre] and genre in conf.GENRES_CONTEXTE


@pytest.mark.parametrize("chemin", ["/v1/rgpd/purge", "/v1/rgpd/purge-audit", "/v1/rgpd/purge-tickets",
                                    "/v1/rgpd/purge-stats-tickets", "/v1/rgpd/quarantaine/supprimer",
                                    "/v1/rgpd/quarantaine/restaurer", "/v1/rgpd/ged/confirmer",
                                    "/v1/revues/{revue_id}/cloturer", "/v1/revues/{revue_id}/decisions",
                                    "/v1/revues/retraits/confirmer"])
def test_routes_exclues_jamais_confirmables(chemin):
    assert all(c != chemin for _, c in conf.CONFIRMABLES)


def test_titre_de_revue_fixe():
    assert regles.titre_revue(date(2026, 12, 1)) == "Revue des acc\u00e8s du 01/12/2026"


def test_allongement_accepte_et_champs_modifies():
    nouvelles, champs = regles.conservation_demandee(ACTUELLES, {"mois": 72, "retention_audit_mois": 24})
    assert champs == ["mois", "retention_audit_mois"] and nouvelles["delai_grace_jours"] == 30
    assert regles.conservation_demandee(ACTUELLES, {"mois": 60})[1] == []


@pytest.mark.parametrize("actuel", [12, 0])
def test_journal_audit_illimite_refuse_par_api(actuel):
    etat = {**ACTUELLES, "retention_audit_mois": actuel}
    with pytest.raises(ValueError, match="illimit"):
        regles.conservation_demandee(etat, {"retention_audit_mois": 0})
    with pytest.raises(ValueError, match="illimit"):
        regles.conservation_demandee(etat, {"mois": 72, "retention_audit_mois": 0})


def test_autre_duree_allongee_sans_toucher_audit_illimite():
    etat = {**ACTUELLES, "retention_audit_mois": 0}
    nouvelles, champs = regles.conservation_demandee(etat, {"mois": 72})
    assert champs == ["mois"] and nouvelles["mois"] == 72 and nouvelles["retention_audit_mois"] == 0


@pytest.mark.parametrize("valeur", [-1, 1, 5, 121])
def test_journal_audit_hors_bornes_refuse_par_api(valeur):
    with pytest.raises(ValueError):
        regles.conservation_demandee(ACTUELLES, {"retention_audit_mois": valeur})


def test_ecran_rgpd_conserve_retention_audit_illimitee():
    from app.routers import rgpd as rgpd_ui
    reglage = rgpd_ui.RetentionSetting(mois=36, retention_audit_mois=0)
    assert reglage.retention_audit_mois == 0


@pytest.mark.parametrize("demande", [{"mois": 59}, {"delai_grace_jours": 1}, {"retention_audit_mois": 6},
                                     {"retention_stats_tickets_mois": 30}, {"retention_reprise_audit_mois": 24}])
def test_toute_baisse_refusee(demande):
    with pytest.raises(ValueError):
        regles.conservation_demandee(ACTUELLES, demande)


def test_journal_illimite_ne_redescend_pas():
    with pytest.raises(ValueError):
        regles.conservation_demandee({**ACTUELLES, "retention_audit_mois": 0}, {"retention_audit_mois": 120})


def test_champ_inconnu_refuse():
    with pytest.raises(ValueError):
        regles.conservation_demandee(ACTUELLES, {"purge": True})


def test_allongement_de_periode():
    assert regles.allongement(3, 6, 12) and not regles.allongement(6, 3, 12)
    assert regles.allongement(None, None, 12) is False and regles.allongement(6, None, 12)


@pytest.mark.parametrize(("message", "attendu"), [
    (regles.AUDIT_ILLIMITE_A_L_ECRAN, "audit_illimite"),
    (regles.AUDIT_BORNES_API, "audit_hors_bornes"),
    (regles.BAISSE_A_L_ECRAN, "baisse_interdite"),
    ("Champ inconnu : test@exemple.test", "duree_invalide"),
])
def test_motif_refus_conservation_sans_donnee_personnelle(message, attendu):
    motif = regles.motif_refus_conservation(message)
    assert motif == attendu and "@" not in motif


def test_libelle_nb_refuses_ne_pretend_pas_que_tout_etait_deja_retire():
    """Revue PR #571 : un acces actif sans anomalie (jamais retire) n'est pas "deja retire" ; le libelle de la carte ne
    doit pas affirmer un motif qui n'est pas toujours le bon."""
    libelles = dict(regles.CHAMPS[regles.RETRAIT_ANOMALIES])
    deja_retire = "d" + chr(0xe9) + "j" + chr(0xe0) + " retir" + chr(0xe9)
    assert "sans anomalie" in libelles["nb_refuses"] and deja_retire in libelles["nb_refuses"]

