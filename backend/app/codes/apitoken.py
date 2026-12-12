# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Codes d'erreur des jetons d'API (issue #539, lot L15).

Note : les routes /v1 ne recoivent jamais le champ code dans leur reponse JSON
(filtre par le gestionnaire d'exceptions dans app/main.py).
"""

CODES: dict[str, str] = {
    "Droit insuffisant pour ce jeton": "jeton_droit_insuffisant",
    "Trop de requêtes : réessayez dans une minute": "jeton_trop_de_requetes",
    "Jeton d'API requis": "jeton_api_requis",
    "Jeton d'API invalide, révoqué ou expiré": "jeton_api_invalide",
    (
        "confirmation_requise : un jeton assistant n'écrit jamais directement ; simuler une écriture unitaire "
        "confirmable (fiches, besoins, départs, remises, accès applicatifs, échéances ou paramétrage) avec ?dry_run=true, "
        "puis la personne valide dans Kikan"
    ): "confirmation_requise",
}
