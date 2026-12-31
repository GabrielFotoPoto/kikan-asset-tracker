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

"""Codes d'erreur des delegations et confirmations d'assistant (issue #539, lot L15)."""

CODES: dict[str, str] = {
    "Assistant introuvable": "assistant_introuvable",
    "Délégation introuvable": "delegation_introuvable",
    "Délégation absente, invalide ou terminée (en-tête X-Kikan-Delegation) : jeton assistant": "delegation_invalide",
    "Confirmation introuvable": "confirmation_introuvable",
    "Confirmation introuvable ou d'une autre conversation": "confirmation_introuvable",
    "Trop de demandes en attente de validation : attendez que la personne les traite ou les refuse": "confirmation_trop_en_attente",
    "Cette demande a déjà été traitée : rien de plus n'a été écrit": "confirmation_deja_traitee",
    "Cette demande a expiré : demandez à l'assistant de la préparer à nouveau": "confirmation_expiree",
    "Cette demande a été préparée dans une autre session : demandez à l'assistant de la préparer à nouveau": "confirmation_autre_session",
    "La conversation avec l'assistant est terminée : demandez-lui de préparer à nouveau la demande": "confirmation_delegation_terminee",
    "Le contenu a changé depuis son affichage : rien n'a été écrit, demandez à l'assistant de la préparer à nouveau": "confirmation_contenu_modifie",
    "Vous n'avez plus le droit de faire cette action : rien n'a été écrit": "confirmation_droit_retire",
    "Élément hors de votre périmètre : rien n'a été écrit": "confirmation_hors_perimetre",
    "La situation a changé depuis la préparation : rien n'a été écrit, demandez à l'assistant de la préparer à nouveau": "confirmation_situation_modifiee",
    "L'action a échoué (stockage ou serveur d'e-mails injoignable, par exemple) : vérifiez la configuration à l'écran": "confirmation_action_echouee",
    "Service CERT-FR injoignable : rien n'a été écrit, réessayez": "confirmation_certfr_injoignable",
    "Action réservée à la session du navigateur": "session_navigateur_requise",
    "Session invalide ou expirée": "session_invalide",
    "Session trop ancienne : reconnectez-vous": "session_trop_ancienne",
}
