# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini).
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

"""Codes d'erreur de la source d'inventaire et de vulnerabilites (edr_socle.py, edr_import.py)."""

import re

CODES: dict[str, str] = {
    "Format de réglages invalide": "edr_reglages_format_invalide",
    "actif doit être un booléen": "edr_reglage_actif_booleen",
    "mode doit valoir 'csv' ou 'api'": "edr_reglage_mode_invalide",
    "types_materiel_suivis_ids doit être une liste d'identifiants entiers positifs": "edr_reglage_types_invalides",
    "Un ou plusieurs types de matériel choisis sont introuvables": "edr_reglage_type_inconnu",
    "correspondance_ou doit contenir au plus 100 règles": "edr_reglage_correspondance_ou_trop_de_regles",
    "Règle de correspondance OU invalide": "edr_reglage_correspondance_ou_invalide",
    "Motif d'unité d'organisation invalide": "edr_reglage_correspondance_ou_invalide",
    "Motif d'unité d'organisation vide ou trop long (255 caractères maximum)": "edr_reglage_correspondance_ou_longueur",
    "Doublon d'unité d'organisation dans la correspondance": "edr_reglage_correspondance_ou_doublon",
    "Une baisse de la conservation des machines EDR disparues se fait à l'écran.": "edr_conservation_baisse_ecran",
    "Le fichier CSV EDR est vide.": "edr_import_fichier_vide",
    "Fichier CSV EDR trop volumineux.": "edr_import_fichier_trop_volumineux",
    "Le fichier CSV EDR contient un caractère nul interdit.": "edr_import_caractere_nul",
    "Encodage du fichier CSV EDR invalide (UTF-8 ou Windows-1252 attendu).": "edr_import_encodage_invalide",
    "Fichier CSV EDR illisible ou mal formé.": "edr_import_csv_mal_forme",
    "Trop de colonnes dans le fichier CSV EDR.": "edr_import_trop_de_colonnes",
    "Colonnes obligatoires manquantes dans le fichier CSV EDR (id_edr et nom_hote requises).": "edr_import_colonnes_obligatoires",
    "Le fichier ou les machines EDR ont changé depuis l'aperçu : refaites l'aperçu.": "edr_import_apercu_perime",
    "Le fichier réduit fortement le cliché EDR : confirmez explicitement les disparitions.": "edr_import_confirmation_requise",
    "Choisissez une source EDR existante ou donnez un nom de source.": "edr_import_source_requise",
    "Source EDR introuvable.": "edr_source_introuvable",
    "Source EDR désactivée": "edr_source_desactivee",
    "Ce nom de source EDR est déjà utilisé.": "edr_source_nom_pris",
    "Cette source EDR n'est pas en mode CSV.": "edr_source_mode_non_csv",
    "Fichier EDR : encodage base64 invalide.": "edr_import_base64_invalide",
    "Trop d'imports CSV EDR dans l'heure : réessayez plus tard.": "edr_import_trop_d_appels",
    "url_api doit être une chaîne de caractères": "edr_reglage_url_api_invalide",
    "Adresse API EDR invalide : HTTPS obligatoire (https://serveur)": "edr_reglage_url_api_invalide",
    "KIKAN_EDR_HOTE_AUTORISE doit être configuré pour enregistrer une adresse API EDR": "edr_reglage_hote_autorise_absent",
    "L'adresse API EDR ne correspond pas à l'hôte autorisé (KIKAN_EDR_HOTE_AUTORISE)": "edr_reglage_hote_non_autorise",
    "Adresse de serveur API EDR non autorisée": "edr_reglage_hote_refuse",
    "lire_cves doit être un booléen": "edr_reglage_lire_cves_booleen",
    "lire_logiciels doit être un booléen": "edr_reglage_lire_logiciels_booleen",
    "Au moins une partie (CVE ou logiciels) doit rester active": "edr_reglage_aucune_partie_active",
    "La source EDR n'est pas en mode API.": "edr_api_mode_non_api",
    "Hôte API EDR absent ou différent de KIKAN_EDR_HOTE_AUTORISE.": "edr_api_hote_non_autorise",
    "Configuration API EDR incomplète (adresse ou identifiants d'environnement manquants).": "edr_api_configuration_incomplete",
    "Une synchronisation API EDR est déjà en cours : réessayez dans quelques instants.": "edr_api_synchro_en_cours",
    "Service de synchronisation API EDR momentanément indisponible : réessayez plus tard.": "edr_api_synchro_indisponible",
    "Trop de tests de connexion API EDR dans l'heure : réessayez plus tard.": "edr_api_test_trop_d_appels",
    "Trop de synchronisations API EDR dans l'heure : réessayez plus tard.": "edr_api_synchro_trop_d_appels",
    "L'alerte confirmée (code, disparues et actives) est requise pour confirmer.": "edr_api_alerte_requise",
    "L'alerte a changé. Relisez-la avant de confirmer.": "edr_api_alerte_changee",
    "La conservation du suivi et des décisions EDR ne peut pas être inférieure à la conservation des machines disparues.": "edr_reglage_conservation_suivi_trop_courte",
    "Source EDR désactivée.": "edr_source_desactivee",
    "Seules les nouvelles machines peuvent être acceptées pour le moment.": "edr_changement_genre_non_accepte",
    "Ce genre de proposition ne peut pas être accepté.": "edr_changement_genre_non_accepte",
    "Une série, un rattachement ou un conflit doit être accepté un par un.": "edr_changement_unitaire_seulement",
    "Choisissez la fiche à rattacher pour résoudre le conflit.": "edr_changement_fiche_requise",
    "Choisissez la fiche à rattacher.": "edr_changement_fiche_requise",
    "Aucune fiche candidate pour résoudre ce conflit.": "edr_changement_aucun_candidat",
    "La fiche choisie ne fait pas partie des candidats.": "edr_changement_candidat_invalide",
    "Ligne en double dans la demande d'acceptation.": "edr_changement_ligne_doublon",
    "Type de matériel requis.": "edr_changement_type_requis",
    "Type de matériel inconnu ou inactif.": "edr_changement_type_invalide",
    "Entité requise.": "edr_changement_entite_requise",
    "Entité inconnue.": "edr_changement_entite_inconnue",
    "Un conflit ne peut pas être accepté en lot.": "edr_changement_conflit_en_lot",
    "Genre de proposition inconnu.": "edr_changement_genre_inconnu",
    "Ligne en double dans la demande.": "edr_changement_ligne_doublon",
    "La proposition a changé depuis l'affichage : rechargez la liste.": "edr_changement_proposition_modifiee",
    "Trop d'acceptations de changements EDR dans l'heure : réessayez plus tard.": "edr_changement_acceptation_trop_d_appels",
    "Trop de décisions sur les changements EDR dans l'heure : réessayez plus tard.": "edr_changement_decision_trop_d_appels",
    "Le complément marque et modèle nécessite le mode API EDR.": "edr_changement_marque_mode_api_requis",
    "Le complément marque et modèle s'applique uniquement aux nouvelles machines.": "edr_changement_marque_nouvelles_seulement",
    "Limite de débit de l'API EDR atteinte (HTTP 429) : aucune fiche créée dans ce paquet. Réessayez plus tard ou décochez « Compléter marque et modèle ».": "edr_changement_marque_edr_429",
    "API EDR injoignable ou en erreur : aucune fiche créée dans ce paquet. Réessayez ou décochez « Compléter marque et modèle ».": "edr_changement_marque_edr_injoignable",
    "suivre_dernier_utilisateur doit être un booléen": "edr_reglage_actif_booleen",
    "Au plus 50 motifs de comptes ignorés sont autorisés": "edr_comptes_ignores_trop_nombreux",
    "Motif de compte ignoré invalide (64 caractères max, exact ou préfixe terminé par *, sans expression régulière)": "edr_compte_ignore_invalide",
    "Confirmez l'information préalable des salariés avant d'activer le suivi du dernier utilisateur.": "edr_dernier_utilisateur_confirmation_requise",
    "L'activation du suivi du dernier utilisateur se fait uniquement à l'écran, après confirmation de l'information préalable des salariés.": "edr_dernier_utilisateur_ecran_seulement",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Réglage non pris en charge : .+$"), "edr_reglage_inconnu"),
    (re.compile(r"^[a-z_]+ doit être un entier entre [0-9]+ et [0-9]+$"), "edr_reglage_hors_bornes"),
    (re.compile(r"^Trop de colonnes dans le fichier CSV EDR \(ligne [0-9]+\)\.$"), "edr_import_trop_de_colonnes"),
    (re.compile(r"^Trop de lignes dans le fichier CSV EDR \(ligne [0-9]+\)\.$"), "edr_import_trop_de_lignes"),
    (re.compile(r"^Trop de machines dans le fichier CSV EDR \(ligne [0-9]+\)\.$"), "edr_import_trop_de_machines"),
    (
        re.compile(r"^Une cellule du fichier CSV EDR dépasse la taille maximale autorisée \(ligne [0-9]+\)\.$"),
        "edr_import_cellule_trop_longue",
    ),
    (
        re.compile(r"^Cellule commençant par une formule interdite \(=, \+, - ou @\) dans le fichier CSV EDR \(ligne [0-9]+\)\.$"),
        "edr_import_formule_interdite",
    ),
    (
        re.compile(r"^Identifiant id_edr ou nom_hote manquant dans le fichier CSV EDR \(ligne [0-9]+\)\.$"),
        "edr_import_id_manquant",
    ),
    (
        re.compile(r"^Caractère de contrôle interdit dans id_edr ou nom_hote dans le fichier CSV EDR \(ligne [0-9]+\)\.$"),
        "edr_import_caractere_controle",
    ),
    (
        re.compile(r"^Identifiant id_edr trop long dans le fichier CSV EDR \(ligne [0-9]+\)\.$"),
        "edr_import_id_trop_long",
    ),
    (
        re.compile(r"^Nom d'hôte trop long dans le fichier CSV EDR \(ligne [0-9]+\)\.$"),
        "edr_import_nom_hote_trop_long",
    ),
    (
        re.compile(r"^Date derniere_vue_le illisible dans le fichier CSV EDR \(ligne [0-9]+\)\.$"),
        "edr_import_date_invalide",
    ),
    (
        re.compile(r"^Date derniere_vue_le dans le futur dans le fichier CSV EDR \(ligne [0-9]+\)\.$"),
        "edr_import_date_futur",
    ),
    (
        re.compile(r"^Champs machine incohérents pour un même id_edr dans le fichier CSV EDR \(ligne [0-9]+\)\.$"),
        "edr_import_machine_conflit",
    ),
    (re.compile(r"^Trop de CVE dans le fichier CSV EDR \(ligne [0-9]+\)\.$"), "edr_import_trop_de_cves"),
    (re.compile(r"^Trop de logiciels dans le fichier CSV EDR \(ligne [0-9]+\)\.$"), "edr_import_trop_de_logiciels"),
    (
        re.compile(
            r"^Plafond de CVE par machine atteint \([0-9]+\) : "
            r"augmentez-le dans Paramétrage > Intégrations > Source EDR \(ou via PUT /v1/edr/reglages\)\.$"
        ),
        "edr_import_plafond_cves_par_machine",
    ),
    (
        re.compile(
            r"^Plafond total de CVE atteint \([0-9]+\) : "
            r"augmentez-le dans Paramétrage > Intégrations > Source EDR \(ou via PUT /v1/edr/reglages\)\.$"
        ),
        "edr_import_plafond_cves_total",
    ),
    (
        re.compile(
            r"^Plafond de logiciels par machine atteint \([0-9]+\) : "
            r"augmentez-le dans Paramétrage > Intégrations > Source EDR \(ou via PUT /v1/edr/reglages\)\.$"
        ),
        "edr_import_plafond_logiciels_par_machine",
    ),
    (re.compile(r"^[0-9]+ lignes au plus par acceptation\.$"), "edr_changement_trop_de_lignes"),
    (re.compile(r"^[0-9]+ lignes au plus avec le complément marque et modèle\.$"), "edr_changement_marque_trop_de_lignes"),
    (re.compile(r"^[0-9]+ lignes au plus par demande\.$"), "edr_changement_trop_de_lignes"),
    (re.compile(r"^Entre 1 et [0-9]+ décisions attendues\.$"), "edr_changement_trop_de_decisions"),
)
