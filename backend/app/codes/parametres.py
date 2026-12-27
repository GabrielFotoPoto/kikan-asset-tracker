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

"""Codes d'erreur du parametrage (issue #539, lots L17, L16f et L16h3)."""
import re

CODES: dict[str, str] = {
    "Aucun logo": "logo_absent",
    "Aucune autorité de temps n'est configurée (KIKAN_TSA_URL)": "tsa_non_configuree",
    "Aucune valeur à fusionner": "fusion_aucune_valeur",
    "Catégorie introuvable": "categorie_introuvable",
    "Coût introuvable": "cout_introuvable",
    "Dimensions trop petites": "logo_dimensions_trop_petites",
    "Format attendu : PNG ou JPEG": "logo_format_invalide",
    "Image illisible": "logo_illisible",
    "Image trop volumineuse (300 Ko maximum)": "logo_trop_volumineux",
    "Image trop volumineuse après traitement": "logo_trop_volumineux_apres_traitement",
    "La durée proposée par défaut ne peut pas dépasser la durée maximale d'un jeton.": "durees_jetons_assistant_coherence_defaut_max",
    "La marque est obligatoire": "marque_obligatoire",
    "Le nom est obligatoire": "nom_obligatoire",
    "Les durées de connexion ont été modifiées entre-temps : réessayez.": "durees_connexion_conflit_modification",
    "Les durées des jetons et de l'assistant ont été modifiées entre-temps : réessayez.": "durees_jetons_assistant_conflit_modification",
    "Liste de paramétrage inconnue": "parametrage_liste_inconnue",
    "Type inconnu : ajoutez-le d'abord dans l'onglet Types": "type_materiel_inconnu",
    "Type inconnu : ajoutez-le d'abord dans les types de matériel": "type_materiel_inconnu",
    "Une exception vise un modèle précis : indiquez la marque et le modèle (ou ni l'un ni l'autre)": "exception_marque_modele_incoherents",
    "Une gamme ne peut pas dépasser 40 caractères": "gamme_trop_longue",
    "Une nature avec ce code existe déjà": "ticket_nature_code_existant",
    "Élément introuvable": "element_introuvable",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Déjà présent : .+$", re.DOTALL), "element_deja_present"),
    (re.compile(r"^Le nombre de salariés du service a changé \(\d+\) : confirmez de nouveau$"), "service_salaries_modifies"),
    (re.compile(r"^Dimensions trop grandes \(maximum \d+ x \d+ pixels\)$"), "logo_dimensions_trop_grandes"),
    (
        re.compile(
            r"^Suppression impossible : \d+ accès attribué\(s\) utilisent encore cette application\. "
            r"Désactivez l'application \(actif = non\) plutôt que de la supprimer\.$"
        ),
        "suppression_application_utilisee",
    ),
    (
        re.compile(r"^Un essai a eu lieu depuis moins de \d+ s \(ou est en cours\) : patientez$"),
        "horodatage_essai_trop_rapproche",
    ),
    (
        re.compile(r"^Nombre de jours pour les sortis récents hors bornes \(\d+ à \d+ jours\)$"),
        "accueil_jours_sortis_hors_bornes",
    ),
)
