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

"""Erreurs 422 des recherches : nom du champ fautif, jamais sa valeur.

La vie privee domine : une recherche porte un terme nominatif. L'erreur 422 ne doit donc jamais
renseigner la valeur envoyee, ni un nom de champ choisi par le client (les modeles refusent les
champs inconnus : le nom vient alors du client et peut etre une donnee personnelle).

Regle : le nom du champ est renvoye seulement s'il fait partie des champs declares du modele de
la route ; sinon la reponse reste generique (`loc: [\"body\"]`).
"""
from pydantic import BaseModel

from . import lectures_api
from .audit_revues_regles import RECHERCHE_LIGNES_V1
from .lectures_regles import RECHERCHE_V1
from .routers.revues import RechercheLignesIn

RECHERCHE_V1_MODEL = lectures_api.RechercheV1In

# Champ inconnu : le nom vient du client, il ne doit jamais etre renvoye.
TYPE_CHAMP_INCONNU = "extra_forbidden"


def _modele(route: str) -> type[BaseModel] | None:
    """Modele de corps attendu par la route de recherche ; None si la route n'en a pas."""
    if route == RECHERCHE_V1:
        return RECHERCHE_V1_MODEL
    if route == RECHERCHE_LIGNES_V1:
        return RechercheLignesIn
    return None


def champ_fautif(route: str, erreurs) -> str | None:
    """Nom du champ a corriger pour la route de recherche, ou None.

    None si le nom ne peut pas etre rendu sans risque : champ inconnu choisi par le client,
    plusieurs erreurs, ou route sans modele de recherche.
    """
    modele = _modele(route)
    if modele is None or len(erreurs) != 1:
        return None
    erreur = erreurs[0]
    if erreur.get("type") == TYPE_CHAMP_INCONNU:
        return None
    champs = set(modele.model_fields)
    # Seul un champ directement declare est designe : un sous-champ imbrique (loc plus long)
    # ne l'est pas, son nom peut venir du client.
    loc = tuple(erreur.get("loc", ()))
    if len(loc) != 2 or loc[0] != "body" or loc[1] not in champs:
        return None
    return loc[1]


def detail_recherche(route: str, erreurs) -> list[dict]:
    """Detail de la reponse 422 d'une recherche : champ fautif designe, ou message generique."""
    champ = champ_fautif(route, erreurs)
    if champ is None:
        return [{"loc": ["body"], "msg": "Recherche invalide", "type": "value_error"}]
    return [{"loc": ["body", champ], "msg": "Recherche invalide", "type": "value_error"}]
