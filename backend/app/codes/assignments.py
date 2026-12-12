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

"""Codes d'erreur des remises et echanges (routers/assignments.py, issue #539, lot L16)."""
import re

CODES: dict[str, str] = {
    # 404 / 403 neutres (memes codes hors perimetre et ressource inexistante)
    "Affectation introuvable": "affectation_introuvable",
    "Ce matériel n'est détenu par aucun salarié": "materiel_sans_detenteur",
    "Document scellé introuvable": "document_scelle_introuvable",
    (
        "La création d'une remise est réservée à l'informatique : dans l'interface, ou par un assistant dont la "
        "personne valide la demande"
    ): "droits_insuffisants",
    # Remise et echange
    "Ce salarié est sorti : aucun matériel ne peut lui être remis": "remise_salarie_sorti",
    "Au moins un actif est requis": "remise_actif_requis",
    "Besoin inconnu ou d'un autre salarié": "besoin_inconnu_ou_autre_salarie",
    "Charte inconnue ou archivée": "charte_inconnue_ou_archivee",
    "Aucune charte ne s'applique à ce salarié": "aucune_charte_applicable",
    "L'échange concerne un salarié en poste (statut actif)": "echange_salarie_non_actif",
    "Un même matériel ne peut pas être remis et restitué dans le même échange": "echange_meme_materiel",
    "Les accès applicatifs ont changé depuis l'affichage : rechargez l'écran avant de signer": "remise_acces_modifies",
    "Cette remise est déjà signée": "remise_deja_signee",
    "Cette remise ne peut plus être signée : tout ou partie du matériel a déjà été restitué ou modifié": (
        "remise_non_signable_materiel_modifie"
    ),
    "Intégrité du document non vérifiée (empreinte différente)": "document_integrite_non_verifiee",
    # Signature manuscrite (signature_image.py)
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
    (re.compile(r"^Actif -?\d+ introuvable$"), "actif_introuvable"),
    (re.compile(r"^Actif -?\d+ déjà affecté$"), "actif_deja_affecte"),
    (re.compile(r"^Actif -?\d+ réformé : il ne peut pas être remis$"), "actif_reforme_remise_impossible"),
    (re.compile(r"^Matériel .+ non restitué : il ne peut pas être remis$", re.DOTALL), "materiel_non_restitue_remise_impossible"),
    (re.compile(r"^Le matériel -?\d+ n'est pas détenu par ce salarié$"), "materiel_non_detenu_par_salarie"),
    (re.compile(r"^Le besoin -?\d+ est déjà clos$"), "besoin_deja_clos"),
    (re.compile(r"^Deux devenirs différents pour le matériel -?\d+$"), "echange_devenirs_contradictoires"),
)
