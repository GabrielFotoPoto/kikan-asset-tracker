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

"""Actions /v1 de l'import et des connecteurs (lot 1g, partie 2) : droits, confirmation prouvee, minimisation."""
import json

import pytest

from app import confirmation_regles as conf
from app import connecteurs_actions_regles as regles
from app.apitoken import DROITS

DOMAINE = "fictif.exemple.test"


@pytest.mark.parametrize("role", ["rh", "lecture", "demandeur"])
def test_actions_jamais_hors_informatique(role):
    assert conf.droits_effectifs(regles.DROITS, role, role) == frozenset()


def test_actions_pour_informatique_et_declarees_cote_jeton():
    assert conf.droits_effectifs(regles.DROITS, "informatique", "informatique") == regles.DROITS
    assert regles.DROITS <= set(DROITS)


def test_chaque_action_est_confirmable_avec_son_droit():
    routes = {genre: cle for cle, genre in conf.CONFIRMABLES.items() if genre in regles.GENRES}
    assert set(routes) == set(regles.GENRES)
    for genre in regles.GENRES:
        operation = regles.OPERATION_DU_GENRE[genre]
        assert operation in conf.OPERATIONS and conf.genre_de(operation) == genre
        assert conf.DROIT_ECRITURE[genre] == regles.droit_requis(genre)
        assert conf.action_clic(genre) == f"api_{genre}" and genre in conf.GENRES_CONTEXTE


def test_apercus_glpi_sont_des_lectures_sans_confirmation():
    for chemin in regles.APERCUS_GLPI_V1:
        assert ("POST", chemin) in conf.LECTURES_PAR_POST and ("POST", chemin) not in conf.CONFIRMABLES


def test_connexion_des_personnes_jamais_par_l_api():
    chemins = {c for _, c in conf.CONFIRMABLES}
    assert not {c for c in chemins if c.startswith(("/v1/ldap", "/v1/sso"))} - {"/v1/ldap/test", "/v1/sso/tester-config"}


@pytest.mark.parametrize("champ", ["url", "verifier_cert", "jeton", "app_token"])
def test_adresse_certificat_et_jetons_glpi_jamais_modifiables(champ):
    with pytest.raises(ValueError):
        regles.nouveaux_reglages_glpi({c: None for c in regles.REGLAGES_GLPI}, {champ: "x"})


def test_resume_d_import_sans_contenu_ni_message():
    rapport = {"kind": "utilisateurs", "total": 3, "imported": 1, "skipped": 1, "errors_total": 1, "sha256": "ab",
               "errors": [{"ligne": 4, "message": "email deja utilise : nom@" + DOMAINE}], "lignes": [{"message": "Fictif"}]}
    resume = regles.resume_import(rapport)
    assert resume == {"kind": "utilisateurs", "lignes": 3, "creees": 1, "ignorees": 1, "erreurs": 1, "sha256": "ab"}
    assert regles.lignes_en_erreur(rapport) == [4] and DOMAINE not in json.dumps(resume)


def test_apercus_glpi_sans_donnee_nominative():
    propositions = {"actifs": [{"externe_id": "Computer:1", "nom": "PC-Fictif", "serial": "S1", "utilisateur": "login.fictif",
                                "itemtype": "Computer", "etat_import": "nouveau", "importable": True}],
                    "salaries": [{"externe_id": "User:1", "nom": "Fictif", "prenom": "Prenom", "email": "a@" + DOMAINE,
                                  "login": "login.fictif", "matricule": "M1", "etat_import": "nouveau"}]}
    texte = json.dumps(regles.apercu_import(propositions))
    assert not any(mot in texte for mot in ("Fictif", "Prenom", DOMAINE, "login.fictif", "M1", "S1"))
    export = regles.apercu_export([{"id": 1, "nom": "Fictif", "email": "a@" + DOMAINE, "matricule": "M1", "statut": "actif",
                                    "etat_export": "a_creer", "a_traiter": True,
                                    "actifs": [{"id": 2, "type": "PC", "numero_serie": "S1", "etat_export": "a_creer"}]}])
    assert not any(mot in json.dumps(export) for mot in ("Fictif", DOMAINE, "M1", "S1"))


def test_repartition_bilan_et_texte_de_reglage():
    assert regles.repartition(["nouveau", "nouveau", "homonyme"]) == "homonyme=1, nouveau=2"
    assert regles.bilan({"resume": {"actif_cree": 2}, "resultats": [{"message": "fictif"}]}) == "actif_cree=2"
    assert regles.texte_reglage({"3": 7}) == "3 -> 7" and regles.texte_reglage(["A", "B"]) == "A, B"
