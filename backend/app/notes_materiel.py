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

La liste ne lit en base que les colonnes qu'elle renvoie au role (colonnes_liste_actif).
"""
from datetime import datetime
from typing import Optional

from .models import Account, Asset, AssetBase, Role

ROLES_LECTEURS_NOTES = (Role.informatique,)  # tuple : `in` compare par egalite, le role peut arriver en str ou en Role
# Liste GET /assets : colonnes nommees une a une (refus par defaut, une colonne nouvelle ne part pas sans decision), sans
# cree_le ni maj_le qu'aucun ecran ne lit. Le formulaire de modification reprend cette ligne : toute colonne saisie doit y
# figurer, sinon l'enregistrement l'effacerait.
CHAMPS_LISTE_ACTIF = ("id", "identifiant_interne", "type", "marque", "modele", "numero_serie", "date_achat", "fin_garantie",
                      "echeance_renouvellement", "statut", "source", "id_externe", "entite_id")


class AssetLu(AssetBase):
    """Materiel tel que renvoye a l'interface : seuls les champs fournis sont serialises (exclude_unset)."""

    id: int
    cree_le: Optional[datetime] = None
    maj_le: Optional[datetime] = None
    notes: Optional[str] = None
    preparation_active: Optional[dict] = None


def voit_notes(account: Account) -> bool:
    return account.role in ROLES_LECTEURS_NOTES


def colonnes_liste_actif(role) -> tuple[str, ...]:
    return (*CHAMPS_LISTE_ACTIF, "notes") if role in ROLES_LECTEURS_NOTES else CHAMPS_LISTE_ACTIF


def _lu(champs: dict) -> AssetLu:
    # Une lecture ne repasse pas les bornes d'ecriture (_longueurs) : une valeur historique plus longue que la limite
    # actuelle (anterieure a la borne, ou ecrite hors API) doit rester lisible au lieu de faire echouer la liste (500).
    return AssetLu.model_construct(_fields_set=set(champs), **champs)


def actif_lu(asset: Asset, account: Account) -> AssetLu:
    champs = asset.model_dump()
    if not voit_notes(account):
        del champs["notes"]
    return _lu(champs)


def actifs_listes(lignes, account: Account) -> list[AssetLu]:
    """Lignes de la liste : memes colonnes que celles lues en base, filtrees ici aussi selon le role."""
    champs = colonnes_liste_actif(account.role)
    return [_lu({k: getattr(ligne, k) for k in champs}) for ligne in lignes]


def actifs_lus(assets: list[Asset], account: Account) -> list[AssetLu]:
    return [actif_lu(a, account) for a in assets]
