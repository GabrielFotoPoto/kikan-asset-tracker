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

"""Codes d'erreur des preparations d'echange et de restitution (#745)."""
import re

CODES: dict[str, str] = {
    "Préparation introuvable": "preparation_introuvable",
    "Opération réservée au service informatique": "preparation_reservee_informatique",
    "Au moins un nouveau matériel est requis": "preparation_nouveau_requis",
    "Au moins un ancien matériel est requis": "preparation_ancien_requis",
    "Au moins un matériel à restituer est requis": "preparation_restitution_requis",
    "preparation_situation_modifiee : la situation a changé depuis la préparation": "preparation_situation_modifiee",
    "Cette préparation a déjà été signée ou annulée": "preparation_deja_traitee",
    "Cette préparation a expiré": "preparation_expiree",
    "Cette préparation est déjà close": "preparation_deja_close",
    "Cet actif est visé par une préparation à signer (annulez-la d'abord).": "materiel_vise_par_preparation_active",
    "Visé par une préparation à signer": "materiel_vise_par_preparation_active",
}

MOTIFS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^Un matériel sélectionné figure déjà dans la préparation #\d+ en attente de signature$"), "preparation_doublon_materiel"),
    (re.compile(r"^Devenir invalide pour le matériel \d+$"), "preparation_devenir_invalide"),
    (re.compile(r"^Deux devenirs différents pour le matériel \d+$"), "echange_deux_devenirs_materiel"),
    (re.compile(r"^Matériel \d+ déjà affecté$"), "actif_deja_affecte"),
    (re.compile(r"^Matériel \d+ réformé : il ne peut pas être remis$"), "actif_reforme"),
    (re.compile(r"^Matériel \d+ non restitué : il ne peut pas être remis$"), "actif_non_restitue"),
    (re.compile(r"^Le matériel \d+ n'est pas détenu par ce salarié$"), "materiel_non_detenu"),
]
