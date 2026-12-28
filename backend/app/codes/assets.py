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

"""Codes d'erreur du parc materiel (routers/assets.py, issue #539, lot L16)."""

CODES: dict[str, str] = {
    # 404 / 403 neutres (alignes avec scope.py)
    "Actif introuvable": "actif_introuvable",
    "Entité hors de votre périmètre": "entite_hors_perimetre",
    "Une entité de votre périmètre est requise": "entite_perimetre_requise",
    # Saisie et cycle de vie du materiel
    "Entité inconnue": "entite_inconnue",
    "Le statut affecté, rendu ou non restitué s'obtient par les parcours dédiés": "materiel_statut_parcours_dedies",
    "Cet actif est affecté : il se libère par la restitution du salarié": "materiel_affecte_liberation_par_restitution",
    "Cet actif est non restitué : son statut ne peut pas être modifié manuellement": "materiel_non_restitue_statut_fige",
    # Minimum d'informations (regles_materiel.py)
    "Champs obligatoires manquants : type": "materiel_type_manquant",
    "Champs obligatoires manquants : numéro de série ou identifiant interne": "materiel_identifiant_manquant",
    "Champs obligatoires manquants : type ; numéro de série ou identifiant interne": (
        "materiel_type_et_identifiant_manquants"
    ),
    # Duplication (duplication_materiel.py, routers/assets_duplication.py)
    "Ce matériel n'a pas de type : complétez-le avant de le dupliquer.": "duplication_source_sans_type",
    "Une valeur vient d'être utilisée par une autre saisie : relancez la duplication.": "duplication_valeur_prise",
    # Correction assistant (materiel_correction_api.py, issue #758 ligne 4)
    "Fiche close : un matériel réformé ou non restitué ne peut pas être corrigé par un assistant": (
        "materiel_correction_fiche_close"
    ),
    "Seul un matériel au statut rendu peut être remis en stock par un assistant": (
        "materiel_correction_remise_en_stock_rendu_seul"
    ),
    "Valeur hors referentiel : type": "materiel_type_hors_referentiel",
}
