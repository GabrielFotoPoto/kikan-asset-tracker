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

"""Codes d'erreur des arrivees et corrections de fiches salaries (arrivees.py, issue #539, lot L16c)."""

CODES: dict[str, str] = {
    # 403 / 404 neutres (entite inconnue ou hors perimetre -> meme code)
    "Une entité du périmètre du jeton est requise": "entite_perimetre_jeton_requise",
    "Entité hors périmètre du jeton": "entite_hors_perimetre_jeton",
    "Salarié introuvable": "salarie_introuvable",
    # Validation et conflits
    "Identifiant externe déjà utilisé": "id_externe_deja_utilise",
    "Le nom et le prénom ne peuvent pas être vides": "arrivee_nom_prenom_requis",
    (
        "Un salarié porte déjà ce nom et ce prénom : envoyer homonyme = creer pour créer une autre fiche, "
        "ou lier la fiche existante par PUT /v1/users/{id_externe}"
    ): "arrivee_homonyme_detecte",
    (
        "E-mail ou matricule d'un salarié qui a un compte Kikan : à modifier dans l'interface, pas par l'API"
    ): "salarie_compte_identifiant_interface_uniquement",
    "Ce statut ne se change pas ici : le départ et la sortie suivent leur propre parcours": (
        "arrivee_statut_parcours_dedie"
    ),
    # L16h1 : referentiel, unicite (integration.DEJA_UTILISE) et acronyme
    "Valeur hors referentiel : service": "arrivee_service_hors_referentiel",
    "Valeur hors referentiel : code_poste": "arrivee_poste_hors_referentiel",
    "Matricule déjà utilisé": "matricule_deja_utilise",
    "E-mail déjà utilisé": "email_deja_utilise",
    "Numéro de série déjà utilisé": "numero_serie_deja_utilise",
    "Identifiant interne déjà utilisé": "identifiant_interne_deja_utilise",
    "L'acronyme doit comporter exactement 3 lettres": "acronyme_trois_lettres_requis",
}
