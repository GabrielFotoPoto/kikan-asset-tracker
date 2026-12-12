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

"""Codes d'erreur du service remise_service.py (issue #539, lot L16c).

Les 4 messages dynamiques (f-strings sur actif introuvable, deja affecte, reforme ou non restitue)
sont deja couverts par les MOTIFS de app/codes/assignments.py.
"""

CODES: dict[str, str] = {
    "Besoin inconnu ou d'un autre salarié": "besoin_inconnu_ou_autre_salarie",
    "Charte inconnue ou archivée": "charte_inconnue_ou_archivee",
    "Au moins un actif est requis": "remise_actif_requis",
    "Matériel non détenu par ce salarié ou déjà traité": "materiel_non_detenu_ou_deja_traite",
    "Document scellé introuvable": "document_scelle_introuvable",
    "Intégrité du document non vérifiée (empreinte différente)": "document_integrite_non_verifiee",
    # L16h1 : motif de non-restitution (remise_service.MOTIF_INVALIDE)
    "Motif invalide : doit être parmi perte, vol, refus_de_restituer, salarie_injoignable, autre": (
        "remise_motif_non_restitution_invalide"
    ),
}
