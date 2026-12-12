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

"""Mails de securite (lot L18) : cles "mails_securite.*"."""
TEXTES = {
    "mails_securite.reinitialisation.sujet": "[Kikan] Reset your password",
    "mails_securite.reinitialisation.corps": (
        "Hello,\n\nA password reset has been requested for your Kikan account.\n\n"
        "To choose a new password (link valid for {duree} minutes, single use):\n{lien}\n\n"
        "If you did not request this, ignore this message: your password remains unchanged.\n"
    ),
    "mails_securite.activation_portail.sujet": "[Kikan] Activate your employee portal",
    "mails_securite.activation_portail.corps": (
        "Hello,\n\n"
        "An account for your Kikan employee portal (My tickets and My equipment) has been created.\n"
        "Set your password using this link (valid for {heures} hours):\n{lien}\n\n"
        "If you were not expecting this message, ignore it."
    ),
    "mails_securite.jeton_adresse_refusee.sujet": "[Kikan] API token presented from an unauthorised address",
    "mails_securite.jeton_adresse_refusee.corps": "\n".join([
        'The API token "{nom}" (number {token_id}) was presented from an address not on its allowlist. It was refused.',
        "The secret presented was valid: the token may have been copied or stolen.",
        "Check the audit log (jeton_api_adresse_refusee) and, if this was not expected, revoke the token in "
        "Settings > Integrations.",
        "",
        "Next alert for this token: not before 24 hours. This email contains no employee data.",
    ]),
    "mails_securite.assistant_signalement.sujet": "[Kikan] Assistant action reported",
    "mails_securite.assistant_signalement.corps": "\n".join([
        'Account {username} declined an action proposed by the assistant "{jeton}", stating that they did not request it.',
        "Confirmation {numero}, operation {operation}. Nothing was written.",
        "Possible sign of a prompt injection in the assistant: check the audit log (confirmation_signalee) "
        "and, if needed, revoke the token in Settings > Integrations.",
        "",
        "This email contains no employee data.",
    ]),
    "mails_securite.test.sujet": "[Kikan] Test message",
    "mails_securite.test.corps": "Hello,\n\nThis message confirms that Kikan can send emails via {hote}:{port}.\n",
}
