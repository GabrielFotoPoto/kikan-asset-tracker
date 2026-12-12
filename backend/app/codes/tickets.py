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

"""Codes d'erreur des tickets et anti-flood mail (issue #539, lot L17)."""

CODES: dict[str, str] = {
    "Trop de tickets créés par e-mail pour cet expéditeur : réessayez plus tard": "ticket_anti_flood_mail",
    "Impossible d'ajouter une pièce jointe sur un ticket fermé ou annulé": "ticket_clos_ajout_piece_jointe",
    "Impossible de supprimer une pièce jointe sur un ticket fermé ou annulé": "ticket_clos_suppression_piece_jointe",
    "La recherche de tickets se fait par POST /tickets/recherche : le terme ne doit pas figurer dans l'adresse": "ticket_recherche_post_requis",
    "Matériel introuvable": "materiel_introuvable",
    "Pièce jointe introuvable": "piece_jointe_introuvable",
    "Suspicion de sécurité invalide": "ticket_suspicion_invalide",
    "Ticket introuvable": "ticket_introuvable",
    "Aucun dossier de sécurité sur ce ticket": "ticket_dossier_securite_absent",
    "Canal invalide": "ticket_canal_invalide",
    "Ce code nature existe déjà": "ticket_nature_code_existant",
    "Ce matériel est actuellement affecté à un autre salarié. Cochez 'Autre matériel (hors affectation)' pour confirmer.": "ticket_materiel_autre_salarie",
    "Clôture ou annulation refusée : le signalement de sécurité doit être qualifié avant": "ticket_cloture_securite_non_qualifiee",
    "Clôture refusée : évaluez d'abord l'obligation de notification CNIL (oui ou non)": "ticket_cloture_cnil_non_evaluee",
    "Code nature invalide (snake_case, 2 à 40 caractères)": "ticket_nature_code_invalide",
    "Criticité invalide": "criticite_invalide",
    "Impossible de commenter un ticket fermé ou annulé": "ticket_clos_commentaire",
    "Impossible de modifier la sécurité d'un ticket fermé ou annulé": "ticket_clos_securite",
    "Impossible de modifier le dossier sécurité d'un ticket fermé ou annulé": "ticket_clos_dossier_securite",
    "Le compte assigné doit être un compte informatique actif": "ticket_assigne_informatique_requis",
    "Nature de ticket inconnue ou inactive": "ticket_nature_inconnue_ou_inactive",
    "Nature introuvable": "ticket_nature_introuvable",
    "Niveau de sécurité invalide": "ticket_securite_niveau_invalide",
    "Notes internes réservées à l'informatique": "ticket_notes_internes_informatique",
    "Remise introuvable": "remise_introuvable",
    "Rétrogradation refusée tant que la violation potentielle de données est cochée : décochez-la d'abord": "ticket_retrogradation_violation_active",
    "Salarié introuvable": "salarie_introuvable",
    "Sous-catégorie sécurité invalide": "ticket_securite_sous_categorie_invalide",
    "Statut invalide": "ticket_statut_invalide",
    "Statut notification CNIL invalide (a_evaluer, oui ou non)": "ticket_cnil_statut_invalide",
    "Un signalement de sécurité ne peut pas revenir à 'aucun' : classez-le 'sans_suite'": "ticket_securite_retour_aucun_interdit",
    "Un ticket fermé ou annulé ne peut plus être modifié": "ticket_clos_modification",
    "Une suspicion de sécurité n'est posée que par l'analyse d'un mail (canal email)": "ticket_suspicion_canal_email_requis",
    "Une violation potentielle de données ne peut être déclarée que sur un incident confirmé": "ticket_violation_incident_requis",
    "date_decouverte_violation est obligatoire quand une violation potentielle est cochée": "ticket_violation_date_obligatoire",
}
