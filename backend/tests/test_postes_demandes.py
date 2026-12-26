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

"""Tests unitaires des demandes d'ajout de poste (app/postes_demandes.py) : motif et commentaire, message au demandeur, vue du
demandeur. Sans base de donnees ; creation, doublons, droits, traitement, e-mail et purge sont dans tests/postes_check.py."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.postes import PosteInvalide
from app.postes_demandes import MAX_MOTIF, RETENTION_DEFAUT_MOIS, message_traitement, nettoyer_texte_court, vue_demandeur


def demande(**kw):
    base = dict(id=7, libelle_propose="Chauffeur poids lourd", motif="Nouveau site", statut="en_attente", cree_le=datetime(2026, 11, 27),
                traite_le=None, code_poste_cree=None, commentaire=None, demande_par_account_id=3, demande_par_token_id=None)
    return SimpleNamespace(**{**base, **kw})


def test_motif_facultatif_et_espaces_reduits():
    assert nettoyer_texte_court(None, "Motif") is None
    assert nettoyer_texte_court("   ", "Motif") is None
    assert nettoyer_texte_court("  Nouveau   site ", "Motif") == "Nouveau site"


def test_motif_longueur_maximale():
    assert nettoyer_texte_court("m" * MAX_MOTIF, "Motif") == "m" * MAX_MOTIF
    with pytest.raises(PosteInvalide):
        nettoyer_texte_court("m" * (MAX_MOTIF + 1), "Motif")


@pytest.mark.parametrize("valeur", ["a" + chr(0) + "b", "a" + chr(10) + "b", chr(27) + "[2J", 12])
def test_motif_refuse(valeur):
    with pytest.raises(PosteInvalide):
        nettoyer_texte_court(valeur, "Commentaire")


def test_message_acceptee_avec_code():
    m = message_traitement(demande(statut="acceptee", code_poste_cree="CHAUFFEUR-PL"))
    assert m == 'Votre demande de poste "Chauffeur poids lourd" a \u00e9t\u00e9 accept\u00e9e : poste CHAUFFEUR-PL disponible dans la fiche salari\u00e9.'


def test_message_refusee_avec_commentaire_sans_motif():
    m = message_traitement(demande(statut="refusee", commentaire="Utiliser Conducteur d'engins"))
    assert m.endswith("a \u00e9t\u00e9 refus\u00e9e. Commentaire : Utiliser Conducteur d'engins")
    assert "Nouveau site" not in m


def test_vue_demandeur_sans_motif_ni_comptes():
    v = vue_demandeur(demande(statut="refusee", commentaire="non"))
    assert set(v) == {"id", "libelle_propose", "statut", "cree_le", "traite_le", "code_poste", "commentaire"}


def test_conservation_douze_mois():
    assert RETENTION_DEFAUT_MOIS == 12
