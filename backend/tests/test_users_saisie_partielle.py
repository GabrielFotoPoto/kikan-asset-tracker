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

"""PUT /users/{id} : un champ absent de la requete garde sa valeur en base, un null explicite l'efface
(routers/users.py, _garder_les_champs_absents). Sans base de donnees ; la route est couverte par
tests/users_minimisation_check.py. Donnees fictives uniquement."""
import os
import secrets
from datetime import date

# app.auth refuse de se charger sans cle de session solide : cle jetable propre a ce processus de test.
os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402

from app.models import User  # noqa: E402
from app.routers.users import UserSaisie, _garder_les_champs_absents  # noqa: E402
from app.vue_salarie import CHAMPS_LISTE  # noqa: E402


def actuel():
    return User(id=5, matricule="ZZ-005", nom="Fictif", prenom="Alex", entite_id=1, email="alex.fictif@exemple.test",
                service="Compta", acronyme="ZZF", code_poste="ZZP", date_arrivee=date(2026, 1, 5))


def saisie(**champs):
    data = UserSaisie.model_validate(champs)
    _garder_les_champs_absents(data, actuel())
    return data


def test_ligne_de_liste_renvoyee_telle_quelle_garde_email_et_acronyme():
    """Une ligne de GET /users pour rh (CHAMPS_LISTE, sans e-mail ni acronyme) renvoyee en PUT n'efface rien."""
    ligne = {k: getattr(actuel(), k) for k in CHAMPS_LISTE if k != "id"}
    data = saisie(**ligne)
    assert data.email == "alex.fictif@exemple.test" and data.acronyme == "ZZF"


def test_email_null_explicite_efface():
    assert saisie(nom="Fictif", prenom="Alex", email=None).email is None


def test_valeur_fournie_remplace():
    data = saisie(nom="Fictif", prenom="Alex", email="autre.fictif@exemple.test", service="Paie")
    assert data.email == "autre.fictif@exemple.test" and data.service == "Paie" and data.acronyme == "ZZF"


@pytest.mark.parametrize("champ", sorted(set(UserSaisie.model_fields) - {"nom", "prenom"}))
def test_chaque_champ_absent_est_garde(champ):
    assert getattr(saisie(nom="Autre", prenom="Nom"), champ) == getattr(actuel(), champ)


@pytest.mark.parametrize("champ", ["matricule", "entite_id", "service", "code_poste", "date_arrivee", "email"])
def test_chaque_champ_null_explicite_est_transmis(champ):
    assert getattr(saisie(nom="Fictif", prenom="Alex", **{champ: None}), champ) is None
