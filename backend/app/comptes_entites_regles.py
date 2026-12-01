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

"""Droits, minimisation et genre de confirmation des routes /v1 des comptes, des jetons et des entites (lot 1e, partie 1).

Fonctions pures, testees sans base (backend/tests/test_comptes_entites_regles.py). Les routes /v1 appellent les memes
fonctions que l'ecran, puis ne gardent ici qu'une liste blanche de champs :
- un compte : identifiant technique, role, actif, portee ; ni identifiant de connexion, ni nom, ni e-mail, ni MFA, ni
  hash, ni derniere connexion, ni lien SSO ;
- un jeton : metadonnees seulement ; jamais le secret, le prefixe ni l'empreinte, ni l'identifiant de connexion du createur.
Seule ecriture : creer une entite, sous confirmation prouvee (0c). Restent a l'ecran : comptes, roles, portail, SSO,
deplacement et suppression d'entites, revocation de jetons. Aucune route /v1 ne cree un jeton ni ne change ses droits.
"""

DROIT_COMPTES = "comptes_lecture"
DROIT_JETONS = "jetons_lecture"
DROIT_ENTITES = "entites_lecture"
DROIT_ENTITES_ACTION = "entites_action"
# Reserves au role informatique, comme les ecrans Comptes, Integrations et Entites ; jamais coches par defaut.
DROITS = frozenset({DROIT_COMPTES, DROIT_JETONS, DROIT_ENTITES, DROIT_ENTITES_ACTION})

ENTITE_CREATION = "entite_creation"
GENRES = (ENTITE_CREATION,)
DROIT_DU_GENRE = {ENTITE_CREATION: DROIT_ENTITES_ACTION}
OPERATIONS = {f"{ENTITE_CREATION}.creer": "Création d'une entité"}
OPERATION_DU_GENRE = {op.split(".", 1)[0]: op for op in OPERATIONS}
CHAMPS = {ENTITE_CREATION: (("code", "Code"), ("nom", "Nom"), ("code_parent", "Entité parente (code)"),
                            ("actif", "Active"))}
ACTION_CLIC = {ENTITE_CREATION: "api_entite_creation"}
# Trace ecrite au clic dans la transaction de la creation (apres la comparaison), avant celles de la confirmation.
ACTION_METIER = "entite_creee"
TEXTES = {"code": 50, "nom": 200, "code_parent": 50}
TEXTES_DU_GENRE = {ENTITE_CREATION: TEXTES}

# Listes blanches : un champ ajoute a l'ecran ne sort pas par l'API sans decision.
CHAMPS_COMPTE = ("id", "role", "actif", "portee_globale", "entites")
CHAMPS_JETON = ("id", "nom", "usage", "mode_strict", "droits", "expire_le", "revoque", "cree_le", "cree_par_account_id")
CHAMPS_ENTITE = ("id", "code", "nom", "code_parent", "actif")


def compte(vue: dict) -> dict:
    """Compte minimise : de quoi savoir qui a quel role et quelle portee, sans designer la personne."""
    sortie = {c: vue[c] for c in CHAMPS_COMPTE}
    sortie["role"] = getattr(sortie["role"], "value", sortie["role"])
    return sortie


def jeton(vue: dict) -> dict:
    """Metadonnees d'un jeton : revoque = desactive a l'ecran (une echeance passee se lit dans expire_le)."""
    sortie = {c: vue[c] for c in CHAMPS_JETON if c != "revoque"}
    sortie["revoque"] = not vue["actif"]
    return sortie


def entite(obj) -> dict:
    return {c: getattr(obj, c) for c in CHAMPS_ENTITE}


def entites_triees(lignes) -> list[dict]:
    return [entite(e) for e in sorted(lignes, key=lambda e: (e.code or "").lower())]


def cible(contenu: dict) -> str:
    """Cible d'une creation d'entite : son code (sensible a la casse, comme l'unicite a l'ecran)."""
    return f"entites/code/{contenu.get('code') or ''}"
