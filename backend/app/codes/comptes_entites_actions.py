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

"""Codes d'erreur des actions comptes/entites/jetons (comptes_entites_actions.py, issue #539, lot L16c)."""

CODES: dict[str, str] = {
    "Jeton introuvable": "jeton_introuvable",
    "Compte introuvable": "compte_introuvable",
    "Entité introuvable": "entite_introuvable",
    "situation modifiee": "confirmation_situation_modifiee",
    # L16h1 : revocation de jeton et desactivation de compte (comptes_entites_regles)
    (
        "Un jeton ne se révoque pas lui-même par l'API : la révocation terminerait la délégation qui porte la "
        "confirmation. Révoquez-le à l'écran Intégrations, ou terminez la délégation."
    ): "jeton_auto_revocation_interdite",
    "Jeton déjà révoqué": "jeton_deja_revoque",
    "Compte déjà désactivé": "compte_deja_desactive",
}
