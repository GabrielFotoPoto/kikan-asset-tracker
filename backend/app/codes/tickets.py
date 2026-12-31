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

"""Codes d'erreur des tickets et anti-flood mail (issue #539, lots L17 et L16e)."""
import re

CODES: dict[str, str] = {
    "Trop de tickets créés par e-mail pour cet expéditeur : réessayez plus tard": "ticket_anti_flood_mail",
    "Impossible d'ajouter une pièce jointe sur un ticket fermé ou annulé": "ticket_clos_ajout_piece_jointe",
    "Impossible de supprimer une pièce jointe sur un ticket fermé ou annulé": "ticket_clos_suppression_piece_jointe",
    "La recherche de tickets se fait par POST /tickets/recherche : le terme ne doit pas figurer dans l'adresse": "ticket_recherche_post_requis",
    "Matériel introuvable": "materiel_introuvable",
    "Pièce jointe introuvable": "piece_jointe_introuvable",
    "Suspicion de sécurité invalide": "ticket_suspicion_invalide",
    "Ticket introuvable": "ticket_introuvable",
    "Le ticket a changé entre-temps": "ticket_change_entre_temps",
    "Aucun champ valable dans la proposition": "ticket_proposition_aucune_valeur",
    "Une réponse indisponible ne porte aucun champ": "ticket_proposition_indisponible_seul",
    "Aucune valeur proposée à appliquer pour ce champ": "ticket_proposition_champ_non_propose",
    "Cette nature ne peut pas être appliquée depuis une proposition": "ticket_proposition_nature_interdite",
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
    "Une nature ne peut pas cumuler signalement de sécurité et suivi de correctif": "ticket_nature_cumul_interdit",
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
    "La qualification et l'instruction sécurité d'un ticket exigent une validation humaine par un compte "
    "informatique (jeton assistant sous délégation)": "droits_insuffisants",
    "Aucun champ à modifier": "aucun_champ_a_modifier",
    "Aucun suivi de correctif sur ce ticket": "ticket_correctif_absent",
    "Aucune référence CERT-FR sur ce ticket": "ticket_correctif_reference_absente",
    "L'import des avis CERT-FR est désactivé": "certfr_import_desactive",
    "Produits suivis : 50 mots au plus, de 2 à 60 caractères chacun, sans virgule": "veille_mots_refuses",
    "Durées de la veille CERT-FR refusées : lecture de 1 à 24 heures, signalement de 24 à 168 heures et supérieur à l'intervalle de lecture, conservation de 30 à 365 jours": "veille_durees_refusees",
    "Plafond de fiches CERT-FR refusé : entre 0 (désactivé) et 50 par cycle.": "veille_fiches_refusees",
    "Une baisse de la conservation des avis CERT-FR traités se fait à l'écran (Paramétrage > Support)": "veille_conservation_baisse_ecran",
    "L'avis a changé depuis l'aperçu : relancez « Actualiser »": "certfr_avis_modifie",
    "Référence CERT-FR invalide : CERTFR-AAAA-AVI-NNNN, CERTFR-AAAA-ALE-NNN ou lien de l'avis. Si un lien est refusé, collez la référence seule.": "certfr_reference_invalide",
    "Trop d'appels au CERT-FR : réessayez dans une heure": "certfr_trop_d_appels",
    "Aucune nature de ticket active avec suivi de correctif": "ticket_correctif_nature_absente",
    "Adresse du CERT-FR invalide : nom de domaine public seul, sans http, port, chemin ni identifiant": "certfr_adresse_invalide",
    "Aucun avis lu à cette adresse : vérifiez que c'est bien celle du CERT-FR": "certfr_essai_introuvable",
    "Adresse injoignable depuis le serveur Kikan : vérifiez le nom et l'accès à Internet": "certfr_essai_injoignable",
    "L'adresse du CERT-FR a peut-être changé : ce serveur renvoie vers un autre hôte": "certfr_essai_redirection",
    "La réponse de cette adresse n'a pas le format du CERT-FR": "certfr_essai_format",
    "Adresse refusée : ce nom pointe vers une adresse interne ou réservée": "certfr_essai_adresse_refusee",
    "Lien invalide : adresse https sans identifiants ni espace, 500 caractères au plus": "ticket_correctif_lien_invalide",
    "Non concerné : indiquez le motif dans l'analyse d'applicabilité": "ticket_correctif_motif_requis",
    "Caractère nul refusé": "caractere_nul_refuse",
    "Ticket sécurité réservé à l'interface informatique": "ticket_securite_reserve",
    "Nature sécurité réservée à l'interface informatique": "nature_securite_reservee",
    "date_decouverte_violation est obligatoire quand une violation potentielle est cochée": "ticket_violation_date_obligatoire",
}

# Messages dynamiques de tickets.py (lot L16e) : champs, bornes et statuts n'entrent jamais dans le code.
# Regex lineaires (classes de caracteres bornees, aucun quantificateur imbrique).
MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^[a-z_]+ obligatoire$"), "champ_obligatoire"),
    (re.compile(r"^[a-z_]+ trop long \(max \d+ caractères\)$"), "champ_trop_long"),
    (re.compile(r"^[a-z_]+ doit être un entier$"), "champ_entier_requis"),
    (
        re.compile(r"^Délai court de correctif hors bornes \(\d+ à \d+ jours\)$"),
        "ticket_correctif_delai_court_hors_bornes",
    ),
    (
        re.compile(r"^Délai long de correctif hors bornes \(du délai court \d+ à \d+ jours\)$"),
        "ticket_correctif_delai_long_hors_bornes",
    ),
    (
        re.compile(r"^Marge d'alerte hors bornes \(0 à \d+ jours, strictement inférieure au délai court\)$"),
        "ticket_correctif_alerte_hors_bornes",
    ),
    (
        re.compile(
            r"^Fenêtre de regroupement de campagne hors bornes \(0 pour désactiver, ou \d+ à \d+ h\)$"
        ),
        "ticket_campagne_fenetre_hors_bornes",
    ),
    (
        re.compile(r"^Seuil de regroupement de campagne hors bornes \(\d+ à \d+ mails\)$"),
        "ticket_campagne_seuil_hors_bornes",
    ),
    (re.compile(r"^Délai de clôture auto hors bornes \(0 à \d+ jours\)$"), "ticket_cloture_auto_hors_bornes"),
    (re.compile(r"^Délai cible '[a-z_]+' hors bornes \(1 à \d+ h\)$"), "ticket_delai_cible_hors_bornes"),
    (re.compile(r"^Taille max PJ hors bornes \(\d+ à \d+ Mio\)$"), "ticket_pj_taille_max_hors_bornes"),
    (re.compile(r"^Plafond global PJ hors bornes \(\d+ à \d+ Mio\)$"), "ticket_pj_plafond_global_hors_bornes"),
    (re.compile(r"^Nombre max de pièces jointes par ticket hors bornes \(\d+ à \d+\)$"),
     "ticket_pj_max_par_ticket_hors_bornes"),
    (re.compile(r"^Transition interdite : [a-z_]+ -> [a-z_]+$"), "ticket_transition_interdite"),
    (re.compile(r"^Transition sécurité interdite : [a-z_]+ -> [a-z_]+$"), "ticket_securite_transition_interdite"),
)
