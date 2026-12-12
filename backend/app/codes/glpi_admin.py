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

"""Codes d'erreur du connecteur GLPI (issue #539, lot L17)."""

CODES: dict[str, str] = {
    "Adresse invalide : http(s)://serveur attendu": "glpi_adresse_invalide",
    "Correspondance de champ invalide": "glpi_correspondance_champ_invalide",
    "Entité Kikan inconnue": "glpi_entite_kikan_inconnue",
    "HTTPS est exige en production (les jetons ne doivent pas circuler en clair)": "glpi_https_exige_production",
    "L'adresse du serveur GLPI est requise pour activer le connecteur": "glpi_adresse_requise_activation",
    "L'adresse ne doit contenir ni identifiants ni paramètres": "glpi_adresse_identifiants_parametres_interdits",
    "Le connecteur GLPI n'est pas activé (Paramétrage, Intégrations)": "glpi_connecteur_desactive",
    "Nom de type invalide": "glpi_nom_type_invalide",
    "Renseignez l'adresse du serveur GLPI": "glpi_adresse_requise",
    "Rien n'est sélectionné": "glpi_aucune_selection",
    "Un type ne peut pas être à la fois ordinateur et téléphone": "glpi_type_ordinateur_et_telephone",
    # Lot L16h5 (#539) : constante de depot_verrou.py, revelee par la resolution AST de L16b2.
    "Une synchronisation GLPI est déjà en cours : réessayez dans quelques instants": "glpi_synchro_en_cours",
}
