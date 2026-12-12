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

"""Codes d'erreur du routeur SSO Microsoft 365 (issue #539, lot L15)."""

CODES: dict[str, str] = {
    "Connexion Microsoft 365 non activée": "sso_non_active",
    "Trop de tentatives, réessayez plus tard": "trop_de_tentatives",
    "Ticket invalide ou expiré": "sso_ticket_invalide",
    "Mode de connexion locale inconnu": "sso_mode_local_inconnu",
    "Date d'expiration invalide (AAAA-MM-JJ)": "date_expiration_invalide",
    "Nom de rôle invalide": "nom_role_invalide",
    "Mode secours impossible : aucun compte local de secours actif": "sso_aucun_compte_secours",
}
