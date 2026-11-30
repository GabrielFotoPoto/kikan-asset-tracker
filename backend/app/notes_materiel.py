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

"""Notes libres d'un materiel : lues seulement par le role qui gere le parc (RGPD, minimisation).

Une note libre peut contenir n'importe quoi (nom d'un salarie, incident, etat de sante d'un poste) : seul le role
informatique, qui ecrit le materiel, la recoit. Pour les autres roles, le champ est absent de la reponse (ni valeur
vide ni null) : la reponse ne revele pas qu'une note existe. Point de passage unique pour toute lecture interne d'un
materiel complet (liste, fiche, materiel detenu par un salarie).
"""
from datetime import datetime
from typing import Optional

from .models import Account, Asset, AssetBase, Role

ROLES_LECTEURS_NOTES = (Role.informatique,)  # tuple : `in` compare par egalite, le role peut arriver en str ou en Role


class AssetLu(AssetBase):
    """Materiel tel que renvoye a l'interface. `notes` n'est serialise que s'il a ete fourni (exclude_unset)."""

    id: int
    cree_le: datetime
    maj_le: datetime
    notes: Optional[str] = None


def voit_notes(account: Account) -> bool:
    return account.role in ROLES_LECTEURS_NOTES


def actif_lu(asset: Asset, account: Account) -> AssetLu:
    champs = asset.model_dump()
    if not voit_notes(account):
        del champs["notes"]
    # Une lecture ne repasse pas les bornes d'ecriture (_longueurs) : une valeur historique plus longue que la limite
    # actuelle (anterieure a la borne, ou ecrite hors API) doit rester lisible au lieu de faire echouer la liste (500).
    return AssetLu.model_construct(_fields_set=set(champs), **champs)


def actifs_lus(assets: list[Asset], account: Account) -> list[AssetLu]:
    return [actif_lu(a, account) for a in assets]
