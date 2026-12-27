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

"""Codes d'erreur du socle commun (issue #539, lot L14).

Chaque code est stable, en snake_case ASCII, sans valeur saisie ni identifiant.
Les refus neutres (404 route inconnue / portail / require_roles_or_404) et les 403
generiques partagent un code neutre qui ne revele jamais l'existence d'une ressource.
"""
from ..appsettings import BAISSE_CONSERVATION_CONFIRMATION
from ..charte import MESSAGE_SATURATION
from ..conflit_concurrence import CODE, MESSAGE

CODES: dict[str, str] = {
    "Not Found": "introuvable",
    "Authentification requise": "authentification_requise",
    "Droits insuffisants": "droits_insuffisants",
    "Droits insuffisants pour cette action": "droits_insuffisants",
    "Service momentanément surchargé : réessayez dans quelques secondes": "service_surcharge",
    MESSAGE_SATURATION: "service_sature",
    "Export impossible à tracer : aucun fichier n'a été remis, réessayez dans quelques instants": "export_non_trace",
    "Journal d'audit occupé : rien n'a été enregistré, réessayez dans quelques instants": "journal_occupe",
    "Journal d'audit occupé : la donnée n'a pas été rendue, réessayez dans quelques instants": "lecture_non_tracee",
    "PDF trop long à produire : aucun fichier n'a été remis. Choisissez Excel ou CSV, ou filtrez par entité": "export_pdf_trop_long",
    MESSAGE: CODE,
    BAISSE_CONSERVATION_CONFIRMATION: "baisse_conservation_confirmation_requise",
    "Cette valeur est déjà utilisée (un autre enregistrement vient de la prendre)": "valeur_deja_utilisee",
    # Lot L16h5 (#539) : netguard.probleme_hote (GLPI, e-mails, LDAP, SSO, webhooks, stockage), resultat d'une
    # fonction donc non resolu par l'AST, mais message fixe (jamais l'adresse saisie) aux administrateurs.
    "Adresse de serveur non autorisée": "serveur_adresse_non_autorisee",
    "Écriture du nom de serveur non autorisée": "serveur_nom_ecriture_refusee",
    "Adresse de serveur non autorisée (le nom pointe vers une adresse réservée)": "serveur_adresse_non_autorisee_dns",
}
