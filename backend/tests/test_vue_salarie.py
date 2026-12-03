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

"""Tests unitaires de la fiche salarie renvoyee par /users selon le role (app/vue_salarie.py) : liste complete pour
l'informatique seule, champs de la liste pour rh, champs minimaux pour lecture (ni service, ni poste, ni dates) ; fiche
complete pour informatique et rh, minimale sinon ; un champ retire est absent (ni vide ni null). Les routes sont couvertes
par tests/users_minimisation_check.py et tests/lecture_minimisation_check.py."""
from datetime import date, datetime
from types import SimpleNamespace

import pytest

from app.models import Role, User
from app.vue_salarie import CHAMPS_LECTURE, CHAMPS_LISTE, salarie_lu, salaries_listes

RETIRES = {"email", "acronyme", "compteur_documents", "cree_le", "maj_le"}
RETIRES_LECTURE = {"service", "code_poste", "date_arrivee", "date_sortie"}


def salarie(**kw):
    base = dict(id=9, matricule="ZZ-009", nom="Fictif", prenom="Alex", entite_id=1, email="alex.fictif@exemple.test",
                service="Compta", acronyme="ZZF", code_poste=None, date_arrivee=date(2026, 1, 5),
                compteur_documents=2, cree_le=datetime(2026, 1, 1), maj_le=datetime(2026, 1, 2))
    base.update(kw)
    return User(**base)


def compte(role):
    return SimpleNamespace(role=role)


def json_de(vue):
    return vue.model_dump(mode="json", exclude_unset=True)


@pytest.mark.parametrize("role", [Role.informatique, "informatique"])
def test_liste_complete_pour_l_informatique(role):
    (lu,) = [json_de(v) for v in salaries_listes([salarie()], compte(role))]
    assert lu["email"] == "alex.fictif@exemple.test" and lu["acronyme"] == "ZZF" and lu["compteur_documents"] == 2
    assert RETIRES <= lu.keys()


@pytest.mark.parametrize("role", ["rh", Role.rh])
def test_liste_detaillee_pour_les_rh(role):
    (lu,) = [json_de(v) for v in salaries_listes([salarie(code_poste="ZZ-COMPTA")], compte(role))]
    assert set(lu) == {*CHAMPS_LISTE, "derniere_activite"}
    assert lu["derniere_activite"] is None
    assert not (RETIRES & lu.keys())
    assert lu["nom"] == "Fictif" and lu["matricule"] == "ZZ-009" and lu["date_arrivee"] == "2026-01-05"
    assert lu["service"] == "Compta" and lu["code_poste"] == "ZZ-COMPTA"


@pytest.mark.parametrize("role", ["lecture", Role.lecture, "demandeur", "", None])
def test_liste_minimale_pour_la_lecture_et_tout_autre_role(role):
    """Refus par defaut : un role qui n'est ni informatique ni rh ne recoit ni service, ni poste, ni dates."""
    (lu,) = [json_de(v) for v in salaries_listes([salarie(code_poste="ZZ-COMPTA", date_sortie=date(2026, 12, 15))],
                                                 compte(role))]
    assert set(lu) == set(CHAMPS_LECTURE)
    assert not ((RETIRES | RETIRES_LECTURE) & lu.keys())
    assert lu == {"id": 9, "matricule": "ZZ-009", "nom": "Fictif", "prenom": "Alex", "entite_id": 1, "statut": "actif"}


@pytest.mark.parametrize("role", ["informatique", "rh", Role.rh])
def test_fiche_complete_pour_les_roles_qui_ecrivent(role):
    lu = json_de(salarie_lu(salarie(), compte(role)))
    assert lu["email"] == "alex.fictif@exemple.test" and lu["acronyme"] == "ZZF"
    assert "derniere_activite" not in lu


@pytest.mark.parametrize("role", ["lecture", Role.lecture, "demandeur", None])
def test_fiche_minimale_pour_la_lecture(role):
    lu = json_de(salarie_lu(salarie(code_poste="ZZ-COMPTA", date_sortie=date(2026, 12, 15)), compte(role)))
    assert set(lu) == set(CHAMPS_LECTURE)
    assert not (RETIRES_LECTURE & lu.keys())


@pytest.mark.parametrize("role", ["informatique", "rh"])
def test_fiche_complete_garde_service_poste_et_dates(role):
    lu = json_de(salarie_lu(salarie(code_poste="ZZ-COMPTA", date_sortie=date(2026, 12, 15)), compte(role)))
    assert lu["service"] == "Compta" and lu["code_poste"] == "ZZ-COMPTA"
    assert lu["date_arrivee"] == "2026-01-05" and lu["date_sortie"] == "2026-12-15"


def test_champs_lecture_sous_ensemble_de_la_liste_sans_service_ni_dates():
    assert set(CHAMPS_LECTURE) < set(CHAMPS_LISTE)
    assert not (RETIRES_LECTURE & set(CHAMPS_LECTURE))
    assert set(CHAMPS_LISTE) - set(CHAMPS_LECTURE) == RETIRES_LECTURE


def test_email_absent_indiscernable_d_un_email_masque():
    avec = json_de(salarie_lu(salarie(), compte("lecture")))
    sans = json_de(salarie_lu(salarie(email=None, acronyme=None), compte("lecture")))
    assert avec.keys() == sans.keys()


def test_champs_vides_gardes_dans_la_liste_reduite():
    """Les champs de la liste restent presents meme vides (null) : les ecrans les affichent ('-')."""
    lu = json_de(salaries_listes([salarie(service=None, matricule=None)], compte("rh"))[0])
    assert lu["service"] is None and lu["matricule"] is None


def test_champs_liste_sans_donnee_de_contact():
    assert not ({"email", "acronyme", "compteur_documents"} & set(CHAMPS_LISTE))


@pytest.mark.parametrize("role", ["informatique", "rh"])
def test_fiche_complete_garde_email_et_acronyme_null(role):
    """Malgre exclude_unset, la fiche complete porte les cles email et acronyme a null : ficheComplete() de l'interface
    (frontend/src/ficheSalarie.js) en depend pour ouvrir le formulaire."""
    lu = json_de(salarie_lu(salarie(email=None, acronyme=None), compte(role)))
    assert "email" in lu and lu["email"] is None
    assert "acronyme" in lu and lu["acronyme"] is None


@pytest.mark.parametrize("role", ["informatique", "rh", "lecture"])
def test_valeurs_historiques_hors_bornes_restent_lisibles(role):
    """Une lecture ne repasse pas les controles de saisie : un nom trop long ou un acronyme qui ne fait pas 3 lettres,
    ecrits avant la borne ou hors API, ne levent pas d'erreur (sinon GET /users repondrait 500)."""
    u = salarie()
    u.nom, u.email, u.acronyme = "N" * 250, "e" * 210 + "@exemple.test", "ZZ"  # bornes : 200, 200, 3 lettres
    vue = salaries_listes([u], compte(role))[0] if role == "informatique" else salarie_lu(u, compte(role))
    lu = json_de(vue)
    assert lu["nom"] == "N" * 250
    if role != "lecture":
        assert lu["acronyme"] == "ZZ" and lu["email"].startswith("eee")
