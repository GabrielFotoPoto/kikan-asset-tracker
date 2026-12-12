# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Codes d'erreur des actions de connecteurs et d'import par confirmation (connecteurs_actions.py, issue #539, lot L16g)."""
import re

CODES: dict[str, str] = {
    "fichier : base64 invalide": "connecteur_fichier_base64_invalide",
    "fichier : vide": "connecteur_fichier_vide",
    "Type d'import inconnu (voir GET /v1/import/specs)": "import_type_inconnu_api",
    "Renseignez l'adresse du serveur GLPI à l'écran": "glpi_adresse_serveur_requise",
    "Configuration de l'annuaire LDAP incomplète : à compléter dans l'environnement": (
        "ldap_configuration_incomplete_env"
    ),
    "Configuration Microsoft 365 incomplète : à compléter dans l'environnement": (
        "sso_configuration_incomplete_env"
    ),
    "GLPI inactif, mal réglé ou injoignable : vérifiez le connecteur à l'écran": (
        "connecteur_glpi_injoignable"
    ),
    "Fichier refusé : format illisible ou colonnes obligatoires absentes (voir GET /v1/import/specs)": (
        "connecteur_fichier_refuse"
    ),
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Fichier trop volumineux par l'API \(maximum \d+ Mo\)$"), "import_fichier_trop_volumineux_api"),
)
