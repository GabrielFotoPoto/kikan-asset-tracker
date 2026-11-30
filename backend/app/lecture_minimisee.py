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
# Statistiques par service : un service de moins de SEUIL_SERVICE salaries est regroupe dans AUTRES_SERVICES, pour qu'une
# personne ne soit pas reconnaissable a travers un comptage.
SEUIL_SERVICE = 5
AUTRES_SERVICES = "Autres services (moins de 5 salariés)"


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
    """Repartition du materiel affecte par service, ou les services de moins de `seuil` salaries detenteurs sont regroupes
    dans une seule ligne AUTRES_SERVICES (placee en dernier). Ordre : nombre de materiels decroissant, puis nom.

    Le seuil porte sur les salaries detenteurs comptes dans la statistique, pas sur l'effectif theorique du service : c'est
    ce nombre qui rend une personne reconnaissable a travers un comptage."""
    gardes = {s: n for s, n in materiels.items() if len(detenteurs.get(s, ())) >= seuil}
    autres = sum(n for s, n in materiels.items() if s not in gardes)
    lignes = [{"service": s, "count": n} for s, n in sorted(gardes.items(), key=lambda x: (-x[1], x[0]))]
    if autres:
        lignes.append({"service": AUTRES_SERVICES, "count": autres})
    return lignes
