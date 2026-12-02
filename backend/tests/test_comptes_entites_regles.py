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

"""Comptes, jetons et entites en /v1 (lot 1e, partie 1) : droits, minimisation, confirmation prouvee, routes exclues."""
from datetime import date, datetime
from types import SimpleNamespace

import pytest

from app import comptes_entites_regles as regles
from app import confirmation_regles as conf
from app.apitoken import DROITS
from app.models import Role

VUE_COMPTE = {"id": 7, "username": "prenom.nom", "role": Role.rh, "actif": True, "nom_affiche": "Prenom Nom",
              "email": "prenom.nom@exemple.test", "must_change_password": False, "derniere_connexion": datetime(2026, 11, 30),
              "source_auth": "local", "sso_upn": "prenom.nom@exemple.test", "sso_lie": False, "secours": False,
              "portee_globale": False, "user_id": 3, "entites": [2, 5], "portee": None}
VUE_JETON = {"id": 4, "nom": "Assistant", "prefixe": "kik_abcd", "source": "assistant", "droits": ["entites_lecture"],
             "portee_globale": True, "mode_strict": True, "entites": [], "expire_le": date(2026, 12, 31), "actif": False,
             "usage": "assistant", "roles_delegants": ["informatique"], "expire": False, "cree_par": "prenom.nom",
             "cree_par_account_id": 7, "cree_le": datetime(2026, 11, 1), "derniere_utilisation": None, "utilisations": 3,
             "hebergement": "local", "ips_autorisees": ["10.0.0.12/32"]}


@pytest.mark.parametrize("role", ["rh", "lecture", "demandeur"])
def test_droits_jamais_hors_informatique(role):
    assert conf.droits_effectifs(regles.DROITS, role, role) == frozenset()


def test_droits_pour_informatique_et_declares_cote_jeton():
    assert conf.droits_effectifs(regles.DROITS, "informatique", "informatique") == regles.DROITS
    assert regles.DROITS <= set(DROITS)


def test_compte_minimise():
    sortie = regles.compte(VUE_COMPTE)
    assert sortie == {"id": 7, "role": "rh", "actif": True, "portee_globale": False, "entites": [2, 5]}


def test_jeton_metadonnees_seulement():
    sortie = regles.jeton(VUE_JETON)
    assert set(sortie) == set(regles.CHAMPS_JETON)
    assert sortie["revoque"] is True and sortie["cree_par_account_id"] == 7
    assert sortie["hebergement"] == "local" and sortie["restreint_par_ip"] is True and "10.0.0.12" not in repr(sortie)
    texte = repr(sortie)
    assert "kik_abcd" not in texte and "prenom.nom" not in texte and "token_hash" not in texte


@pytest.mark.parametrize("interdit", ["prefixe", "token_hash", "source", "cree_par", "derniere_utilisation", "jeton",
                                      "ips_autorisees"])
def test_jeton_jamais_de_champ_exploitable(interdit):
    assert interdit not in regles.CHAMPS_JETON


@pytest.mark.parametrize("interdit", ["username", "email", "nom_affiche", "password_hash", "mfa_secret", "derniere_connexion",
                                      "sso_upn", "derniere_ip"])
def test_compte_jamais_de_donnee_personnelle(interdit):
    assert interdit not in regles.CHAMPS_COMPTE


def test_entites_triees_par_code():
    lignes = [SimpleNamespace(id=2, code="b", nom="B", code_parent=None, actif=True),
              SimpleNamespace(id=1, code="A", nom="A", code_parent=None, actif=False)]
    assert [e["id"] for e in regles.entites_triees(lignes)] == [1, 2]
    assert set(regles.entite(lignes[0])) == set(regles.CHAMPS_ENTITE)


def test_creation_confirmable_avec_son_droit():
    assert conf.CONFIRMABLES[("POST", "/v1/entites")] == regles.ENTITE_CREATION
    operation = regles.OPERATION_DU_GENRE[regles.ENTITE_CREATION]
    assert operation in conf.OPERATIONS and conf.genre_de(operation) == regles.ENTITE_CREATION
    assert conf.DROIT_ECRITURE[regles.ENTITE_CREATION] == regles.DROIT_ENTITES_ACTION
    assert regles.ENTITE_CREATION in conf.GENRES_CONTEXTE
    assert conf.action_clic(regles.ENTITE_CREATION) == "api_entite_creation"
    assert conf.cible_de(regles.ENTITE_CREATION, {"code": "Siege"}) == "entites/code/Siege"


@pytest.mark.parametrize("methode,chemin", [("POST", "/v1/comptes"), ("PUT", "/v1/comptes/{account_id}"),
                                            ("POST", "/v1/comptes/{account_id}/activer"),
                                            ("POST", "/v1/comptes/{account_id}/reactiver"),
                                            ("PUT", "/v1/comptes/{account_id}/role"),
                                            ("PUT", "/v1/entites/{entite_id}"), ("DELETE", "/v1/entites/{entite_id}"),
                                            ("POST", "/v1/jetons"), ("PUT", "/v1/jetons/{token_id}/mode"),
                                            ("POST", "/v1/jetons/{token_id}/droits")])
def test_routes_exclues_jamais_confirmables(methode, chemin):
    assert (methode, chemin) not in conf.CONFIRMABLES


def test_lectures_jamais_cochees_par_defaut():
    """Le formulaire de jeton (frontend/src/jetons.js) ne coche que des droits de base ; aucun droit de ce lot."""
    from pathlib import Path
    racine = Path(__file__).resolve().parents[2] / "frontend" / "src" / "jetons.js"
    if not racine.exists():   # image du backend sans le frontend : controle fait par jetons.test.js
        pytest.skip("frontend absent")
    ligne = next(l for l in racine.read_text(encoding="utf-8").splitlines() if "DROITS_PAR_DEFAUT =" in l)
    assert not any(d in ligne for d in regles.DROITS)


# --- Partie 2 : actions qui retirent un acces ou n'en changent aucun ---

@pytest.mark.parametrize("genre,methode,chemin", [
    (regles.JETON_REVOCATION, "POST", "/v1/jetons/{token_id}/revoquer"),
    (regles.COMPTE_DESACTIVATION, "POST", "/v1/comptes/{account_id}/desactiver"),
    (regles.ENTITE_MODIFICATION, "PATCH", "/v1/entites/{entite_id}"),
])
def test_actions_partie2_confirmables_avec_leur_droit(genre, methode, chemin):
    assert conf.CONFIRMABLES[(methode, chemin)] == genre
    operation = regles.OPERATION_DU_GENRE[genre]
    assert operation in conf.OPERATIONS and conf.genre_de(operation) == genre
    assert conf.DROIT_ECRITURE[genre] == regles.DROIT_DU_GENRE[genre] and genre in conf.GENRES_CONTEXTE
    assert conf.action_clic(genre) == regles.ACTION_CLIC[genre]


def test_cibles_par_identifiant_technique():
    assert conf.cible_de(regles.JETON_REVOCATION, {"token_id": 4}) == "jetons/4"
    assert conf.cible_de(regles.COMPTE_DESACTIVATION, {"account_id": 7}) == "comptes/7"
    assert conf.cible_de(regles.ENTITE_MODIFICATION, {"entite_id": 2}) == "entites/2"


def test_carte_sans_nom_de_personne():
    """Ni identifiant de connexion, ni nom, ni e-mail d'un compte sur les cartes de ce lot."""
    for genre in regles.GENRES:
        champs = {c for c, _ in regles.CHAMPS[genre]}
        assert not champs & {"username", "email", "nom_affiche", "cree_par", "prefixe", "token_hash"}


def test_desactivation_jamais_pour_le_portail():
    assert "demandeur" not in regles.ROLES_DESACTIVABLES


@pytest.mark.parametrize("operation", ["compte_activation", "compte_role", "compte_portee", "jeton_creation", "jeton_droits",
                                       "jeton_mode", "entite_deplacement", "entite_suppression"])
def test_aucune_operation_qui_accorde_un_acces(operation):
    assert operation not in regles.OPERATION_DU_GENRE and operation not in conf.DROIT_ECRITURE


def test_droits_partie2_jamais_hors_informatique():
    nouveaux = {regles.DROIT_JETONS_ACTION, regles.DROIT_COMPTES_ACTION}
    assert nouveaux <= regles.DROITS
    for role in ("rh", "lecture", "demandeur"):
        assert conf.droits_effectifs(nouveaux, role, role) == frozenset()


@pytest.mark.parametrize("role", [Role.demandeur, "demandeur"])
def test_compte_portail_jamais_expose_en_v1(role):
    with pytest.raises(ValueError):
        regles.compte({**VUE_COMPTE, "role": role})


def test_compte_portail_desactivation_404_neutre():
    from app import arrivees, comptes_entites_actions as actions

    class _SessionFictive:
        def __init__(self, cible):
            self._cible = cible

        def get(self, _modele, _identifiant):
            return self._cible

    portail = SimpleNamespace(id=99, role=Role.demandeur, actif=True)
    with pytest.raises(arrivees.Refus) as exc_portail:
        actions._compte_vise(_SessionFictive(portail), {"account_id": 99}, None, verrou=False)
    with pytest.raises(arrivees.Refus) as exc_inconnu:
        actions._compte_vise(_SessionFictive(None), {"account_id": 999999}, None, verrou=False)
    assert exc_portail.value.code == 404 and exc_inconnu.value.code == 404
    assert exc_portail.value.message == exc_inconnu.value.message


def test_constante_compte_portail_supprimee():
    assert not hasattr(regles, "COMPTE_PORTAIL")

