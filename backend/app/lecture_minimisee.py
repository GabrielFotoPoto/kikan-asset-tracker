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

"""Role lecture minimise (RGPD) : le service, le poste et les dates d'arrivee et de sortie d'un salarie ne partent qu'aux
roles qui en ont besoin (informatique, rh). Point unique de la regle pour les routes autres que /users (qui passent par
app/vue_salarie.py) : parcours de depart et d'arrivee, besoins, rapports, revue des acces, recapitulatifs de remise,
statistiques par service.

Refus par defaut : tout role autre que informatique et rh (lecture, ou un role ajoute plus tard) recoit la vue reduite.
Un champ retire est ABSENT de la reponse (ni vide ni null).
"""
from fastapi import HTTPException

from .models import Role

# Tuple : `in` compare par egalite, le role peut arriver en str ou en Role.
ROLES_DETAILLES = (Role.informatique, Role.rh)
# Statistiques par service : aucune ligne publiee pour lecture ne compte moins de SEUIL_SERVICE salaries detenteurs, pour
# qu'une personne ne soit pas reconnaissable a travers un comptage. Les petits services sont regroupes dans AUTRES_SERVICES.
SEUIL_SERVICE = 5
AUTRES_SERVICES = "Autres services (regroupés)"


def voit_service_et_dates(role) -> bool:
    return role in ROLES_DETAILLES


def refuser_sans_detail(role, message: str) -> None:
    """404 pour un role qui ne voit pas le service ni les dates : la page n'existe pas pour lui (aucun lien n'y mene).
    `message` est celui de la route pour une ressource inexistante : la reponse ne revele pas si la ressource existe."""
    if not voit_service_et_dates(role):
        raise HTTPException(404, message)


def sans_champs(donnees: dict, *champs: str) -> dict:
    """Copie de `donnees` sans les champs nommes (absents, pas vides)."""
    return {k: v for k, v in donnees.items() if k not in champs}


def regrouper_petits_services(materiels: dict[str, int], detenteurs: dict[str, set], seuil: int = SEUIL_SERVICE) -> list[dict]:
    """Repartition du materiel affecte par service ou chaque ligne publiee compte au moins `seuil` salaries detenteurs.

    Les services de moins de `seuil` detenteurs vont dans une ligne AUTRES_SERVICES (placee en dernier). Si ce regroupement
    compte lui-meme moins de `seuil` detenteurs, le plus petit service garde le rejoint, et ainsi de suite : la ligne
    AUTRES_SERVICES ne revele donc jamais un petit service seul. La somme des lignes reste le total du materiel affecte :
    aucune ligne masquee ne se deduit par soustraction. Moins de `seuil` detenteurs en tout : aucune ligne.

    Le seuil porte sur les salaries detenteurs comptes dans la statistique (des ensembles disjoints : un salarie a un seul
    service), pas sur l'effectif theorique du service."""
    def nb(service: str) -> int:
        return len(detenteurs.get(service, ()))

    gardes = sorted((s for s in materiels if nb(s) >= seuil), key=lambda s: (nb(s), materiels[s], s))
    regroupes = [s for s in materiels if nb(s) < seuil]
    while regroupes and sum(nb(s) for s in regroupes) < seuil and gardes:
        regroupes.append(gardes.pop(0))
    if regroupes and sum(nb(s) for s in regroupes) < seuil:
        return []
    lignes = [{"service": s, "count": materiels[s]} for s in sorted(gardes, key=lambda s: (-materiels[s], s))]
    if regroupes:
        lignes.append({"service": AUTRES_SERVICES, "count": sum(materiels[s] for s in regroupes)})
    return lignes
