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

"""Codes d'erreur de la messagerie / administration mail (issue #539, lot L17)."""

CODES: dict[str, str] = {
    "Activez et configurez les e-mails d'abord": "mail_non_configure",
    "Adresse d'expéditeur invalide": "mail_expediteur_invalide",
    "Adresse de liste invalide": "mail_liste_invalide",
    "Les réglages de messagerie ont été modifiés entre-temps : réessayez.": "mail_reglages_conflit_modification",
    "Le serveur et l'expéditeur sont requis pour activer les e-mails": "mail_serveur_expediteur_requis",
    "Nom de serveur invalide": "mail_serveur_invalide",
    "Renseignez l'e-mail de votre compte (page Comptes) ou l'adresse de liste": "mail_destinataire_test_requis",
    "Un autre cycle est en cours": "mail_cycle_deja_en_cours",
}
