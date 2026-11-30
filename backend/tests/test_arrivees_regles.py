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

"""Tests unitaires des regles de l'arrivee par /v1 (app/arrivees.py) : statut a la creation dans le fuseau de l'organisation,
situation memorisee pour le clic. Sans base de donnees ; le parcours complet est dans tests/arrivees_v1_check.py.
"""
import os
import secrets
from datetime import date

# app.arrivees charge l'authentification, qui exige une cle de session : cle jetable propre a ce test.
os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

from app import arrivees  # noqa: E402
from app.models import EmployeeStatus, User  # noqa: E402


def test_statut_a_l_arrivee_compte_les_jours_dans_le_fuseau_de_l_organisation(monkeypatch):
    monkeypatch.setattr(arrivees, "jour_local", lambda: date(2026, 12, 1))   # minuit passe a Paris, pas encore en UTC
    assert arrivees.statut_a_l_arrivee(date(2026, 12, 2)) == EmployeeStatus.prevu
    assert arrivees.statut_a_l_arrivee(date(2026, 12, 1)) == EmployeeStatus.actif
    assert arrivees.statut_a_l_arrivee(None) == EmployeeStatus.actif


def test_situation_d_une_arrivee_change_avec_le_statut_a_la_creation():
    assert arrivees.etat_arrivee(EmployeeStatus.prevu) != arrivees.etat_arrivee(EmployeeStatus.actif)
    assert arrivees.etat_arrivee(EmployeeStatus.prevu) == arrivees.etat_arrivee(EmployeeStatus.prevu)


def test_situation_d_une_fiche_couvre_chaque_champ_de_la_carte():
    fiche = User(nom="FICTIF", prenom="Lea", matricule="M1", email="lea@exemple.test", service="Compta", entite_id=1,
                 date_arrivee=date(2026, 12, 1), acronyme="LFI", statut=EmployeeStatus.prevu)
    vue = arrivees.etat_fiche(fiche)
    for champ, autre in (("nom", "AUTRE"), ("prenom", "Zoe"), ("matricule", "M2"), ("email", None), ("service", None),
                         ("entite_id", 2), ("date_arrivee", date(2026, 12, 2)), ("acronyme", "ZFI"),
                         ("statut", EmployeeStatus.actif), ("code_poste", "P1")):
        copie = fiche.model_copy(update={champ: autre})
        assert arrivees.etat_fiche(copie) != vue, champ
