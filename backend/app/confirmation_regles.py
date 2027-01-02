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

"""Regles de la confirmation prouvee cote serveur (lot 0c-1) : fonctions pures, sans base de donnees.

Un jeton "assistant" (confirmation_requise) agit pour une personne connectee qui lui a confie la conversation (delegation).
Il ne fait que proposer : sa simulation enregistre une confirmation, et c'est le clic de cette personne, dans Kikan, qui
ecrit. Ce module decide sans effet de bord : droits effectifs, empreinte du contenu, recapitulatif, verdict du clic.
Teste par backend/tests/test_confirmation_regles.py ; le parcours complet est dans tests/confirmation_check.py.
"""
import hashlib
import json
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime

from . import resultats
from .accents import replier
from .docname import jour_local
from . import audit_revues_regles, connecteurs_regles, exploitation_regles, lectures_regles
from . import exploitation_actions_regles as exploitation
from . import connecteurs_actions_regles as connecteurs
from . import revues_rgpd_actions_regles as revues_rgpd
from . import comptes_entites_regles as comptes_entites
from . import suppressions_regles as suppressions

MAX_EN_ATTENTE = 20   # confirmations en attente par compte delegant (donc par delegation) : au-dela, 429
MAX_CHARTES_EN_ATTENTE = 3   # depots de charte (jusqu'a ~14 Mo chacun) en attente par compte : au-dela, 429

ROLES_DELEGANTS = ("rh", "informatique", "lecture")
# Droits d'API derives du role du compte qui delegue (table versionnee, testee) : un assistant ne fait jamais plus que la
# personne pour qui il agit. Le role informatique a tous les droits ; rh n'ecrit pas le materiel et ne voit pas les tickets.
ROLE_DROITS = {
    "informatique": frozenset({
        "assets_lecture", "assets_ecriture", "materiel_correction", "materiel_duplication", "users_lecture", "users_ecriture",
        "tickets_lecture", "tickets_ecriture", "tickets_creation", "tickets_proposition", "tickets_interne", "referentiels_lecture",
        "postes_demande",
        "arrivees_ecriture", "users_correction", "besoins_lecture", "besoins_ecriture", "besoins_statut", "depart_ecriture",
        "remises_lecture", "remises_ecriture", "documents_lecture", "applications_lecture", "applications_ecriture",
        "parametrage_lecture", "parametrage_ecriture", "parametrage_suppression", "parametrage_fusion",
        "postes_validation", "postes_code_ecriture", "chartes_lecture", "chartes_ecriture",
        "tickets_securite_lecture", "tickets_securite_ecriture", "correctifs_lecture", "correctifs_ecriture",
        "tickets_suivi_ecriture", "tickets_edition", "correctifs_appareils_ecriture", "correctifs_deploiement_ecriture", "correctifs_creation",
        "vm_lecture", "edr_propositions_lecture",
    }) | lectures_regles.DROITS_LECTURES | audit_revues_regles.DROITS | exploitation_regles.DROITS | connecteurs_regles.DROITS
    | exploitation.DROITS | connecteurs.DROITS | revues_rgpd.DROITS | comptes_entites.DROITS | suppressions.DROITS,
    # rh : besoins de son perimetre en lecture (comme a l'ecran), en saisie, et en statut (annuler un besoin en demande
    # seulement, besoins_regles.refus_statut) ; depart declare et cloture, comme a l'ecran Sorties ; remises et documents
    # scelles en lecture, comme a l'ecran Remises (la creation d'une remise et le constat de non-restitution sont reserves a
    # l'informatique : remise_regles). Acces applicatifs lus, attribues et retires, comme a l'ecran Acces (le report d'une
    # echeance de renouvellement exige assets_ecriture, que rh n'a pas : reserve a l'informatique). Le parametrage et
    # l'ecriture des chartes sont reserves a l'informatique ; rh peut lire les chartes de son perimetre.
    "rh": frozenset({"assets_lecture", "users_lecture", "users_ecriture", "referentiels_lecture", "postes_demande",
                     "arrivees_ecriture", "users_correction", "besoins_lecture", "besoins_ecriture", "besoins_statut",
                     "depart_ecriture", "remises_lecture", "documents_lecture",
                     "applications_lecture", "applications_ecriture", "chartes_lecture"})
    | lectures_regles.DROITS_COMMUNS | audit_revues_regles.DROITS_COMMUNS,
    # lecture : lectures complementaires et revues d'acces de son perimetre, comme a l'ecran (sans le service du salarie).
    "lecture": lectures_regles.DROITS_COMMUNS | audit_revues_regles.DROITS_COMMUNS,
}

STATUTS = ("en_attente", "validee", "refusee", "expiree", "annulee")
MOTIFS_ANNULATION = ("remplacee", "delegation_terminee", "session_fermee", "empreinte_differente", "droit_retire",
                     "perimetre_retire", "situation_modifiee", exploitation.ACTION_ECHOUEE)

# Ecritures /v1 qu'un jeton assistant peut proposer (simulation obligatoire) : (methode, chemin de la route) -> genre.
CONFIRMABLES = {("PUT", "/v1/users/{id_externe}"): "users", ("PUT", "/v1/assets/{id_externe}"): "assets",
                ("POST", "/v1/arrivees"): "arrivees", ("PATCH", "/v1/users/{id_externe}"): "corrections",
                ("PATCH", "/v1/materiel/{asset_id}"): "materiel_correction",
                ("POST", "/v1/besoins"): "besoins", ("PUT", "/v1/besoins/{besoin_id}"): "besoins_correction",
                ("POST", "/v1/besoins/{besoin_id}/statut"): "statuts",
                ("POST", "/v1/users/{id_externe}/depart"): "departs",
                ("POST", "/v1/users/{id_externe}/depart/cloture"): "clotures",
                ("POST", "/v1/remises"): "remises", ("POST", "/v1/remises/{remise_id}/non-restitution"): "non_restitutions",
                ("POST", "/v1/echanges/preparations"): "echanges_preparations",
                ("POST", "/v1/restitutions/preparations"): "restitutions_preparations",
                ("POST", "/v1/users/{id_externe}/applications"): "acces",
                ("DELETE", "/v1/acces-applicatifs/{acces_id}"): "retraits_acces",
                ("POST", "/v1/assets/{id_externe}/report-echeance"): "echeances",
                ("POST", "/v1/applications"): "application_creation",
                ("PUT", "/v1/applications/{application_id}"): "application_modification",
                ("DELETE", "/v1/applications/{application_id}"): "application_suppression",
                ("POST", "/v1/tickets/natures"): "nature_creation",
                ("PUT", "/v1/tickets/natures/{nature_id}"): "nature_modification",
                ("PUT", "/v1/parametres/tickets"): "parametres_tickets",
                ("PUT", "/v1/parametres/previsions"): "parametres_previsions",
                ("PUT", "/v1/parametres/renouvellements"): "parametres_renouvellements",
                ("PUT", "/v1/parametres/accueil"): "parametres_accueil",
                ("POST", "/v1/parametres/types"): "liste_creation",
                ("PUT", "/v1/parametres/types/{item_id}"): "liste_modification",
                ("DELETE", "/v1/parametres/types/{item_id}"): "liste_suppression",
                ("POST", "/v1/parametres/services"): "liste_creation",
                ("PUT", "/v1/parametres/services/{item_id}"): "liste_modification",
                ("DELETE", "/v1/parametres/services/{item_id}"): "liste_suppression",
                ("POST", "/v1/parametres/categories-besoin"): "liste_creation",
                ("PUT", "/v1/parametres/categories-besoin/{item_id}"): "liste_modification",
                ("DELETE", "/v1/parametres/categories-besoin/{item_id}"): "liste_suppression",
                ("PUT", "/v1/parametres/categories-besoin/{item_id}/gammes"): "categorie_gammes",
                ("POST", "/v1/parametres/marques/fusion"): "fusion_catalogue",
                ("POST", "/v1/parametres/modeles/fusion"): "fusion_catalogue",
                ("PUT", "/v1/parametres/couts"): "cout_remplacement",
                ("DELETE", "/v1/parametres/couts/{cout_id}"): "cout_suppression",
                ("POST", "/v1/parametres/postes/demandes/{demande_id}/accepter"): "poste_demande_acceptation",
                ("POST", "/v1/parametres/postes/demandes/{demande_id}/refuser"): "poste_demande_refus",
                ("POST", "/v1/parametres/postes"): "poste_creation",
                ("PUT", "/v1/parametres/postes/{poste_id}"): "poste_modification",
                ("PUT", "/v1/parametres/postes/{poste_id}/code"): "poste_code",
                ("POST", "/v1/parametres/postes/import"): "postes_import",
                ("PUT", "/v1/parametres/postes/reglages"): "postes_reglages",
                ("PUT", "/v1/parametres/icone"): "icone_modification",
                ("DELETE", "/v1/parametres/icone"): "icone_suppression",
                ("PUT", "/v1/parametres/langue"): "langue_modification",
                ("PUT", "/v1/parametres/pdf"): "pdf_modele",
                ("POST", "/v1/parametres/pdf/logo"): "pdf_logo_modification",
                ("DELETE", "/v1/parametres/pdf/logo"): "pdf_logo_suppression",
                ("POST", "/v1/chartes"): "charte_depot",
                ("POST", "/v1/chartes/{policy_id}/archiver"): "charte_archivage",
                ("PUT", "/v1/tickets/{reference}/securite"): "ticket_securite_dossier",
                ("POST", "/v1/tickets/{reference}/securite/niveau"): "ticket_securite_niveau",
                ("DELETE", "/v1/tickets/{reference}/securite/suspicion"): "ticket_securite_suspicion",
                ("PUT", "/v1/tickets/{reference}/correctif"): "ticket_correctif",
                ("PUT", "/v1/correctifs/{id_externe}"): "ticket_correctif_creation",
                ("POST", "/v1/tickets/{reference}/correctif/actualisation"): "ticket_correctif_avis",
                ("POST", "/v1/tickets/{reference}/statut"): "ticket_statut",
                ("POST", "/v1/tickets/{reference}/commentaires"): "ticket_commentaire",
                ("PATCH", "/v1/tickets/{reference}"): "ticket_edition",
                ("POST", "/v1/tickets/{reference}/correctif/appareils"): "ticket_correctif_appareils_ajout",
                ("PUT", "/v1/tickets/{reference}/correctif/appareils/{ligne_id}"): "ticket_correctif_appareil_maj",
                ("POST", "/v1/tickets/{reference}/correctif/deploiement"): "ticket_correctif_deploiement",
                ("POST", "/v1/stockage/test"): exploitation.STOCKAGE_TEST,
                ("POST", "/v1/parametres/horodatage/essai"): exploitation.HORODATAGE_TEST,
                ("POST", "/v1/stockage/pieces-jointes/test"): exploitation.STOCKAGE_PJ_TEST,
                ("POST", "/v1/stockage/sync"): exploitation.STOCKAGE_SYNC,
                ("POST", "/v1/stockage/pieces-jointes/sync"): exploitation.STOCKAGE_PJ_SYNC,
                ("PUT", "/v1/emails/config"): exploitation.EMAILS_REGLAGES,
                ("POST", "/v1/emails/test"): exploitation.EMAILS_TEST,
                ("POST", "/v1/emails/executer"): exploitation.EMAILS_CYCLE,
                ("POST", "/v1/import/{kind}"): connecteurs.IMPORT_FICHIER,
                ("POST", "/v1/import/lots/{lot_id}/annuler"): connecteurs.IMPORT_ANNULATION,
                ("PUT", "/v1/glpi/config"): connecteurs.GLPI_REGLAGES,
                ("POST", "/v1/glpi/tester"): connecteurs.GLPI_TEST,
                ("POST", "/v1/glpi/import/appliquer"): connecteurs.GLPI_IMPORT,
                ("POST", "/v1/glpi/export/appliquer"): connecteurs.GLPI_EXPORT,
                ("POST", "/v1/ldap/test"): connecteurs.LDAP_TEST,
                ("POST", "/v1/sso/tester-config"): connecteurs.SSO_TEST,
                ("POST", "/v1/webhooks/test"): connecteurs.WEBHOOKS_TEST,
                ("POST", "/v1/revues"): revues_rgpd.REVUE_CREATION,
                ("POST", "/v1/revues/anomalies/retirer"): revues_rgpd.RETRAIT_ANOMALIES,
                ("PUT", "/v1/parametres/revue-acces"): revues_rgpd.REVUE_PERIODE,
                ("PUT", "/v1/parametres/revue-acces/applications/{application_id}"): revues_rgpd.REVUE_PERIODE_APPLICATION,
                ("PUT", "/v1/rgpd/retention"): revues_rgpd.RGPD_CONSERVATION,
                ("POST", "/v1/entites"): comptes_entites.ENTITE_CREATION,
                ("DELETE", "/v1/salaries/{user_id}"): suppressions.SALARIE_SUPPRESSION,
                ("POST", "/v1/salaries/suppression-lot"): suppressions.SALARIES_SUPPRESSION_LOT,
                ("DELETE", "/v1/materiel/{asset_id}"): suppressions.MATERIEL_SUPPRESSION,
                ("POST", "/v1/materiel/suppression-lot"): suppressions.MATERIEL_SUPPRESSION_LOT,
                ("POST", "/v1/materiel/reforme-lot"): suppressions.MATERIEL_REFORME_LOT,
                ("POST", "/v1/materiel/{asset_id}/duplication"): "materiel_duplication",
                ("DELETE", "/v1/tickets/{reference}/pieces-jointes/{pj_id}"): suppressions.PIECE_JOINTE_SUPPRESSION,
                ("PATCH", "/v1/entites/{entite_id}"): comptes_entites.ENTITE_MODIFICATION,
                ("POST", "/v1/jetons/{token_id}/revoquer"): comptes_entites.JETON_REVOCATION,
                ("POST", "/v1/comptes/{account_id}/desactiver"): comptes_entites.COMPTE_DESACTIVATION}
# Ecritures /v1 permises a un assistant sans confirmation : une demande que l'informatique valide elle-meme ensuite.
SANS_CONFIRMATION = {("POST", "/v1/referentiels/postes/demandes")}
LECTURES_PAR_POST = {("POST", lectures_regles.RECHERCHE_V1), ("POST", audit_revues_regles.RECHERCHE_LIGNES_V1),
                     ("POST", "/v1/correctifs/apercu"),
                     *(("POST", chemin) for chemin in connecteurs.APERCUS_GLPI_V1)}
DROIT_ECRITURE = {"users": "users_ecriture", "assets": "assets_ecriture", "arrivees": "arrivees_ecriture",
                  "corrections": "users_correction", "materiel_correction": "materiel_correction",
                  "besoins": "besoins_ecriture", "besoins_correction": "besoins_ecriture", "statuts": "besoins_statut",
                  "departs": "depart_ecriture", "clotures": "depart_ecriture", "remises": "remises_ecriture",
                  "non_restitutions": "remises_ecriture", "echanges_preparations": "remises_ecriture",
                  "restitutions_preparations": "remises_ecriture", "acces": "applications_ecriture",
                  "retraits_acces": "applications_ecriture", "echeances": "assets_ecriture",
                  "application_creation": "parametrage_ecriture", "application_modification": "parametrage_ecriture",
                  "application_suppression": "parametrage_suppression", "nature_creation": "parametrage_ecriture",
                  "nature_modification": "parametrage_ecriture", "parametres_tickets": "parametrage_ecriture",
                  "parametres_previsions": "parametrage_ecriture",
                  "parametres_renouvellements": "parametrage_ecriture",
                  "parametres_accueil": "parametrage_ecriture",
                  "liste_creation": "parametrage_ecriture", "liste_modification": "parametrage_ecriture",
                  "liste_suppression": "parametrage_suppression", "categorie_gammes": "parametrage_ecriture",
                  "fusion_catalogue": "parametrage_fusion", "cout_remplacement": "parametrage_ecriture",
                  "cout_suppression": "parametrage_suppression",
                  "poste_demande_acceptation": "postes_validation", "poste_demande_refus": "postes_validation",
                  "poste_creation": "parametrage_ecriture", "poste_modification": "parametrage_ecriture",
                  "poste_code": "postes_code_ecriture", "postes_import": "parametrage_ecriture",
                  "postes_reglages": "parametrage_ecriture",
                  "icone_modification": "parametrage_ecriture", "icone_suppression": "parametrage_suppression",
                  "langue_modification": "parametrage_ecriture",
                  "pdf_modele": "parametrage_ecriture", "pdf_logo_modification": "parametrage_ecriture",
                  "pdf_logo_suppression": "parametrage_suppression",
                  "charte_depot": "chartes_ecriture", "charte_archivage": "chartes_ecriture",
                  "ticket_securite_dossier": "tickets_securite_ecriture",
                  "ticket_securite_niveau": "tickets_securite_ecriture",
                  "ticket_securite_suspicion": "tickets_securite_ecriture",
                  "ticket_correctif": "correctifs_ecriture",
                  "ticket_correctif_creation": "correctifs_creation",
                  "ticket_correctif_avis": "correctifs_ecriture",
                  "ticket_statut": "tickets_suivi_ecriture", "ticket_commentaire": "tickets_suivi_ecriture",
                  "ticket_edition": "tickets_edition",
                  "ticket_correctif_appareils_ajout": "correctifs_appareils_ecriture",
                  "ticket_correctif_appareil_maj": "correctifs_appareils_ecriture",
                  "ticket_correctif_deploiement": "correctifs_deploiement_ecriture",
                  "materiel_duplication": "materiel_duplication",
                  **exploitation.DROIT_DU_GENRE, **connecteurs.DROIT_DU_GENRE, **revues_rgpd.DROIT_DU_GENRE,
                  **comptes_entites.DROIT_DU_GENRE, **suppressions.DROIT_DU_GENRE}
GENRES_BESOIN = ("besoins", "statuts", "besoins_correction")
GENRES_DEPART = ("departs", "clotures")
GENRES_REMISE = ("remises", "non_restitutions", "echanges_preparations", "restitutions_preparations")
GENRES_ACCES = ("acces", "retraits_acces")
GENRES_POSTES = ("poste_demande_acceptation", "poste_demande_refus", "poste_creation", "poste_modification",
                 "poste_code", "postes_import", "postes_reglages")
GENRES_APPARENCE_CHARTES = ("icone_modification", "icone_suppression", "langue_modification", "pdf_modele",
                            "pdf_logo_modification",
                            "pdf_logo_suppression", "charte_depot", "charte_archivage")
GENRES_TICKETS_SECURITE = ("ticket_securite_niveau", "ticket_securite_dossier", "ticket_securite_suspicion")
GENRES_TICKETS_SUIVI = ("ticket_statut", "ticket_commentaire")
GENRES_CORRECTIF_APPAREILS = ("ticket_correctif_appareils_ajout", "ticket_correctif_appareil_maj",
                             "ticket_correctif_deploiement")
GENRES_EXPLOITATION = exploitation.GENRES
GENRES_CONNECTEURS = connecteurs.GENRES
GENRES_SUPPRESSIONS = suppressions.GENRES
# Actions sous confirmation sans objet metier ni contexte de salarie (lots 1h et 1g) : carte = contenu seul.
GENRES_ACTIONS = GENRES_EXPLOITATION + GENRES_CONNECTEURS
# Ecritures des revues et du RGPD (lot 1f) : sans objet metier ni salarie sur la carte, contenu seul.
GENRES_REVUES_RGPD = revues_rgpd.GENRES
# Creation d'une entite (lot 1e) : sans objet metier ni salarie sur la carte, contenu seul.
GENRES_COMPTES_ENTITES = comptes_entites.GENRES
GENRES_PARAMETRAGE = ("application_creation", "application_modification", "application_suppression",
                      "nature_creation", "nature_modification", "parametres_tickets",
                      "parametres_previsions", "parametres_renouvellements", "parametres_accueil",
                      "liste_creation", "liste_modification", "liste_suppression", "categorie_gammes",
                      "fusion_catalogue", "cout_remplacement", "cout_suppression") + GENRES_POSTES + GENRES_APPARENCE_CHARTES
# Entite de la liste "A valider" fournie par la route (celle du salarie) : un besoin, une remise ou un acces applicatif n'a
# pas d'entite propre.
GENRES_ENTITE_DU_SALARIE = GENRES_BESOIN + GENRES_REMISE + GENRES_ACCES
# Le nom du salarie n'est pas dans le contenu : la carte le relit dans le perimetre de la personne (contexte), sans jamais le
# renvoyer a l'assistant. Lignes de contexte de chaque genre, dans l'ordre de la carte.
CONTEXTE_DE = {"besoins": ("salarie",), "besoins_correction": ("salarie",),
               "statuts": ("salarie", "besoin"), "departs": ("salarie",), "clotures": ("salarie",),
               "remises": ("salarie", "materiel", "besoins"), "non_restitutions": ("salarie", "materiel"),
               "echanges_preparations": ("salarie", "nouveaux_materiels", "anciens_materiels", "besoins", "charte"),
               "restitutions_preparations": ("salarie", "materiel"),
               "acces": ("salarie", "application"), "retraits_acces": ("salarie", "application"), "echeances": ("materiel",),
               "ticket_statut": ("ticket", "salarie", "notification"),
               "ticket_commentaire": ("ticket", "statut_ticket", "salarie", "notification"),
               "ticket_edition": ("ticket", "statut_ticket"),
               "ticket_correctif_appareils_ajout": ("ticket", "statut_ticket", "ajouts", "deja_presents", "restants",
                                                    "echeance"),
               "ticket_correctif_appareil_maj": ("ticket", "statut_ticket", "appareil", "antecedent", "technicien",
                                                 "restants", "echeance", "dans_delais", "resolution", "liberation",
                                                 "etat_avant", "pilote_avant"),
               "ticket_correctif_deploiement": ("ticket", "statut_ticket", "corriges", "en_echec", "laisses",
                                                "restants", "echeance", "ancien_outil"),
               "materiel_duplication": ("modele_resume", "type", "marque", "modele", "date_achat", "fin_garantie",
                                        "entite_code"),
               **{g: () for g in GENRES_PARAMETRAGE + GENRES_TICKETS_SECURITE + ("ticket_correctif", "ticket_correctif_avis")
                             + GENRES_ACTIONS + GENRES_REVUES_RGPD
                             + GENRES_COMPTES_ENTITES
                             + GENRES_SUPPRESSIONS}}
GENRES_CONTEXTE = tuple(CONTEXTE_DE)
# Resultat d'une ecriture validee (GET /v1/confirmations/{id}) : definition unique dans resultats.py (services et contrat).
RESULTATS_ECRITS = resultats.ECRITS

OPERATIONS = {
    "users.creer": "Création d'un salarié",
    "users.completer": "Compléter une fiche salarié",
    "users.lier": "Lier une fiche salarié existante et compléter les champs vides",
    "assets.creer": "Création d'un matériel",
    "assets.modifier": "Modification d'un matériel",
    "assets.lier": "Lier un matériel existant, sans le modifier",
    "arrivees.creer": "Arrivée d'un salarié et besoins de matériel",
    "corrections.salarie": "Correction d'une fiche salarié",
    "materiel_correction.modifier": "Correction d'une fiche matériel",
    "besoins.creer": "Besoin de matériel pour un salarié",
    "besoins_correction.besoin": "Correction d'un besoin de matériel",
    "statuts.besoin": "Changement de statut d'un besoin de matériel",
    "departs.declarer": "Départ d'un salarié (déclaration ou nouvelle date de sortie)",
    "clotures.depart": "Clôture du départ d'un salarié : il passe sorti, son accès à Kikan est coupé",
    "remises.creer": "Remise de matériel à un salarié (à signer ensuite dans Kikan)",
    "echanges_preparations.creer": "Préparation d'échange de matériel (à signer ensuite sur tablette)",
    "restitutions_preparations.creer": "Préparation de restitution de matériel (à signer ensuite sur tablette)",
    "non_restitutions.constater": "Constat de non-restitution de matériel (définitif)",
    "acces.attribuer": "Accès applicatif d'un salarié (attribution ou modification)",
    "retraits_acces.retirer": "Retrait d'un accès applicatif d'un salarié",
    "echeances.reporter": "Report de l'échéance de renouvellement d'un matériel",
    "application_creation.creer": "Création d'une application au catalogue",
    "application_modification.modifier": "Modification d'une application du catalogue",
    "application_suppression.supprimer": "Suppression d'une application du catalogue (définitive)",
    "nature_creation.creer": "Création d'une nature de ticket",
    "nature_modification.modifier": "Modification d'une nature de ticket",
    "parametres_tickets.modifier": "Modification des paramètres des tickets",
    "parametres_previsions.modifier": "Modification des durées de prévisions et de statistiques",
    "parametres_renouvellements.modifier": "Modification des durées de renouvellement",
    "parametres_accueil.modifier": "Modification de la durée des sortis récents de la page d'accueil",
    "liste_creation.creer": "Ajout d'un élément de référentiel",
    "liste_modification.modifier": "Modification d'un élément de référentiel",
    "liste_suppression.supprimer": "Suppression d'un élément de référentiel (définitive)",
    "categorie_gammes.modifier": "Modification des gammes d'une catégorie de besoin",
    "fusion_catalogue.fusionner": "Fusion de valeurs du catalogue matériel (irréversible)",
    "cout_remplacement.enregistrer": "Enregistrement d'un coût de remplacement",
    "cout_suppression.supprimer": "Suppression d'un coût de remplacement (définitive)",
    "poste_demande_acceptation.accepter": "Acceptation d'une demande de poste et création du poste",
    "poste_demande_refus.refuser": "Refus d'une demande de poste",
    "poste_creation.creer": "Création d'un poste au référentiel",
    "poste_modification.modifier": "Modification d'un poste du référentiel",
    "poste_code.changer": "Changement du code d'un poste (mise à jour en cascade des salariés)",
    "postes_import.importer": "Import CSV de postes (création seulement)",
    "postes_reglages.modifier": "Modification des réglages des demandes de poste",
    "icone_modification.modifier": "Modification de l'icône de l'application",
    "icone_suppression.supprimer": "Suppression de l'icône de l'application",
    "langue_modification.modifier": "Modification de la langue de l'instance (interface et mails)",
    "pdf_modele.modifier": "Modification du modèle PDF des accusés",
    "pdf_logo_modification.modifier": "Modification du logo du modèle PDF",
    "pdf_logo_suppression.supprimer": "Suppression du logo du modèle PDF",
    "charte_depot.deposer": "Dépôt d'une nouvelle charte informatique",
    "charte_archivage.archiver": "Archivage d'une charte informatique",
    "ticket_securite_niveau.qualifier": "Qualification du niveau de sécurité d'un ticket",
    "ticket_securite_dossier.modifier": "Mise à jour du dossier de sécurité d'un ticket",
    "ticket_securite_suspicion.ecarter": "Suspicion de sécurité d'un ticket écartée (rien à qualifier)",
    "ticket_correctif.modifier": "Mise à jour de la fiche du correctif d'un ticket",
    "ticket_correctif_creation.creer": "Création d'un ticket de correctif depuis un avis CERT-FR",
    "ticket_correctif_avis.actualiser": "Actualisation de l'avis CERT-FR copié sur un ticket de correctif",
    "ticket_statut.modifier": "Changement de statut d'un ticket",
    "ticket_commentaire.ajouter": "Commentaire public sur un ticket (visible par le salarié)",
    "ticket_edition.modifier": "Modification d'un ticket (nature, criticité ou matériel)",
    "ticket_correctif_appareils_ajout.ajouter": "Ajout d'appareils à un ticket de correctif",
    "ticket_correctif_appareil_maj.modifier": "Mise à jour d'un appareil d'un ticket de correctif",
    "ticket_correctif_deploiement.deployer": "Déploiement général d'un ticket de correctif",
    "materiel_duplication.creer": "Duplication d'un matériel",
    **exploitation.OPERATIONS,
    **connecteurs.OPERATIONS,
    **revues_rgpd.OPERATIONS,
    **comptes_entites.OPERATIONS,
    **suppressions.OPERATIONS,
}
CHAMPS = {
    "users": (("id_externe", "Identifiant externe"), ("nom", "Nom"), ("prenom", "Prénom"), ("matricule", "Matricule"),
              ("email", "E-mail"), ("service", "Service"), ("code_poste", "Poste"), ("entite_code", "Entité"),
              ("date_arrivee", "Date d'arrivée"), ("homonyme", "Si homonyme")),
    "assets": (("id_externe", "Identifiant externe"), ("type", "Type"), ("marque", "Marque"), ("modele", "Modèle"),
               ("numero_serie", "Numéro de série"), ("identifiant_interne", "Identifiant interne"), ("entite_code", "Entité"),
               ("date_achat", "Date d'achat"), ("fin_garantie", "Fin de garantie"),
               ("echeance_renouvellement", "Échéance de renouvellement"), ("notes", "Notes")),
    "arrivees": (("id_externe", "Identifiant externe"), ("nom", "Nom"), ("prenom", "Prénom"), ("matricule", "Matricule"),
                 ("email", "E-mail"), ("service", "Service"), ("code_poste", "Poste"), ("entite_code", "Entité"),
                 ("date_arrivee", "Date d'arrivée"), ("acronyme", "Acronyme"), ("homonyme", "Si homonyme")),
    "corrections": (("id_externe", "Identifiant externe"), ("nom", "Nom"), ("prenom", "Prénom"), ("matricule", "Matricule"),
                    ("email", "E-mail"), ("service", "Service"), ("code_poste", "Poste"), ("entite_code", "Entité"),
                    ("date_arrivee", "Date d'arrivée"), ("acronyme", "Acronyme"), ("statut", "Statut")),
    "materiel_correction": (("asset_id", "Numéro du matériel"), ("type", "Type"), ("marque", "Marque"), ("modele", "Modèle"),
                            ("numero_serie", "Numéro de série"), ("identifiant_interne", "Identifiant interne"),
                            ("entite_code", "Entité"), ("date_achat", "Date d'achat"), ("fin_garantie", "Fin de garantie"),
                            ("statut", "Statut")),
    "besoins": (("id_externe", "Identifiant externe du besoin"), ("salarie_id_externe", "Identifiant externe du salarié"),
                ("categorie", "Catégorie"), ("gamme", "Gamme"), ("quantite", "Quantité"), ("date_souhaitee", "Date souhaitée"),
                ("commentaire", "Commentaire")),
    "besoins_correction": (("categorie", "Catégorie"), ("gamme", "Gamme"), ("quantite", "Quantité"),
                           ("commentaire", "Commentaire"), ("date_souhaitee", "Date souhaitée")),
    "statuts": (("besoin_id", "Numéro du besoin"), ("statut_precedent", "Statut actuel"), ("statut", "Nouveau statut")),
    "departs": (("id_externe", "Identifiant externe du salarié"), ("statut_precedent", "Statut actuel"),
                ("date_sortie_precedente", "Date de sortie actuelle"), ("date_sortie", "Date de sortie")),
    "clotures": (("id_externe", "Identifiant externe du salarié"), ("date_sortie", "Date de sortie"),
                 ("statut_precedent", "Statut actuel"), ("statut", "Nouveau statut")),
    "remises": (("id_externe", "Identifiant externe de la remise"), ("salarie_id_externe", "Identifiant externe du salarié"),
                ("materiel_ids", "Numéros du matériel"), ("besoin_ids", "Numéros des besoins soldés"),
                ("charte_jointe", "Charte jointe")),
    "echanges_preparations": (("id_externe", "Identifiant externe de la préparation"),
                              ("salarie_id_externe", "Identifiant externe du salarié"),
                              ("nouveaux_ids", "Nouveaux matériels remis"),
                              ("anciens", "Numéros des anciens matériels"),
                              ("besoin_ids", "Numéros des besoins soldés"),
                              ("joindre_charte", "Joindre la charte"),
                              ("note", "Note")),
    "restitutions_preparations": (("id_externe", "Identifiant externe de la préparation"),
                                  ("salarie_id_externe", "Identifiant externe du salarié"),
                                  ("asset_ids", "Matériels à restituer"),
                                  ("note", "Note")),
    "non_restitutions": (("remise_id", "Numéro de la remise"), ("materiel_ids", "Numéros du matériel"), ("motif", "Motif"),
                         ("statut_salarie_precedent", "Statut actuel du salarié"),
                         ("cloture_du_depart", "Clôture du départ (le salarié passe sorti, son accès à Kikan est coupé)")),
    "acces": (("salarie_id_externe", "Identifiant externe du salarié"), ("application_id", "Numéro de l'application"),
              ("acces_precedent", "Accès actuel"), ("note_precedente", "Niveau actuel"), ("acces", "Accès accordé"),
              ("note", "Niveau (note)")),
    "retraits_acces": (("acces_id", "Numéro de l'accès"), ("application_id", "Numéro de l'application"),
                       ("acces", "Accès accordé"), ("note", "Niveau (note)")),
    "echeances": (("id_externe", "Identifiant externe du matériel"), ("echeance_precedente", "Échéance actuelle"),
                  ("echeance", "Nouvelle échéance"), ("motif", "Motif")),
    "application_creation": (("nom", "Nom"), ("description", "Description"), ("entite_code", "Entité"), ("actif", "Active")),
    "application_modification": (("application_id", "Numéro de l'application"), ("nom_precedent", "Nom actuel"),
                                 ("nom", "Nouveau nom"), ("description_precedente", "Description actuelle"),
                                 ("description", "Nouvelle description"), ("entite_code_precedent", "Entité actuelle"),
                                 ("entite_code", "Nouvelle entité"), ("actif_precedent", "Active actuellement"),
                                 ("actif", "Active")),
    "application_suppression": (("application_id", "Numéro de l'application"), ("nom", "Nom"), ("entite_code", "Entité")),
    "nature_creation": (("code", "Code"), ("libelle", "Libellé"), ("signale_securite", "Signale sécurité"),
                        ("suivi_correctif", "Suivi de correctif"), ("actif", "Active"), ("ordre", "Ordre")),
    "nature_modification": (("nature_id", "Numéro de la nature"), ("code", "Code"), ("libelle_precedent", "Libellé actuel"),
                            ("libelle", "Libellé"), ("signale_securite", "Signale sécurité"),
                            ("suivi_correctif", "Suivi de correctif"), ("actif", "Active"), ("ordre", "Ordre")),
    "parametres_tickets": (("cloture_auto_jours", "Clôture automatique (jours)"),
                           ("delais_cibles_heures", "Délais cibles (heures)"),
                           ("pj_taille_max_mio", "Taille max pièce jointe (Mio)"),
                           ("pj_plafond_global_mio", "Plafond global pièces jointes (Mio)"),
                           ("pj_max_par_ticket", "Nombre max de pièces jointes par ticket"),
                           ("correctif_delai_court_jours", "Correctifs - délai court (jours)"),
                           ("correctif_delai_long_jours", "Correctifs - délai long (jours)"),
                           ("correctif_alerte_avant_jours", "Correctifs - alerte avant échéance (jours)"),
                           ("correctif_import_certfr", "Correctifs - import des avis CERT-FR (appel sortant)"),
                           ("correctif_certfr_hote", "Correctifs - adresse du CERT-FR"),
                           ("correctif_veille_certfr", "Correctifs - veille du CERT-FR (lecture planifiée)"),
                           ("correctif_veille_mots", "Correctifs - produits suivis par la veille"),
                           ("correctif_veille_intervalle_heures", "Veille CERT-FR - intervalle de lecture (heures)"),
                           ("correctif_veille_alerte_heures", "Veille CERT-FR - signalement sans lecture (heures)"),
                           ("correctif_veille_conservation_jours", "Veille CERT-FR - conservation des avis traités (jours)")),
    "parametres_previsions": (("previsions_max_mois", "Période maximale des prévisions (mois)"),
                              ("fenetre_defaut_mois", "Fenêtre par défaut (mois)")),
    "parametres_renouvellements": (("echeance_max_mois", "Échéance maximale (mois)"),
                                   ("horizon_defaut_mois", "Horizon par défaut (mois)"),
                                   ("horizon_max_mois", "Horizon maximal (mois)")),
    "parametres_accueil": (("jours_sortis_recents", "Sortis récents (jours)"),),
    "liste_creation": (("liste", "Référentiel"), ("nom", "Nom"), ("actif", "Actif")),
    "liste_modification": (("liste", "Référentiel"), ("item_id", "Numéro"), ("nom_precedent", "Nom actuel"),
                           ("nom", "Nouveau nom"), ("actif_precedent", "Actif actuellement"), ("actif", "Actif"),
                           ("mis_a_jour", "Fiches renommées en cascade")),
    "liste_suppression": (("liste", "Référentiel"), ("item_id", "Numéro"), ("nom", "Nom"),
                          ("couts_supprimes", "Coûts de remplacement supprimés")),
    "categorie_gammes": (("item_id", "Numéro de la catégorie"), ("nom", "Catégorie"),
                         ("gammes_precedentes", "Gammes actuelles"), ("gammes", "Nouvelles gammes")),
    "fusion_catalogue": (("catalogue", "Catalogue"), ("marque", "Marque"), ("sources", "Valeurs fusionnées"),
                         ("cible", "Valeur cible"), ("materiels", "Matériels mis à jour")),
    "cout_remplacement": (("type", "Type de matériel"), ("marque", "Marque"), ("modele", "Modèle"),
                          ("montant", "Montant (EUR)")),
    "cout_suppression": (("cout_id", "Numéro du coût"), ("type", "Type de matériel"), ("marque", "Marque"),
                         ("modele", "Modèle"), ("montant", "Montant (EUR)")),
    "poste_demande_acceptation": (("demande_id", "Numéro de la demande"), ("code", "Code du poste"),
                                  ("libelle", "Libellé"), ("alias", "Alias"), ("commentaire", "Commentaire")),
    "poste_demande_refus": (("demande_id", "Numéro de la demande"), ("libelle_propose", "Libellé proposé"),
                            ("commentaire", "Commentaire")),
    "poste_creation": (("code", "Code"), ("libelle", "Libellé"), ("alias", "Alias")),
    "poste_modification": (("poste_id", "Numéro du poste"), ("code", "Code"), ("libelle_precedent", "Libellé actuel"),
                           ("libelle", "Nouveau libellé"), ("alias", "Alias"), ("actif_precedent", "Actif actuellement"),
                           ("actif", "Actif")),
    "poste_code": (("poste_id", "Numéro du poste"), ("ancien", "Code actuel"), ("nouveau", "Nouveau code"),
                   ("salaries", "Salariés mis à jour en cascade")),
    "postes_import": (("empreinte", "Empreinte SHA-256 du fichier"), ("a_creer", "Postes à créer"),
                      ("ignores", "Lignes ignorées"), ("refuses", "Lignes refusées")),
    "postes_reglages": (("max_demandes_en_attente", "Demandes de poste en attente au plus"),),
    "icone_modification": (("largeur", "Largeur (px)"), ("hauteur", "Hauteur (px)"), ("octets", "Taille (octets)"),
                           ("sha256", "Empreinte SHA-256")),
    "icone_suppression": (("sha256_precedent", "Empreinte actuelle"),),
    "langue_modification": (("langue", "Langue de l'instance"),),
    "pdf_modele": (("organisation", "Organisation"), ("mentions", "Mentions légales"), ("pied", "Pied de page"),
                   ("inclure_acces", "Inclure les accès applicatifs")),
    "pdf_logo_modification": (("largeur", "Largeur (px)"), ("hauteur", "Hauteur (px)"), ("octets", "Taille (octets)"),
                              ("sha256", "Empreinte SHA-256")),
    "pdf_logo_suppression": (("sha256_precedent", "Empreinte actuelle"),),
    "charte_depot": (("titre", "Titre"), ("portee", "Portée"), ("version", "Version"), ("nom_fichier", "Fichier source"),
                     ("format_source", "Format"), ("nb_pages", "Nombre de pages"), ("sha256", "Empreinte SHA-256 du PDF")),
    "charte_archivage": (("policy_id", "Numéro de la charte"), ("titre", "Titre"), ("version", "Version"), ("portee", "Portée")),
    "ticket_securite_niveau": (("reference", "Référence du ticket"), ("niveau_precedent", "Niveau actuel"),
                               ("niveau_securite", "Nouveau niveau"), ("sous_categorie_precedente", "Sous-catégorie actuelle"),
                               ("sous_categorie", "Sous-catégorie")),
    "ticket_securite_suspicion": (("reference", "Référence du ticket"), ("suspicion_precedente", "Suspicion actuelle"),
                                  ("suspicion_securite", "Suspicion après validation")),
    "ticket_securite_dossier": (("reference", "Référence du ticket"), ("niveau_securite", "Niveau de sécurité"),
                                ("sous_categorie", "Sous-catégorie"),
                                ("violation_donnees_potentielle", "Violation de données potentielle"),
                                ("date_decouverte_violation", "Découverte de la violation (UTC)"),
                                ("notification_dpo_le", "Notification DPO (UTC)"),
                                ("notification_cnil_requise", "Notification CNIL requise"),
                                ("confine_le", "Confinement (UTC)"), ("cause_racine", "Cause racine"),
                                ("actions_correctives", "Actions correctives")),
    # Texte externe (CERT-FR) relu par Kikan : seuls les champs de champs_modifies sont ecrits, les autres restent vides ici.
    "ticket_correctif_avis": (("reference", "Référence du ticket"), ("reference_certfr", "Avis CERT-FR"),
                              ("champs_modifies", "Champs de l'avis qui changent"),
                              ("titre", "Titre"), ("resume", "Résumé"), ("date_publication", "Date de publication"),
                              ("date_revision", "Date de révision"), ("date_cloture", "Date de clôture de l'alerte"),
                              ("cves", "CVE"), ("produits", "Produits touchés"), ("risques", "Risques"), ("liens", "Liens"),
                              ("avis_editeurs", "Bulletins de l'éditeur"), ("revisions", "Révisions"),
                              ("champs_manquants", "Champs manquants"),
                              ("cves_total", "Nombre total de CVE"), ("produits_total", "Nombre total de produits touchés")),
    # champs_modifies : la carte distingue un champ efface (null) d'un champ que l'assistant n'a pas envoye.
    "ticket_correctif": (("reference", "Référence du ticket"), ("champs_modifies", "Champs modifiés (vide = effacé)"),
                         ("lien", "Lien de l'avis"), ("titre", "Titre"), ("applicabilite", "Applicabilité"),
                         ("importance_choisie", "Importance (recalcule l'échéance)"), ("analyse", "Analyse d'applicabilité"),
                         ("contournement", "Contournement"), ("correctif_disponible", "Correctif publié par l'éditeur"),
                         ("exploitation", "Exploitation de la faille")),
    "ticket_correctif_creation": (("id_externe", "Identifiant externe"), ("reference", "Référence CERT-FR"),
                                  ("lien", "Lien de l'avis"), ("titre", "Titre du ticket")),
    "ticket_statut": (("reference", "Référence du ticket"), ("statut_precedent", "Statut actuel"),
                      ("statut", "Nouveau statut")),
    "ticket_commentaire": (("reference", "Référence du ticket"), ("contenu", "Commentaire public")),
    "ticket_edition": (
        ("reference", "Référence du ticket"),
        ("champs_modifies", "Champs modifiés"),
        ("nature_precedente", "Nature actuelle"),
        ("nature_code", "Nouvelle nature"),
        ("criticite_precedente", "Criticité actuelle"),
        ("criticite", "Nouvelle criticité"),
        ("materiel_precedent", "Matériel actuel"),
        ("materiel", "Nouveau matériel"),
        ("materiel_hors_affectation", "Matériel affecté à un autre salarié"),
        ("suivi_correctif_precedent", "Suivi correctif actuel"),
        ("suivi_correctif", "Nouveau suivi correctif"),
        ("echeance_precedente", "Échéance actuelle"),
        ("echeance", "Nouvelle échéance"),
    ),
    "ticket_correctif_appareils_ajout": (("reference", "Référence du ticket"), ("libelle", "Ligne libre"),
                                         ("pilote", "Groupe pilote")),
    "ticket_correctif_appareil_maj": (("etat", "Nouvel état"), ("pilote", "Groupe pilote après"),
                                      ("cause", "Cause constatée"), ("action", "Action faite"), ("motif", "Motif"),
                                      ("date_revue", "Date de revue"), ("date_resultat", "Date du résultat"),
                                      ("reference", "Référence du ticket"), ("ligne_id", "Numéro de ligne")),
    "ticket_correctif_deploiement": (("outil", "Outil de déploiement"), ("date_deploiement", "Date du déploiement"),
                                     ("corriges_attendus", "Corrigés annoncés"), ("reference", "Référence du ticket")),
    "materiel_duplication": (
        ("notes_copiees", "Notes copiées"),
        ("nb_exemplaires", "Exemplaires à créer"),
        ("statut", "Statut"),
    ),
    **exploitation.CHAMPS,
    **connecteurs.CHAMPS,
    **revues_rgpd.CHAMPS,
    **comptes_entites.CHAMPS,
    **suppressions.CHAMPS,
}
# Lignes de la carte relues par Kikan (jamais dans le contenu ni renvoyees a l'assistant).
CHAMPS_CONTEXTE = {"salarie": "Salarié", "besoin": "Besoin", "materiel": "Matériel",
                   "nouveaux_materiels": "Nouveaux matériels",
                   "anciens_materiels": "Anciens matériels repris", "besoins": "Besoins soldés",
                   "charte": "Charte",
                   "application": "Application",
                   "ticket": "Titre du ticket", "statut_ticket": "Statut actuel du ticket",
                   "notification": "Notification e-mail au salarié",
                   "ajouts": "Nouveaux appareils à ajouter", "deja_presents": "Déjà présents (ignorés)",
                   "appareil": "Appareil", "antecedent": "Antécédent", "etat_avant": "État actuel",
                   "pilote_avant": "Groupe pilote actuel", "technicien": "Technicien enregistré",
                   "restants": "Restants à traiter (avant -> après)", "echeance": "Échéance du correctif",
                   "dans_delais": "Dans les délais", "resolution": "Résolution du ticket",
                   "liberation": "Libération de l'appareil",
                   "corriges": "Appareils notés corrigés", "en_echec": "Appareils en échec",
                   "laisses": "Appareils laissés de côté", "ancien_outil": "Outil déjà enregistré",
                   "modele_resume": "Matériel modèle", "type": "Type", "marque": "Marque", "modele": "Modèle",
                   "date_achat": "Date d'achat", "fin_garantie": "Fin de garantie", "entite_code": "Entité"}
# Lignes de la carte montrees seulement quand elles ont quelque chose a dire.
CONTEXTE_FACULTATIF = frozenset({"antecedent", "technicien", "dans_delais", "resolution", "liberation", "ancien_outil"})
_VRAI = {"1", "true", "t", "on", "yes", "y"}


def est_vrai(valeur: str | None) -> bool:
    """Valeur vraie d'un parametre de requete (memes valeurs que FastAPI) ; absente ou autre = faux (refus par defaut)."""
    return (valeur or "").strip().lower() in _VRAI


def roles_de(texte: str | None) -> frozenset:
    return frozenset(r for r in (texte or "").split(",") if r)


# Droits reserves a un jeton assistant (validation humaine prouvee obligatoire) :
# - refuses a la creation d'un jeton outil (422 dans routers/integrations.py) ;
# - retires des droits effectifs d'un jeton outil existant dans apitoken.api_auth (403 uniforme a l'usage, defense en
#   profondeur). depart_ecriture (declaration permise, cloture reservee assistant) et assets_ecriture (ecriture permise,
#   report d'echeance reserve assistant) restent autorises aux outils ; leurs routes sensibles gardent leur garde PROFIL_OUTIL.
DROITS_RESERVES_ASSISTANT = frozenset({
    "materiel_correction", "remises_ecriture", "applications_ecriture",
    "parametrage_ecriture", "parametrage_suppression", "parametrage_fusion",
    "postes_validation", "postes_code_ecriture", "chartes_ecriture",
    "tickets_securite_ecriture",
    "tickets_suivi_ecriture", "tickets_edition", "correctifs_appareils_ecriture", "correctifs_deploiement_ecriture", "correctifs_creation",
    "edr_propositions_lecture",
    "materiel_duplication",
}) | frozenset(exploitation.DROIT_DU_GENRE.values()) \
   | frozenset(connecteurs.DROIT_DU_GENRE.values()) \
   | frozenset(revues_rgpd.DROIT_DU_GENRE.values()) \
   | frozenset(comptes_entites.DROIT_DU_GENRE.values()) \
   | frozenset(suppressions.DROIT_DU_GENRE.values())


# Droits reserves a un jeton outil (issue #483, lot edr-confidentialite-api) : refuses en 422 a la creation d'un jeton
# assistant et a la conversion d'un jeton outil vers assistant (routers/integrations.py), defense en profondeur en plus
# du refus a l'usage (403). Les jetons existants portant un de ces droits restent lisibles et gardent leurs autres
# droits.
# - tickets_creation : cree seulement un ticket, jamais le modifier (auth.need("tickets_ecriture") garde la branche de
#   mise a jour de PUT /v1/tickets/{id_externe}), jamais son statut, ses commentaires ni ses pieces jointes. Nuance :
#   sur le canal e-mail, regrouper un mail dans le ticket parent d'une campagne deja ouverte (_regrouper_mail_v1,
#   api_v1.py) reste le flux de creation (met a jour nb_mails et la criticite du parent).
# - tickets_proposition : depot de proposition de l'IA locale, sans effet pour un assistant.
# - edr_changements_lecture : lecture des changements proposes par l'EDR, sans effet pour un assistant (absent de
#   ROLE_DROITS, refuse 403 sur GET /v1/edr/changements).
DROITS_RESERVES_OUTIL = frozenset({"tickets_creation", "tickets_proposition", "edr_changements_lecture"})


def droits_outil_effectifs(droits_jeton: str | set | frozenset) -> frozenset:
    """Droits exercables par un jeton outil : ses droits sans ceux reserves a un assistant (refus par defaut a l'usage,
    y compris pour un jeton outil cree avant l'interdiction a la creation)."""
    jeton = set(droits_jeton.split(",")) if isinstance(droits_jeton, str) else set(droits_jeton)
    return frozenset(d for d in jeton if d and d not in DROITS_RESERVES_ASSISTANT)


def droits_effectifs(droits_jeton: str | set | frozenset, role: str | None, roles_delegants: str | None) -> frozenset:
    """Droits du jeton inter droits du role du compte ; vide si ce role ne peut pas deleguer a ce jeton."""
    jeton = set(droits_jeton.split(",")) if isinstance(droits_jeton, str) else set(droits_jeton)
    if not role or role not in roles_de(roles_delegants) or role not in ROLES_DELEGANTS:
        return frozenset()
    return frozenset(jeton & ROLE_DROITS.get(role, frozenset()))


def intersection_portee(a, b):
    """Portee commune a deux portees (scope.Scope) : celle du jeton et celle du compte qui delegue.

    Une entite est parente de la portee commune si elle est visible ou parente des deux cotes sans etre commune : une
    entite choisie d'un cote peut etre la parente d'une entite choisie de l'autre."""
    if a.globale:
        return b
    if b.globale:
        return a
    ids = frozenset(a.ids & b.ids)
    if not ids:   # rien en commun : aucune parente non plus, sa charte ne s'appliquerait a aucune entite visible
        return type(a)(globale=False, ids=frozenset(), ancestors=frozenset())
    return type(a)(globale=False, ids=ids, ancestors=frozenset(((a.ancestors | a.ids) & (b.ancestors | b.ids)) - ids))


def espace_liens(source: str, account_id: int) -> str:
    """Espace des identifiants externes d'un jeton assistant pour un compte delegant : un meme jeton sert plusieurs personnes
    aux perimetres differents ; un espace commun revelerait qu'un id_externe existe hors du perimetre de l'une d'elles.
    "#" n'est jamais dans un nom de source (motif de la source du jeton) : pas de collision avec un autre systeme."""
    return f"{source}#{account_id}"


_OPERATIONS_FIXES = {
    "arrivees": "arrivees.creer",
    "corrections": "corrections.salarie",
    "materiel_correction": "materiel_correction.modifier",
    "besoins": "besoins.creer",
    "besoins_correction": "besoins_correction.besoin",
    "statuts": "statuts.besoin",
    "departs": "departs.declarer",
    "clotures": "clotures.depart",
    "remises": "remises.creer",
    "echanges_preparations": "echanges_preparations.creer",
    "restitutions_preparations": "restitutions_preparations.creer",
    "non_restitutions": "non_restitutions.constater",
    "acces": "acces.attribuer",
    "retraits_acces": "retraits_acces.retirer",
    "echeances": "echeances.reporter",
    "application_creation": "application_creation.creer",
    "application_modification": "application_modification.modifier",
    "application_suppression": "application_suppression.supprimer",
    "nature_creation": "nature_creation.creer",
    "nature_modification": "nature_modification.modifier",
    "parametres_tickets": "parametres_tickets.modifier",
    "parametres_previsions": "parametres_previsions.modifier",
    "parametres_renouvellements": "parametres_renouvellements.modifier",
    "parametres_accueil": "parametres_accueil.modifier",
    "liste_creation": "liste_creation.creer",
    "liste_modification": "liste_modification.modifier",
    "liste_suppression": "liste_suppression.supprimer",
    "categorie_gammes": "categorie_gammes.modifier",
    "fusion_catalogue": "fusion_catalogue.fusionner",
    "cout_remplacement": "cout_remplacement.enregistrer",
    "cout_suppression": "cout_suppression.supprimer",
    "poste_demande_acceptation": "poste_demande_acceptation.accepter",
    "poste_demande_refus": "poste_demande_refus.refuser",
    "poste_creation": "poste_creation.creer",
    "poste_modification": "poste_modification.modifier",
    "poste_code": "poste_code.changer",
    "postes_import": "postes_import.importer",
    "postes_reglages": "postes_reglages.modifier",
    "icone_modification": "icone_modification.modifier",
    "icone_suppression": "icone_suppression.supprimer",
    "langue_modification": "langue_modification.modifier",
    "pdf_modele": "pdf_modele.modifier",
    "pdf_logo_modification": "pdf_logo_modification.modifier",
    "pdf_logo_suppression": "pdf_logo_suppression.supprimer",
    "charte_depot": "charte_depot.deposer",
    "charte_archivage": "charte_archivage.archiver",
    "ticket_securite_niveau": "ticket_securite_niveau.qualifier",
    "ticket_securite_dossier": "ticket_securite_dossier.modifier",
    "ticket_securite_suspicion": "ticket_securite_suspicion.ecarter",
    "ticket_correctif": "ticket_correctif.modifier",
    "ticket_correctif_creation": "ticket_correctif_creation.creer",
    "ticket_correctif_avis": "ticket_correctif_avis.actualiser",
    "ticket_statut": "ticket_statut.modifier",
    "ticket_commentaire": "ticket_commentaire.ajouter",
    "ticket_edition": "ticket_edition.modifier",
    "ticket_correctif_appareils_ajout": "ticket_correctif_appareils_ajout.ajouter",
    "ticket_correctif_appareil_maj": "ticket_correctif_appareil_maj.modifier",
    "ticket_correctif_deploiement": "ticket_correctif_deploiement.deployer",
    "materiel_duplication": "materiel_duplication.creer",
    **exploitation.OPERATION_DU_GENRE,
    **connecteurs.OPERATION_DU_GENRE,
    **revues_rgpd.OPERATION_DU_GENRE,
    **comptes_entites.OPERATION_DU_GENRE,
    **suppressions.OPERATION_DU_GENRE,
}


def operation_de(genre: str, resultat_simule: str) -> str:
    """Operation affichee a la personne : creer, lier (element existant retrouve) ou completer / modifier."""
    if genre in _OPERATIONS_FIXES:
        return _OPERATIONS_FIXES[genre]
    if resultat_simule == "cree":
        return f"{genre}.creer"
    if resultat_simule == "lie":
        return f"{genre}.lier"
    return "users.completer" if genre == "users" else "assets.modifier"


# Caracteres hors categorie Unicode C* traites comme invisibles (parite avec frontend/src/confirmations.js) :
# U+034F (CGJ), U+115F/U+1160/U+3164/U+FFA0 (remplisseurs Hangul), U+17B4..U+17B5 (voyelles inherentes khmeres),
# U+2028/U+2029 (separateurs ligne/paragraphe), U+2800 (blanc braille), U+FE00..U+FE0D et U+E0100..U+E01EF
# (selecteurs de variation, hors U+FE0E/U+FE0F utilises par les emojis).
INVISIBLES_HORS_C_SIMPLES = ("\u034F", "\u115F", "\u1160", "\u2028", "\u2029", "\u2800", "\u3164", "\uFFA0")
INVISIBLES_HORS_C_PLAGES = ((0x17B4, 0x17B5), (0xFE00, 0xFE0D), (0xE0100, 0xE01EF))
INVISIBLES_HORS_C = frozenset(INVISIBLES_HORS_C_SIMPLES) | frozenset(
    chr(c) for debut, fin in INVISIBLES_HORS_C_PLAGES for c in range(debut, fin + 1)
)


def invisible(texte: str) -> bool:
    """Caractere de controle, de format (BiDi, sans chasse, BOM, trait d'union conditionnel), prive ou non attribue,
    ou caractere invisible hors C* (INVISIBLES_HORS_C) : un recapitulatif qui en contient peut s'afficher autrement
    que la valeur ecrite. Les espaces et sauts de ligne sont reduits avant (integration.clean)."""
    return any(unicodedata.category(c).startswith("C") or c in INVISIBLES_HORS_C for c in texte)


def genre_de(operation: str) -> str:
    return operation.split(".", 1)[0]


ESPACE_CIBLE = {"users": "user", "arrivees": "user", "corrections": "user", "assets": "asset",
                "materiel_correction": "materiel_correction", "besoins": "besoin",
                "besoins_correction": "besoin_correction", "statuts": "statut_besoin", "departs": "depart", "clotures": "depart", "remises": "remise",
                "echanges_preparations": "preparation_mouvement", "restitutions_preparations": "preparation_mouvement",
                "non_restitutions": "non_restitution", "acces": "acces_applicatif", "retraits_acces": "retrait_acces",
                "echeances": "echeance",
                "application_creation": "application_creation", "application_modification": "application",
                "application_suppression": "application", "nature_creation": "nature_creation",
    "nature_modification": "nature", "parametres_tickets": "parametres_tickets",
                "parametres_previsions": "parametres_previsions",
                "parametres_renouvellements": "parametres_renouvellements",
                "parametres_accueil": "parametres_accueil",
                "liste_creation": "liste_creation", "liste_modification": "liste_item",
                "liste_suppression": "liste_item", "categorie_gammes": "categorie_gammes",
                "fusion_catalogue": "fusion_catalogue", "cout_remplacement": "cout_remplacement",
                "cout_suppression": "cout_suppression",
                "poste_demande_acceptation": "poste_demande", "poste_demande_refus": "poste_demande",
                "poste_creation": "poste_creation", "poste_modification": "poste",
                "poste_code": "poste", "postes_import": "postes_import", "postes_reglages": "parametres_postes",
                "icone_modification": "parametres_icone", "icone_suppression": "parametres_icone",
                "langue_modification": "parametres_langue",
                "pdf_modele": "parametres_pdf", "pdf_logo_modification": "parametres_pdf_logo",
                "pdf_logo_suppression": "parametres_pdf_logo",
                "charte_depot": "charte_depot", "charte_archivage": "charte",
                "ticket_securite_niveau": "ticket_securite_niveau",
                "ticket_securite_suspicion": "ticket_securite_suspicion",
                "ticket_securite_dossier": "ticket_securite_dossier", "ticket_correctif": "ticket_correctif",
                "ticket_correctif_creation": "ticket_correctif_creation",
                "ticket_correctif_avis": "ticket_correctif_avis",
                "ticket_statut": "ticket_statut", "ticket_commentaire": "ticket_commentaire",
                "ticket_edition": "ticket_edition",
                "materiel_duplication": "materiel_duplication",
                **{g: g for g in GENRES_CORRECTIF_APPAREILS},
                **{g: g for g in exploitation.GENRES + connecteurs.GENRES + revues_rgpd.GENRES + comptes_entites.GENRES
                          + suppressions.GENRES}}

# Action d'audit ecrite au clic : celle de la route directe quand elle existe sous un autre nom que api_<genre>_import.
ACTION_CLIC = {"materiel_correction": "api_materiel_correction", "besoins_correction": "api_besoin_correction",
               "statuts": "api_besoin_statut", "departs": "api_depart", "clotures": "api_depart_cloture",
               "remises": "api_remise", "non_restitutions": "api_non_restitution",
               "echanges_preparations": "api_preparation_echange",
               "restitutions_preparations": "api_preparation_restitution", "acces": "api_acces_applicatif",
               "retraits_acces": "api_acces_applicatif_retrait", "echeances": "api_echeance_report",
               "application_creation": "api_application_creation", "application_modification": "api_application_modification",
               "application_suppression": "api_application_suppression", "nature_creation": "api_nature_ticket_creation",
    "nature_modification": "api_nature_ticket_modification", "parametres_tickets": "api_parametres_tickets",
               "parametres_previsions": "api_parametres_previsions",
               "parametres_renouvellements": "api_parametres_renouvellements",
               "parametres_accueil": "api_parametres_accueil",
               "liste_creation": "api_parametrage_creation", "liste_modification": "api_parametrage_modification",
               "liste_suppression": "api_parametrage_suppression", "categorie_gammes": "api_categorie_gammes",
               "fusion_catalogue": "api_catalogue_fusion", "cout_remplacement": "api_cout_remplacement",
               "cout_suppression": "api_cout_remplacement_suppression",
               "poste_demande_acceptation": "api_poste_demande_acceptee",
               "poste_demande_refus": "api_poste_demande_refusee",
               "poste_creation": "api_poste_creation", "poste_modification": "api_poste_modification",
               "poste_code": "api_poste_code_change", "postes_import": "api_postes_import", "postes_reglages": "api_postes_reglages",
               "icone_modification": "api_icone_modification", "icone_suppression": "api_icone_suppression",
               "langue_modification": "api_langue_modification",
               "pdf_modele": "api_pdf_modele", "pdf_logo_modification": "api_pdf_logo_modification",
               "pdf_logo_suppression": "api_pdf_logo_suppression",
               "charte_depot": "api_charte_depot", "charte_archivage": "api_charte_archivage",
               "ticket_securite_niveau": "api_ticket_securite_niveau",
               "ticket_securite_suspicion": "api_ticket_securite_suspicion",
               "ticket_securite_dossier": "api_ticket_securite_maj", "ticket_correctif": "api_ticket_correctif_maj",
               "ticket_correctif_creation": "api_ticket_correctif_creation",
               "ticket_correctif_avis": "api_ticket_correctif_avis_actualisation",
               "ticket_statut": "api_ticket_statut", "ticket_commentaire": "api_ticket_commentaire",
               "ticket_edition": "api_ticket_edition",
               "ticket_correctif_appareils_ajout": "api_ticket_correctif_appareils_ajout",
               "ticket_correctif_appareil_maj": "api_ticket_correctif_appareil_maj",
               "ticket_correctif_deploiement": "api_ticket_correctif_deploiement",
               "materiel_duplication": "api_materiel_duplication",
               **exploitation.ACTION_CLIC, **connecteurs.ACTION_CLIC, **revues_rgpd.ACTION_CLIC,
               **comptes_entites.ACTION_CLIC, **suppressions.ACTION_CLIC}


def meme_espace(genre_a: str, genre_b: str) -> bool:
    return ESPACE_CIBLE[genre_a] == ESPACE_CIBLE[genre_b]


def action_clic(genre: str) -> str:
    return ACTION_CLIC.get(genre, f"api_{genre}_import")


def cible_suivi(reference: str, genre: str) -> str:
    """Un statut et un commentaire du meme ticket ne se remplacent pas."""
    return f"tickets/{str(reference).upper()}/{genre.removeprefix('ticket_')}"


def prefixe_appareils(reference: str) -> str:
    return f"tickets/{str(reference).upper()}/correctif/appareils/"


def cible_de(genre: str, contenu: dict) -> str:
    """Cible d'une confirmation (une nouvelle simulation de la meme cible, dans le meme espace ESPACE_CIBLE, remplace
    l'ancienne)."""
    if genre == "materiel_correction":
        return f"materiel/{contenu['asset_id']}"
    if genre in ("statuts", "besoins_correction"):
        return f"besoins/{contenu['besoin_id']}"
    if genre == "non_restitutions":
        return f"remises/{contenu['remise_id']}"
    if genre == "acces":
        return f"{contenu['salarie_id_externe']}/applications/{contenu['application_id']}"
    if genre == "retraits_acces":
        return f"acces/{contenu['acces_id']}"
    if genre == "application_creation":
        return f"applications/{(contenu.get('entite_code') or 'global')}/{contenu['nom'].lower()}"
    if genre in ("application_modification", "application_suppression"):
        return f"applications/{contenu['application_id']}"
    if genre == "nature_creation":
        return f"natures/{contenu['code']}"
    if genre == "nature_modification":
        return f"natures/{contenu['nature_id']}"
    if genre == "parametres_tickets":
        return "parametres/tickets"
    if genre == "parametres_previsions":
        return "parametres/previsions"
    if genre == "parametres_renouvellements":
        return "parametres/renouvellements"
    if genre == "parametres_accueil":
        return "parametres/accueil"
    if genre == "liste_creation":
        return f"{contenu['liste']}/{contenu['nom'].lower()}"
    if genre in ("liste_modification", "liste_suppression"):
        return f"{contenu['liste']}/{contenu['item_id']}"
    if genre == "categorie_gammes":
        return f"categories-besoin/{contenu['item_id']}/gammes"
    if genre == "fusion_catalogue":
        return f"fusion/{contenu['catalogue']}/{contenu.get('marque') or ''}/{contenu['cible'].lower()}"
    if genre == "cout_remplacement":
        return f"couts/{contenu['type'].lower()}/{(contenu.get('marque') or '').lower()}/{(contenu.get('modele') or '').lower()}"
    if genre == "cout_suppression":
        return f"couts/{contenu['cout_id']}"
    if genre in ("poste_demande_acceptation", "poste_demande_refus"):
        return f"postes/demandes/{contenu['demande_id']}"
    if genre == "poste_creation":
        return f"postes/nouveau/{(contenu.get('code') or contenu['libelle']).lower()}"
    if genre in ("poste_modification", "poste_code"):
        return f"postes/{contenu['poste_id']}"
    if genre == "postes_import":
        return f"postes/import/{contenu['empreinte'][:16]}"
    if genre == "postes_reglages":
        return "parametres/postes/reglages"
    if genre in ("icone_modification", "icone_suppression"):
        return "parametres/icone"
    if genre == "langue_modification":
        return "parametres/langue"
    if genre == "pdf_modele":
        return "parametres/pdf"
    if genre in ("pdf_logo_modification", "pdf_logo_suppression"):
        return "parametres/pdf/logo"
    if genre == "charte_depot":
        return f"chartes/depot/{(contenu.get('entite_code') or 'global').lower()}"
    if genre == "charte_archivage":
        return f"chartes/{contenu['policy_id']}"
    if genre == "ticket_securite_niveau":
        return f"tickets/{str(contenu['reference']).upper()}/securite/niveau"
    if genre == "ticket_securite_suspicion":
        return f"tickets/{str(contenu['reference']).upper()}/securite/suspicion"
    if genre == "ticket_securite_dossier":
        return f"tickets/{str(contenu['reference']).upper()}/securite"
    if genre == "ticket_correctif":
        return f"tickets/{str(contenu['reference']).upper()}/correctif"
    if genre == "ticket_correctif_creation":
        return f"correctifs/{contenu['id_externe']}"
    if genre == "ticket_correctif_avis":
        return f"tickets/{str(contenu['reference']).upper()}/correctif/avis"
    if genre in GENRES_TICKETS_SUIVI:
        return cible_suivi(contenu["reference"], genre)
    if genre == "ticket_edition":
        return f"tickets/{str(contenu['reference']).upper()}/edition"
    if genre == "ticket_correctif_appareils_ajout":   # empreinte du lot : la cible ne nomme aucun materiel
        lot = contenu_canonique({"asset_ids": contenu.get("asset_ids"), "libelle": contenu.get("libelle")})
        return f"{prefixe_appareils(contenu['reference'])}ajout/{hashlib.sha256(lot.encode('utf-8')).hexdigest()[:12]}"
    if genre == "ticket_correctif_appareil_maj":
        return f"{prefixe_appareils(contenu['reference'])}{contenu['ligne_id']}"
    if genre == "ticket_correctif_deploiement":
        return f"{prefixe_appareils(contenu['reference'])}deploiement"
    if genre == revues_rgpd.REVUE_PERIODE_APPLICATION:
        return f"revues/periode/applications/{contenu['application_id']}"
    if genre == revues_rgpd.RETRAIT_ANOMALIES:
        return f"revues/anomalies/retirer/{suppressions.empreinte_ids(contenu.get('acces_ids') or [])}"
    if genre in revues_rgpd.GENRES:
        return f"revues_rgpd/{genre}"
    if genre in comptes_entites.GENRES:
        return comptes_entites.cible(contenu, genre)
    if genre in exploitation.GENRES:
        return f"exploitation/{genre}"
    if genre == connecteurs.IMPORT_FICHIER:
        return f"imports/{contenu['kind']}"
    if genre == connecteurs.IMPORT_ANNULATION:
        return f"imports/lots/{contenu['lot_id']}"
    if genre in connecteurs.GENRES:
        return f"connecteurs/{genre}"
    if genre in suppressions.GENRES:
        return suppressions.cible_de(genre, contenu)
    if genre == "materiel_duplication":
        lot = contenu_canonique({"asset_id": contenu["asset_id"], "exemplaires": contenu.get("exemplaires") or []})
        return f"materiel/{contenu['asset_id']}/duplication/{hashlib.sha256(lot.encode('utf-8')).hexdigest()[:12]}"
    return contenu["id_externe"]


def contenu_canonique(contenu: dict) -> str:
    return json.dumps(contenu, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def empreinte(operation: str, cible: str, contenu: dict, version_contrat: str) -> str:
    """SHA-256 du JSON canonique de l'operation, de sa cible, du contenu normalise et de la version du contrat /v1."""
    canon = contenu_canonique({"operation": operation, "cible": cible, "contenu": contenu, "contrat": version_contrat})
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def empreinte_etat(valeurs: dict) -> str:
    """SHA-256 de la situation vue a la simulation (valeurs d'une fiche, statut a la creation) : memorisee avec la
    confirmation et comparee a la situation relue sous verrou au clic. Une empreinte plutot qu'une copie : aucune donnee
    lisible de plus dans la confirmation."""
    return hashlib.sha256(contenu_canonique(valeurs).encode("utf-8")).hexdigest()


def forme_courte(empreinte_hex: str) -> str:
    """Empreinte lisible par une personne (carte et journal) : 8 premiers et 4 derniers caracteres."""
    return f"{empreinte_hex[:4]} {empreinte_hex[4:8]} ... {empreinte_hex[-4:]}"


def numero(confirmation_id: str) -> str:
    """Numero affiche (CNF-8F2C) : simple reperage, la securite repose sur l'identifiant complet et le compte."""
    return "CNF-" + confirmation_id[:4].upper()


# Effet reel de l'ecriture sur l'element existant, champ par champ (integration.upsert_user et upsert_asset) :
# "remplir" : un champ vide est rempli, un champ deja renseigne n'est jamais ecrase (_fill_user, casse ignoree) ;
# "lien" : l'element est lie tel quel, seul son identifiant externe change ; "ecraser" : toute valeur proposee non vide remplace.
EFFETS = {"users.lier": "remplir", "users.completer": "remplir", "assets.lier": "lien", "assets.modifier": "ecraser"}
CONSIGNES = frozenset({"homonyme"})   # choix transmis a l'ecriture, jamais un champ de la fiche
# Champs jamais ecrits sur un element existant, quel que soit l'effet (integration.upsert_asset) : l'echeance de
# renouvellement d'un materiel change par le report d'echeance (regles, historique, audit), pas par une mise a jour.
FIGES = {"assets.modifier": {"echeance_renouvellement": "Modifiable seulement par le report d'échéance"}}
LIER_SANS_MODIFIER = "Lier une fiche salarié existante, sans la modifier"


DESTINATIONS_LISIBLES = {"rendu": "rendu", "stock": "remis en stock", "reforme": "réformé"}


def _texte(valeur) -> str | None:
    """Valeur lisible sur la carte : une liste (numeros du materiel, des besoins) separee par des virgules, un booleen en
    oui ou non."""
    if isinstance(valeur, bool):
        return "oui" if valeur else "non"
    if isinstance(valeur, list):
        morceaux = []
        for v in valeur:
            if isinstance(v, dict) and "asset_id" in v:
                code = v.get("destination", "rendu")
                morceaux.append(f"{v['asset_id']} ({DESTINATIONS_LISIBLES.get(code, code)})")
            else:
                morceaux.append(str(v))
        valeur = ", ".join(morceaux)
    return None if valeur in (None, "") else str(valeur)


def _apres(effet: str | None, champ: str, propose: str | None, actuel: str | None) -> tuple[str | None, bool]:
    """(valeur de la fiche apres l'ecriture, proposition ignoree) pour un champ d'un element existant."""
    if champ == "id_externe":
        return propose, False
    if propose is None:
        return actuel, False
    if effet == "ecraser" or (effet == "remplir" and actuel is None):
        return propose, False
    meme = propose.lower() == actuel.lower() if effet == "remplir" else propose == actuel
    return actuel, not meme


def ligne_besoin(besoin: dict) -> str:
    """Un besoin souhaite sur une ligne de la carte : categorie, gamme, quantite, date, commentaire."""
    morceaux = [str(besoin.get("categorie"))]
    if besoin.get("gamme"):
        morceaux.append(f"gamme {besoin['gamme']}")
    morceaux.append(f"quantité {besoin.get('quantite') or 1}")
    if besoin.get("date_souhaitee"):
        morceaux.append(f"souhaité le {besoin['date_souhaitee']}")
    if besoin.get("commentaire"):
        morceaux.append(f"commentaire : {besoin['commentaire']}")
    return ", ".join(morceaux)


def statut_a_la_creation(date_arrivee: str | None, aujourd_hui: date) -> str:
    """Statut que la fiche aura : prevu si l'arrivee est future, actif sinon (arrivees.statut_a_l_arrivee)."""
    return "prevu" if date_arrivee and date.fromisoformat(str(date_arrivee)) > aujourd_hui else "actif"


def _lignes_besoins(contenu: dict) -> list[dict]:
    """Une ligne par besoin souhaite ; une ligne vide (null) s'il n'y en a aucun."""
    besoins = contenu.get("besoins") or []
    if not besoins:
        return [{"champ": "besoins", "libelle": "Besoins de matériel", "valeur": None}]
    return [{"champ": f"besoins.{rang}", "libelle": f"Besoin {rang + 1}", "valeur": ligne_besoin(b)}
            for rang, b in enumerate(besoins)]


def _identite_materiel(asset_id, avant: dict) -> str:
    """Identite actuelle du materiel (relue par Kikan dans le perimetre de la personne, jamais renvoyee a l'assistant)."""
    morceaux = []
    if asset_id is not None:
        morceaux.append(f"#{asset_id}")
    ident = _texte(avant.get("identifiant_interne"))
    if ident:
        morceaux.append(f"identifiant interne {ident}")
    sn = _texte(avant.get("numero_serie"))
    if sn:
        morceaux.append(f"n\u00b0 de s\u00e9rie {sn}")
    return ", ".join(morceaux)


def _recapitulatif_correction(genre: str, contenu: dict, avant: dict | None) -> list[dict]:
    """Correction : un champ envoye remplace la valeur (null l'efface), un champ absent n'est pas touche. Sans avant
    (reponse a l'assistant) : seulement les champs envoyes ; avec avant (carte) : tous, valeur = celle apres l'ecriture."""
    lignes = []
    if genre == "materiel_correction" and avant is not None:
        lignes.append({
            "champ": "materiel",
            "libelle": "Mat\u00e9riel",
            "valeur": _identite_materiel(contenu.get("asset_id"), avant),
            "contexte": True,
        })
    identifiant = "asset_id" if genre == "materiel_correction" else "id_externe"
    for champ, libelle_champ in CHAMPS[genre]:
        envoye = champ in contenu
        propose = _texte(contenu.get(champ))
        if avant is None:
            if envoye:
                lignes.append({"champ": champ, "libelle": libelle_champ, "valeur": propose})
            continue
        actuel = propose if champ == identifiant else _texte(avant.get(champ))
        lignes.append({"champ": champ, "libelle": libelle_champ, "valeur": propose if envoye else actuel, "avant": actuel})
    return lignes


def _recapitulatif_besoin_correction(contenu: dict, avant: dict | None, contexte: dict | None) -> list[dict]:
    """Correction d'un besoin : uniquement les champs modifies (sans avant pour l'assistant ; avec avant/apres et salarie sur
    la carte)."""
    lignes = []
    if avant is not None and contexte is not None:
        lignes.append({"champ": "salarie", "libelle": CHAMPS_CONTEXTE["salarie"], "valeur": contexte.get("salarie")})
    for champ, libelle_champ in CHAMPS["besoins_correction"]:
        if champ not in contenu:
            continue
        propose = _texte(contenu.get(champ))
        if avant is None:
            lignes.append({"champ": champ, "libelle": libelle_champ, "valeur": propose})
        else:
            lignes.append({"champ": champ, "libelle": libelle_champ, "avant": _texte(avant.get(champ)), "valeur": propose})
    return lignes


def _recapitulatif_avec_contexte(genre: str, contenu: dict, contexte: dict | None) -> list[dict]:
    """Besoin, statut de besoin, depart, cloture, remise ou non-restitution : les champs du contenu ; sur la carte (contexte
    relu par Kikan dans le perimetre de la personne, jamais renvoye a l'assistant), d'abord le salarie et, selon le genre, le
    besoin vise, le materiel et les besoins soldes. La
    situation de depart (statut, date de sortie actuelle) est dans le contenu (donc dans l'empreinte) et revue au clic
    (etat_attendu)."""
    lignes = []
    if contexte is not None:
        lignes = [{"champ": champ, "libelle": CHAMPS_CONTEXTE[champ], "valeur": contexte.get(champ)}
                  for champ in CONTEXTE_DE[genre] if champ not in CONTEXTE_FACULTATIF or contexte.get(champ)]
    # "apres" : valeurs que la carte montre telles que Kikan les ecrira, quand elles different de la demande.
    contenu = {**contenu, **((contexte or {}).get("apres") or {})}
    if genre == "echeances" and contenu.get("echeance") is None:
        contenu = {**contenu, "echeance": "Plus de suivi de renouvellement"}
    lignes += [{"champ": champ, "libelle": libelle_champ, "valeur": _texte(contenu.get(champ))}
               for champ, libelle_champ in CHAMPS[genre]]
    extra = _lignes_import_postes(contenu) if genre == "postes_import" else (
        _lignes_duplication_materiel(contenu) if genre == "materiel_duplication" else (
            suppressions.lignes_detail_lot(genre, contenu) if genre in suppressions.GENRES_LOTS else []
        )
    )
    extra += (contexte or {}).get("apercu") or []
    return lignes + extra


def recapitulatif(operation: str, contenu: dict, avant: dict | None = None, aujourd_hui: date | None = None,
                  pris: dict[str, str] | None = None, contexte: dict | None = None) -> list[dict]:
    """Tous les champs de l'operation, y compris ceux laisses vides (valeur null). avant = valeurs actuelles de l'element
    existant (carte de la personne seulement, jamais renvoyees a l'assistant) : valeur est alors celle que la fiche aura
    REELLEMENT apres l'ecriture ; une valeur proposee qui ne sera pas ecrite est marquee ignoree (avec la proposition).
    pris = champ -> motif neutre, valeur proposee deja portee par une autre fiche : _fill_user ne remplit pas le champ vide.
    Arrivee : les besoins souhaites suivent, une ligne chacun."""
    pris = pris or {}
    genre = genre_de(operation)
    if genre in ("corrections", "materiel_correction"):
        return _recapitulatif_correction(genre, contenu, avant)
    if genre == "besoins_correction":
        return _recapitulatif_besoin_correction(contenu, avant, contexte)
    if genre in GENRES_CONTEXTE:
        return _recapitulatif_avec_contexte(genre, contenu, contexte)
    effet = EFFETS.get(operation)
    lignes = []
    for champ, libelle_champ in CHAMPS[genre]:
        propose = _texte(contenu.get(champ))
        ligne = {"champ": champ, "libelle": libelle_champ, "valeur": propose}
        if avant is not None:
            actuel = propose if champ in CONSIGNES else _texte(avant.get(champ))
            apres, ignoree = _apres(effet, champ, propose, actuel)
            if effet == "remplir" and champ in pris and actuel is None and propose is not None:
                apres, ignoree = None, True
                ligne["motif"] = pris[champ]
            fige = FIGES.get(operation, {}).get(champ)
            if fige and propose is not None and propose != actuel:
                apres, ignoree = actuel, True
                ligne["motif"] = fige
            ligne.update(valeur=apres, avant=actuel)
            if ignoree:
                ligne.update(ignoree=True, propose=propose)
        lignes.append(ligne)
    if genre != "arrivees":
        return lignes
    statut = statut_a_la_creation(contenu.get("date_arrivee"), aujourd_hui or jour_local())
    return lignes + [{"champ": "statut", "libelle": "Statut à la création", "valeur": statut}] + _lignes_besoins(contenu)


IMPORT_APERCU_MAX = 25


def _lignes_duplication_materiel(contenu: dict) -> list[dict]:
    """Detail de tous les exemplaires a creer (jusqu'au plafond de 50, sans troncature)."""
    lignes: list[dict] = []
    for rang, ex in enumerate(contenu.get("exemplaires") or [], start=1):
        morceaux = [p for p in (ex.get("numero_serie"), ex.get("identifiant_interne")) if p]
        lignes.append({
            "champ": f"exemplaires.{rang - 1}",
            "libelle": f"Exemplaire #{rang}",
            "valeur": " / ".join(morceaux),
        })
    return lignes


def _lignes_import_postes(contenu: dict) -> list[dict]:
    """Detail des postes a creer (code et libelle) et des lignes refusees (avec motif), plafonne par carte."""
    lignes: list[dict] = []
    creations = contenu.get("creations") or []
    for rang, c in enumerate(creations[:IMPORT_APERCU_MAX]):
        code = c.get("code") or ""
        lib = c.get("libelle") or ""
        lignes.append({"champ": f"creations.{rang}", "libelle": f"Poste à créer {rang + 1}",
                       "valeur": f"{code} : {lib}" if code else lib})
    if len(creations) > IMPORT_APERCU_MAX:
        lignes.append({"champ": "creations.suite", "libelle": "Autres postes à créer",
                       "valeur": f"+ {len(creations) - IMPORT_APERCU_MAX} autres"})
    refus = contenu.get("refus_details") or []
    for rang, r in enumerate(refus[:IMPORT_APERCU_MAX]):
        num = r.get("ligne", rang + 1)
        ident = " : ".join(p for p in (r.get("code"), r.get("libelle")) if p) or f"ligne {num}"
        msg = r.get("message") or "refusée"
        lignes.append({"champ": f"refus.{rang}", "libelle": f"Ligne refusée {num}",
                       "valeur": f"{ident} ({msg})"})
    if len(refus) > IMPORT_APERCU_MAX:
        lignes.append({"champ": "refus.suite", "libelle": "Autres lignes refusées",
                       "valeur": f"+ {len(refus) - IMPORT_APERCU_MAX} autres"})
    return lignes


def libelle(operation: str, recap: list[dict] | None = None) -> str:
    """Libelle de la carte : une liaison de salarie qui ne remplit aucun champ vide le dit."""
    if operation == "users.lier" and recap is not None and not any(
            l["champ"] != "id_externe" and l.get("avant") != l["valeur"] for l in recap):
        return LIER_SANS_MODIFIER
    return OPERATIONS.get(operation, operation)


@dataclass(frozen=True)
class Verdict:
    """Issue d'un clic : code HTTP, nouveau statut (None = inchange) et motif d'annulation eventuel."""
    code: int
    statut: str | None = None
    motif: str | None = None


OK = Verdict(200)


def verdict_clic(*, statut: str, expire_le: datetime, maintenant: datetime, jti_confirmation: str, jti_session: str | None,
                 delegation_active: bool, empreinte_stockee: str, empreinte_envoyee: str, empreinte_recalculee: str,
                 droit_present: bool) -> Verdict:
    """Controles du clic, dans l'ordre (le compte a deja ete verifie : sinon 404 sans rien changer).

    409 deja traitee ; 410 expiree ; 409 + annulee si la session, la delegation ou l'empreinte ne correspondent plus ;
    403 + annulee si le droit a ete retire. Le perimetre et le resultat de l'execution sont controles ensuite."""
    if statut == "expiree":
        return Verdict(410)
    if statut != "en_attente":
        return Verdict(409)
    if maintenant >= expire_le:
        return Verdict(410, "expiree")
    if not jti_session or jti_session != jti_confirmation:
        return Verdict(409, "annulee", "session_fermee")
    if not delegation_active:
        return Verdict(409, "annulee", "delegation_terminee")
    if empreinte_envoyee != empreinte_stockee or empreinte_recalculee != empreinte_stockee:
        return Verdict(409, "annulee", "empreinte_differente")
    if not droit_present:
        return Verdict(403, "annulee", "droit_retire")
    return OK


def verdict_execution(resultat_simule: str, resultat_reel: str, message: str | None, *, id_attendu: int | None = None,
                      id_reel: int | None = None, etat_attendu: str | None = None, etat_reel: str | None = None) -> Verdict:
    """Le resultat reel doit etre celui que la personne a vu (creation, completion...), sur le meme element existant, dans
    la meme situation (etat_attendu : empreinte_etat memorisee a la simulation ; None pour une confirmation qui n'en a pas) ;
    sinon rien n'est ecrit."""
    meme_situation = etat_attendu is None or etat_reel == etat_attendu
    if resultat_reel == resultat_simule and (id_attendu is None or id_reel == id_attendu) and meme_situation:
        return OK
    if resultat_reel == "refuse" and message and "hors perimetre" in replier(message):  # accents et casse ignores
        return Verdict(404, "annulee", "perimetre_retire")
    return Verdict(409, "annulee", "situation_modifiee")


def statut_lu(statut: str, expire_le: datetime, maintenant: datetime) -> str:
    """Statut a montrer : une confirmation en attente dont le delai est passe est expiree (meme avant la purge)."""
    return "expiree" if statut == "en_attente" and maintenant >= expire_le else statut
