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

- Liste `GET /users` : l'informatique recoit la fiche complete ; les autres roles ne recoivent que les champs que leurs
  ecrans affichent (CHAMPS_LISTE : nom, matricule, entite, service, poste, statut, dates d'arrivee et de sortie).
  L'e-mail, l'acronyme, le compteur de documents et les dates techniques ne partent plus en masse vers le navigateur.
- Fiche `GET /users/{id}` : complete pour les roles qui ecrivent la fiche (informatique et rh, dans leur perimetre :
  le formulaire de modification en a besoin) ; reduite aux memes champs que la liste pour le role lecture.

Un champ retire est ABSENT de la reponse (ni vide ni null). Point de passage unique des lectures de fiche de /users.
"""
from datetime import datetime
from typing import Optional

from .models import Account, Role, User, UserBase

CHAMPS_LISTE = ("id", "matricule", "nom", "prenom", "entite_id", "service", "code_poste", "statut", "date_arrivee",
                "date_sortie")
# Tuples : `in` compare par egalite, le role peut arriver en str ou en Role.
ROLES_LISTE_COMPLETE = (Role.informatique,)
ROLES_FICHE_COMPLETE = (Role.informatique, Role.rh)


class UserLu(UserBase):
    """Fiche telle que renvoyee a l'interface : seuls les champs fournis sont serialises (exclude_unset)."""

    id: int
    code_poste: Optional[str] = None
    compteur_documents: Optional[int] = None
    cree_le: Optional[datetime] = None
    maj_le: Optional[datetime] = None


def _lu(champs: dict) -> UserLu:
    # Une lecture ne repasse pas les controles de saisie (_longueurs, _acronyme) : une valeur historique hors des bornes
    # actuelles (anterieure a la borne, ou ecrite hors API) reste lisible au lieu de faire echouer la liste (500).
    # Chaque champ transmis est marque fourni : un e-mail ou un acronyme vide part en null, il n'est pas omis.
    return UserLu.model_construct(_fields_set=set(champs), **champs)


def _reduite(user: User) -> UserLu:
    champs = user.model_dump()
    return _lu({k: champs[k] for k in CHAMPS_LISTE})


def _complete(user: User) -> UserLu:
    return _lu(user.model_dump())


def salaries_listes(users: list[User], account: Account) -> list[UserLu]:
    vue = _complete if account.role in ROLES_LISTE_COMPLETE else _reduite
    return [vue(u) for u in users]


def salarie_lu(user: User, account: Account) -> UserLu:
    return _complete(user) if account.role in ROLES_FICHE_COMPLETE else _reduite(user)
