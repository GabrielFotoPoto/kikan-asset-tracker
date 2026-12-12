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
    "mails_securite.reinitialisation.sujet": "[Kikan] Réinitialisation de votre mot de passe",
    "mails_securite.reinitialisation.corps": (
        "Bonjour,\n\nUne réinitialisation du mot de passe de votre compte Kikan a été demandée.\n\n"
        "Pour choisir un nouveau mot de passe (lien valable {duree} minutes, usage unique) :\n{lien}\n\n"
        "Si vous n'êtes pas à l'origine de cette demande, ignorez ce message : votre mot de passe reste inchangé.\n"
    ),
    "mails_securite.activation_portail.sujet": "[Kikan] Activation de votre espace salarié",
    "mails_securite.activation_portail.corps": (
        "Bonjour,\n\n"
        "Un compte d'accès à votre espace salarié Kikan (Mes tickets et Mon matériel) vient d'être créé.\n"
        "Définissez votre mot de passe via ce lien (valable {heures} heures) :\n{lien}\n\n"
        "Si vous n'attendiez pas ce message, ignorez-le."
    ),
    "mails_securite.jeton_adresse_refusee.sujet": "[Kikan] Jeton d'API présenté depuis une adresse non autorisée",
    "mails_securite.jeton_adresse_refusee.corps": "\n".join([
        'Le jeton d\'API "{nom}" (numéro {token_id}) a été présenté depuis une adresse hors de sa liste. Il a été refusé.',
        "Le secret présenté était le bon : le jeton a peut-être été copié ou volé.",
        "Vérifier le journal d'audit (jeton_api_adresse_refusee) et, si ce n'est pas attendu, révoquer le jeton dans "
        "Paramétrage > Intégrations.",
        "",
        "Prochaine alerte pour ce jeton : pas avant 24 h. Cet e-mail ne contient aucune donnée de salarié.",
    ]),
    "mails_securite.assistant_signalement.sujet": "[Kikan] Action d'assistant signalée",
    "mails_securite.assistant_signalement.corps": "\n".join([
        'Le compte {username} a refusé une action proposée par l\'assistant "{jeton}" en indiquant ne pas l\'avoir demandée.',
        "Confirmation {numero}, opération {operation}. Rien n'a été écrit.",
        "Signe possible d'une consigne injectée dans l'assistant : vérifier le journal d'audit (confirmation_signalee) "
        "et, si besoin, révoquer le jeton dans Paramétrage > Intégrations.",
        "",
        "Cet e-mail ne contient aucune donnée de salarié.",
    ]),
    "mails_securite.test.sujet": "[Kikan] Message de test",
    "mails_securite.test.corps": "Bonjour,\n\nCe message confirme que Kikan peut envoyer des e-mails via {hote}:{port}.\n",
}
