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

"""Regles de la remise (hors signature) et du constat de non-restitution (lot 0d-4), communes a l'interface et a l'API /v1.
Fichier ASCII."""
import pytest

from app.remise_regles import (NON_RESTITUTION_HUMAINE, PAS_EN_DEPART, PROFIL_OUTIL, REMISE_HUMAINE, SALARIE_SORTI,
                               etat_ligne, refus_non_restitution, refus_remise, type_document)


# --- Creation d'une remise ---

@pytest.mark.parametrize("statut", [None, "prevu", "actif", "en_depart"])
def test_l_informatique_remet_du_materiel_tant_que_le_salarie_n_est_pas_sorti(statut):
    assert refus_remise(statut, "informatique") is None


def test_un_salarie_sorti_ne_recoit_plus_rien():
    assert refus_remise("sorti", "informatique") == (409, SALARIE_SORTI)


@pytest.mark.parametrize("profil", [PROFIL_OUTIL, "rh", "lecture", "demandeur", "", None])
def test_remise_refusee_par_defaut_aux_autres_profils_jeton_outil_compris(profil):
    assert refus_remise("actif", profil) == (403, REMISE_HUMAINE)
    assert refus_remise("sorti", profil) == (403, REMISE_HUMAINE)   # le role d'abord : rien sur l'etat
    assert refus_remise(None, profil) == (403, REMISE_HUMAINE)


# --- Constat de non-restitution ---

def test_constat_par_l_informatique_d_un_salarie_en_depart():
    assert refus_non_restitution("en_depart", "informatique") is None
    assert refus_non_restitution(None, "informatique") is None   # profil seul, salarie pas encore lu


@pytest.mark.parametrize("statut", ["prevu", "actif", "sorti"])
def test_constat_seulement_pour_un_salarie_en_depart(statut):
    assert refus_non_restitution(statut, "informatique") == (409, PAS_EN_DEPART)


@pytest.mark.parametrize("profil", [PROFIL_OUTIL, "rh", "lecture", "", None])
def test_constat_refuse_aux_autres_profils_jeton_outil_compris(profil):
    assert refus_non_restitution("en_depart", profil) == (403, NON_RESTITUTION_HUMAINE)
    assert refus_non_restitution("actif", profil) == (403, NON_RESTITUTION_HUMAINE)


# --- Etat d'un materiel au titre d'une remise ---

def test_materiel_encore_affecte_par_une_remise_ouverte_est_detenu():
    assert etat_ligne(non_restitue=False, rendu=False, remise_en_cours=True, materiel_affecte=True) == "detenu"


def test_constat_l_emporte_sur_tout():
    assert etat_ligne(non_restitue=True, rendu=False, remise_en_cours=True, materiel_affecte=True) == "non_restitue"
    assert etat_ligne(non_restitue=True, rendu=True, remise_en_cours=False, materiel_affecte=False) == "non_restitue"


@pytest.mark.parametrize("rendu, en_cours, affecte", [(True, True, True), (False, False, True), (False, True, False),
                                                      (True, False, False)])
def test_sinon_le_materiel_est_rendu_au_titre_de_cette_remise(rendu, en_cours, affecte):
    # Restitue (date de retour), remise close, ou materiel qui n'est plus affecte (echange, reaffecte ailleurs ensuite).
    assert etat_ligne(non_restitue=False, rendu=rendu, remise_en_cours=en_cours, materiel_affecte=affecte) == "rendu"


# --- Type d'un document scelle ---

@pytest.mark.parametrize("connu", ["remise", "restitution", "echange"])
def test_type_du_faisceau_de_preuves(connu):
    assert type_document(connu, "2026/2026_11_30_FICTIF_LEA_LFI_001.pdf") == connu


def test_repli_sur_l_ancien_nom_de_fichier():
    assert type_document(None, "2025/restitution_12.pdf") == "restitution"
    assert type_document("inconnu", "2025/remise_12.pdf") == "remise"
    assert type_document(None, None) == "remise"
