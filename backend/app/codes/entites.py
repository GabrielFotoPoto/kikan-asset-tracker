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

"""Codes d'erreur des entites (routers/entites.py, hierarchie_entites.py, issue #539, lot L16)."""
import re

CODES: dict[str, str] = {
    # 404 / 403 neutres (alignes avec scope.py)
    "Entité introuvable": "entite_introuvable",
    "Entité hors de votre périmètre": "entite_hors_perimetre",
    "Une entité de votre périmètre est requise": "entite_perimetre_requise",
    "création d'entité réservée aux comptes à portée globale": "droits_insuffisants",
    # Saisie et hierarchie
    "Le code et le nom sont obligatoires": "entite_code_et_nom_obligatoires",
    "Une entité ne peut pas être son propre parent": "entite_propre_parent",
    "Cette parente créerait une boucle dans la hiérarchie des entités": "entite_boucle_hierarchie",
}

MOTIFS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Entité parente inconnue : .+$", re.DOTALL), "entite_parente_inconnue"),
)
