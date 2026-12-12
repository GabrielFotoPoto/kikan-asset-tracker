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

"""Codes d'erreur des departs et restitutions (routers/lifecycle.py, issue #539, lot L16)."""
import re

CODES: dict[str, str] = {
    # 404 / 403 neutres
    "Utilisateur introuvable": "utilisateur_introuvable",
    "Droits insuffisants pour déclarer un départ": "droits_insuffisants",
    (
        "La clôture d'un départ est réservée à une personne : dans l'interface, ou par un assistant dont la "
        "personne valide la demande"
    ): "droits_insuffisants",
    (
        "Le constat de non-restitution est réservé à l'informatique : dans l'interface, ou par un assistant "
        "dont la personne valide la demande"
    ): "droits_insuffisants",
    # Depart, restitution et non-restitution
    "Aucun matériel à restituer pour ce salarié": "restitution_aucun_materiel",
    "Ce salarié est déjà sorti : son départ ne peut pas être redéclaré": "depart_salarie_deja_sorti",
    "Le salarié doit être en cours de départ pour être clôturé": "depart_cloture_salarie_non_en_depart",
    "Le salarié doit être en cours de départ": "depart_salarie_non_en_depart",
    "Motif invalide : doit être parmi perte, vol, destruction, litige, autre": "non_restitution_motif_invalide",
    "Matériel non détenu par ce salarié ou déjà traité": "materiel_non_detenu_ou_deja_traite",
    # Signature manuscrite (partagee avec assignments.py)
    "Format attendu : PNG": "signature_format_png_attendu",
    "Signature manquante": "signature_manquante",
    "Image de signature trop volumineuse": "signature_image_trop_volumineuse",
    "Image de signature illisible": "signature_image_illisible",
    "Dimensions de la signature trop grandes": "signature_dimensions_trop_grandes",
    "Dimensions de la signature trop petites": "signature_dimensions_trop_petites",
    "Signature vide ou trop courte": "signature_vide_ou_trop_courte",
    "L'acceptation du document est requise": "signature_acceptation_requise",
    "La signature manuscrite est obligatoire": "signature_manuscrite_obligatoire",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"^Impossible de clôturer : il reste \d+ matériel\(s\) affecté\(s\)$"),
        "depart_cloture_materiel_restant",
    ),
)
