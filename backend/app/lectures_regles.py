# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (ChatGPT, OpenAI).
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

"""Droits des nouvelles lectures /v1 et projection des statistiques du parc."""
DROITS_COMMUNS = frozenset({
    "fiche_materiel_lecture", "retours_stock_lecture", "stats_parc_lecture",
    "detentions_lecture", "recherche_lecture", "previsions_lecture",
})
DROITS_INFORMATIQUE = frozenset({
    "renouvellements_lecture", "pieces_jointes_tickets_lecture",
    "compteurs_tickets_lecture", "stats_tickets_lecture",
})
DROITS_LECTURES = DROITS_COMMUNS | DROITS_INFORMATIQUE
RECHERCHE_V1 = "/v1/recherche"
TICKET_SENSIBLE = ("signale", "incident")


def statistiques_parc(resultat: dict, role: str, *, avec_service: bool) -> dict:
    """Conserve les agrégats, avec les restrictions de chaque profil."""
    sortie = {
        **resultat,
        "renouvellements_12m": {"count": resultat["renouvellements_12m"]["count"]},
        "renouvellements": {cle: resultat["renouvellements"][cle] for cle in ("du", "au", "count")},
    }
    if role == "rh":
        sortie["besoins_a_traiter"] = None
    if not avec_service:
        sortie.pop("par_service", None)
        sortie.pop("par_service_masque", None)
    return sortie
