# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Codes d'erreur des postes et demandes de poste (routers/postes.py, issue #539, lot L16)."""
import re

CODES: dict[str, str] = {
    # 404 / 403 neutres
    "Poste introuvable": "poste_introuvable",
    "Demande introuvable": "demande_introuvable",
    (
        "Vous ne pouvez pas traiter votre propre demande (y compris celle d'un jeton que vous avez créé "
        "ou délégué) : un autre compte informatique doit le faire"
    ): "droits_insuffisants",
    # Validation des champs poste et demande
    "Refus inattendu : consultez le journal du serveur": "postes_refus_inattendu",
    "Libellé : texte attendu": "poste_libelle_texte_attendu",
    "Libellé : caractères de contrôle refusés": "poste_libelle_caracteres_controle",
    "Libellé : obligatoire": "poste_libelle_obligatoire",
    "Libellé : 100 caractères maximum": "poste_libelle_trop_long",
    "Code : texte attendu": "poste_code_texte_attendu",
    "Code : caractères de contrôle refusés": "poste_code_caracteres_controle",
    "Code : obligatoire": "poste_code_obligatoire",
    "Code : 30 caractères maximum": "poste_code_trop_long",
    "Code invalide : majuscules, chiffres et - seulement, 30 caractères au plus": "poste_code_format_invalide",
    "Code impossible à proposer depuis ce libellé : saisissez-le": "poste_code_non_proposable",
    "Alias : liste attendue": "poste_alias_liste_attendue",
    "Alias : texte attendu": "poste_alias_texte_attendu",
    "Alias : caractères de contrôle refusés": "poste_alias_caracteres_controle",
    "Alias : obligatoire": "poste_alias_obligatoire",
    "Alias : 50 caractères maximum": "poste_alias_trop_long",
    "Alias : 20 au plus": "poste_alias_trop_nombreux",
    "Motif : texte attendu": "poste_motif_texte_attendu",
    "Motif : caractères de contrôle refusés": "poste_motif_caracteres_controle",
    "Motif : 200 caractères maximum": "poste_motif_trop_long",
    "Commentaire : texte attendu": "poste_commentaire_texte_attendu",
    "Commentaire : caractères de contrôle refusés": "poste_commentaire_caracteres_controle",
    "Commentaire : 200 caractères maximum": "poste_commentaire_trop_long",
    # Changement de code et resolution
    "Le nouveau code est identique au code actuel": "poste_code_identique",
    "Confirmation requise : indiquez le nombre de salariés annonce par l'aperçu": (
        "poste_changement_code_confirmation_requise"
    ),
    "Poste inconnu ou désactivé : choisissez un poste de la liste (Paramétrage > Postes)": "poste_inconnu_ou_desactive",
    # Demandes d'ajout de poste
    "Trop de demandes en attente : attendez leur traitement avant d'en faire une autre": "poste_trop_de_demandes",
    "Une demande est déjà en attente pour ce libellé": "poste_demande_deja_en_attente",
    "Demande déjà traitée": "poste_demande_deja_traitee",
    "Paramètre hors bornes": "poste_plafond_hors_bornes",
    # Import CSV des postes
    "Transmettre le fichier (fichier) ou son texte (contenu), l'un des deux": "postes_import_source_requise",
    "Le fichier a changé depuis la simulation : simulez de nouveau": "postes_import_fichier_modifie",
    "Fichier mal transmis (base64 invalide)": "postes_import_base64_invalide",
    "Fichier trop gros : 400000 octets au plus": "postes_import_octets_trop_gros",
    "Fichier vide": "fichier_vide",
    "Fichier trop gros : 200000 caractères au plus": "postes_import_caracteres_trop_gros",
    "En-tête attendue : code;libelle;alias": "postes_import_entete_invalide",
    "Trop de lignes : 1000 au plus": "postes_import_trop_de_lignes",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Code déjà utilisé par le poste [A-Z0-9-]+$"), "poste_code_deja_utilise"),
    (re.compile(r'^"[^"]+" est déjà porté par le poste [A-Z0-9-]+$'), "poste_nom_deja_porte"),
    (re.compile(r"^Le nombre de salariés concernés a changé \(\d+\) : confirmez de nouveau$"), "poste_salaries_modifies"),
    (re.compile(r"^Fichier illisible : .+$", re.DOTALL), "postes_import_fichier_illisible"),
    (re.compile(r"^Ce poste existe déjà : .+ \([A-Z0-9-]+\)$", re.DOTALL), "poste_existe_deja"),
)
