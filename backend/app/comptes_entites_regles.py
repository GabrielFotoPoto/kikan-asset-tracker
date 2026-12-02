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
# Partie 2 : actions qui RETIRENT un acces (revoquer un jeton, desactiver un compte), jamais l'inverse.
DROIT_JETONS_ACTION = "jetons_action"
DROIT_COMPTES_ACTION = "comptes_action"
# Reserves au role informatique, comme les ecrans Comptes, Integrations et Entites ; jamais coches par defaut.
DROITS = frozenset({DROIT_COMPTES, DROIT_JETONS, DROIT_ENTITES, DROIT_ENTITES_ACTION, DROIT_JETONS_ACTION,
                    DROIT_COMPTES_ACTION})

ENTITE_CREATION = "entite_creation"
ENTITE_MODIFICATION = "entite_modification"
JETON_REVOCATION = "jeton_revocation"
COMPTE_DESACTIVATION = "compte_desactivation"
GENRES = (ENTITE_CREATION, ENTITE_MODIFICATION, JETON_REVOCATION, COMPTE_DESACTIVATION)
DROIT_DU_GENRE = {ENTITE_CREATION: DROIT_ENTITES_ACTION, ENTITE_MODIFICATION: DROIT_ENTITES_ACTION,
                  JETON_REVOCATION: DROIT_JETONS_ACTION, COMPTE_DESACTIVATION: DROIT_COMPTES_ACTION}
OPERATIONS = {f"{ENTITE_CREATION}.creer": "Création d'une entité",
              f"{ENTITE_MODIFICATION}.modifier": "Modification du nom ou de l'état d'une entité",
              f"{JETON_REVOCATION}.revoquer": "Révocation d'un jeton d'API (définitive)",
              f"{COMPTE_DESACTIVATION}.desactiver": "Désactivation d'un compte Kikan"}
OPERATION_DU_GENRE = {op.split(".", 1)[0]: op for op in OPERATIONS}
# Cartes : identifiants techniques, nom du jeton ou code d'entite ; jamais le nom ni l'identifiant de connexion d'une personne.
CHAMPS = {ENTITE_CREATION: (("code", "Code"), ("nom", "Nom"), ("code_parent", "Entité parente (code)"),
                            ("actif", "Active")),
          ENTITE_MODIFICATION: (("entite_id", "Entité (numéro)"), ("code", "Code (inchangé)"), ("nom_actuel", "Nom actuel"),
                                ("nom", "Nouveau nom"), ("actif_actuel", "Active actuellement"), ("actif", "Active après")),
          JETON_REVOCATION: (("token_id", "Jeton (numéro)"), ("nom", "Jeton"), ("usage", "Usage"), ("droits", "Droits retirés"),
                             ("expire_le", "Échéance")),
          COMPTE_DESACTIVATION: (("account_id", "Compte (numéro)"), ("role", "Rôle"), ("portee", "Portée"),
                                 ("delegations", "Délégations en cours terminées"))}
ACTION_CLIC = {ENTITE_CREATION: "api_entite_creation", ENTITE_MODIFICATION: "api_entite_modification",
               JETON_REVOCATION: "api_jeton_revocation", COMPTE_DESACTIVATION: "api_compte_desactivation"}
# Trace ecrite au clic dans la transaction de la creation (apres la comparaison), avant celles de la confirmation.
ACTION_METIER = "entite_creee"
# Memes actions que l'ecran, ecrites au clic dans la transaction, apres la comparaison.
ACTION_METIER_DU_GENRE = {ENTITE_CREATION: ACTION_METIER, ENTITE_MODIFICATION: "modification",
                          JETON_REVOCATION: "jeton_api_revoque", COMPTE_DESACTIVATION: "compte_modifie"}
TEXTES = {"code": 50, "nom": 200, "code_parent": 50}
TEXTES_DU_GENRE = {ENTITE_CREATION: TEXTES, ENTITE_MODIFICATION: {"nom": 200}, JETON_REVOCATION: {},
                   COMPTE_DESACTIVATION: {}}
# Roles qu'un assistant peut desactiver : pas les comptes du portail (demandeur), restes a l'ecran.
OBJET_DU_GENRE = {ENTITE_CREATION: "entite", ENTITE_MODIFICATION: "entite", JETON_REVOCATION: "jeton",
                  COMPTE_DESACTIVATION: "compte"}
ROLES_DESACTIVABLES = ("informatique", "rh", "lecture")
AUTO_REVOCATION = ("Un jeton ne se révoque pas lui-même par l'API : la révocation terminerait la délégation qui porte la "
                   "confirmation. Révoquez-le à l'écran Intégrations, ou terminez la délégation.")
AUTO_DESACTIVATION = "Vous ne pouvez pas désactiver votre propre compte"
COMPTE_PORTAIL = "Compte du portail : sa désactivation se fait à l'écran Comptes"
DEJA_REVOQUE = "Jeton déjà révoqué"
DEJA_INACTIF = "Compte déjà désactivé"

# Listes blanches : un champ ajoute a l'ecran ne sort pas par l'API sans decision.
CHAMPS_COMPTE = ("id", "role", "actif", "portee_globale", "entites")
CHAMPS_JETON = ("id", "nom", "usage", "mode_strict", "droits", "expire_le", "revoque", "cree_le", "cree_par_account_id",
                "hebergement", "restreint_par_ip")
# Calcules a partir de la vue de l'ecran : jamais la liste des adresses autorisees (minimisation), seulement son existence.
CHAMPS_JETON_CALCULES = ("revoque", "restreint_par_ip")
CHAMPS_ENTITE = ("id", "code", "nom", "code_parent", "actif")


def compte(vue: dict) -> dict:
    """Compte minimise hors portail demandeur : de quoi savoir qui a quel role et quelle portee, sans designer la personne."""
    role = getattr(vue["role"], "value", vue["role"])
    if role not in ROLES_DESACTIVABLES:
        raise ValueError("Compte du portail demandeur jamais expose par /v1")
    sortie = {c: vue[c] for c in CHAMPS_COMPTE}
    sortie["role"] = role
    return sortie


def jeton(vue: dict) -> dict:
    """Metadonnees d'un jeton : revoque = desactive a l'ecran (une echeance passee se lit dans expire_le)."""
    sortie = {c: vue[c] for c in CHAMPS_JETON if c not in CHAMPS_JETON_CALCULES}
    sortie["revoque"] = not vue["actif"]
    sortie["restreint_par_ip"] = bool(vue.get("ips_autorisees"))
    return sortie


def entite(obj) -> dict:
    return {c: getattr(obj, c) for c in CHAMPS_ENTITE}


def entites_triees(lignes) -> list[dict]:
    return [entite(e) for e in sorted(lignes, key=lambda e: (e.code or "").lower())]


def cible(contenu: dict, genre: str = ENTITE_CREATION) -> str:
    """Cible d'une confirmation : code de l'entite a creer (sensible a la casse, comme l'unicite a l'ecran), sinon
    l'identifiant technique de l'element vise."""
    if genre == ENTITE_MODIFICATION:
        return f"entites/{contenu.get('entite_id')}"
    if genre == JETON_REVOCATION:
        return f"jetons/{contenu.get('token_id')}"
    if genre == COMPTE_DESACTIVATION:
        return f"comptes/{contenu.get('account_id')}"
    return f"entites/code/{contenu.get('code') or ''}"


def portee_lisible(portee_globale: bool, entites: list[int]) -> str:
    return "globale" if portee_globale else ("entités " + ", ".join(str(e) for e in entites) if entites else "aucune")
