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

"""Fiche salarie renvoyee par /users selon le role (RGPD, minimisation).

- Liste `GET /users` : informatique et rh recoivent les champs que leurs ecrans affichent
  (CHAMPS_LISTE : nom, matricule, entite, service, poste, statut, dates d'arrivee et de sortie) ; tout autre role
  (lecture) ne recoit que CHAMPS_LECTURE : ni service, ni poste, ni dates d'arrivee et de sortie.
  L'etat de premiere connexion (premiere_liaison) est reserve a l'informatique, si LDAP ou Microsoft 365 est actif.
  La derniere activite (date ou null) est reservee a l'informatique et aux RH, dans cette liste uniquement.
  L'e-mail, l'acronyme, le compteur de documents et les dates techniques ne partent en masse vers aucun navigateur :
  la liste ne les lit meme pas en base (colonnes_liste_salarie).
- Fiche `GET /users/{id}` : complete pour les roles qui ecrivent la fiche (informatique et rh, dans leur perimetre :
  le formulaire de modification en a besoin) ; reduite a CHAMPS_LECTURE pour tout autre role.

Refus par defaut : un role qui n'est ni informatique ni rh recoit la vue la plus courte.
Un champ retire est ABSENT de la reponse (ni vide ni null). Point de passage unique des lectures de fiche de /users.
"""
from datetime import date, datetime
from typing import Optional

from .models import Account, EmployeeStatus, Role, User, UserBase
from .premiere_liaison import PremiereLiaisonLue

CHAMPS_LISTE = ("id", "matricule", "nom", "prenom", "entite_id", "service", "code_poste", "statut", "date_arrivee",
                "date_sortie")
# Role lecture : de quoi reconnaitre un salarie et son statut, sans son service, son poste ni ses dates (arrivee, sortie).
CHAMPS_LECTURE = ("id", "matricule", "nom", "prenom", "entite_id", "statut")
# Listes "Departs a suivre" de GET /accueil : champs affiches par le tableau de bord et son panneau de detail uniquement.
CHAMPS_ACCUEIL_LECTURE = ("id", "nom", "prenom", "matricule", "statut")
CHAMPS_ACCUEIL_DETAIL = (*CHAMPS_ACCUEIL_LECTURE, "date_sortie")
# Tuples : `in` compare par egalite, le role peut arriver en str ou en Role.
ROLES_LISTE_DETAILLEE = (Role.informatique, Role.rh)
ROLES_FICHE_COMPLETE = (Role.informatique, Role.rh)
ROLES_DERNIERE_ACTIVITE = (Role.informatique, Role.rh)


class UserLu(UserBase):
    """Fiche telle que renvoyee a l'interface : seuls les champs fournis sont serialises (exclude_unset)."""

    id: int
    code_poste: Optional[str] = None
    compteur_documents: Optional[int] = None
    cree_le: Optional[datetime] = None
    maj_le: Optional[datetime] = None


class UserListeLu(UserLu):
    derniere_activite: date | None = None
    premiere_liaison: PremiereLiaisonLue | None = None


def _lu(champs: dict) -> UserLu:
    # Une lecture ne repasse pas les controles de saisie (_longueurs, _acronyme) : une valeur historique hors des bornes
    # actuelles (anterieure a la borne, ou ecrite hors API) reste lisible au lieu de faire echouer la liste (500).
    # Chaque champ transmis est marque fourni : un e-mail ou un acronyme vide part en null, il n'est pas omis.
    return UserLu.model_construct(_fields_set=set(champs), **champs)


def _restreinte(user: User, cles: tuple[str, ...]) -> UserLu:
    champs = user.model_dump()
    return _lu({k: champs[k] for k in cles})


def _minimale(user: User) -> UserLu:
    return _restreinte(user, CHAMPS_LECTURE)


def _complete(user: User) -> UserLu:
    return _lu(user.model_dump())


def colonnes_liste_salarie(role) -> tuple[str, ...]:
    return CHAMPS_LISTE if role in ROLES_LISTE_DETAILLEE else CHAMPS_LECTURE


def salaries_listes(lignes, account: Account, dates: dict[int, date] | None = None,
                    liaisons: dict[int, PremiereLiaisonLue] | None = None) -> list[UserListeLu]:
    """Lignes de la liste : memes colonnes que celles lues en base, filtrees ici aussi selon le role."""
    role = account.role
    colonnes = colonnes_liste_salarie(role)
    resultat = []
    for ligne in lignes:
        champs = {k: getattr(ligne, k) for k in colonnes}
        if role in ROLES_DERNIERE_ACTIVITE:
            champs["derniere_activite"] = dates.get(ligne.id) if dates else None
        if role == Role.informatique and liaisons is not None and ligne.id in liaisons:
            champs["premiere_liaison"] = liaisons[ligne.id]
        resultat.append(UserListeLu.model_construct(_fields_set=set(champs), **champs))
    return resultat


def salarie_lu(user: User, account: Account) -> UserLu:
    return _complete(user) if account.role in ROLES_FICHE_COMPLETE else _minimale(user)


def salarie_depart_accueil(user: User, role) -> dict:
    """Projection minimale d'un salarie pour les listes "Departs a suivre" de GET /accueil.

    Refus par defaut : tout role autre qu'informatique et rh recoit CHAMPS_ACCUEIL_LECTURE (sans date_sortie).
    """
    cles = CHAMPS_ACCUEIL_DETAIL if role in ROLES_FICHE_COMPLETE else CHAMPS_ACCUEIL_LECTURE
    champs = user.model_dump()
    out = {k: champs[k] for k in cles}
    if "date_sortie" in out and out["date_sortie"] is not None:
        out["date_sortie"] = out["date_sortie"].isoformat()
    if isinstance(out.get("statut"), EmployeeStatus):
        out["statut"] = out["statut"].value
    return out
