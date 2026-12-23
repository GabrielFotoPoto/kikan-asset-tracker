# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Codes d'erreur du routeur des salaries (issue #539, lot L15)."""

CODES: dict[str, str] = {
    "La recherche de salariés se fait dans le navigateur : le terme ne doit pas figurer dans l'adresse": "recherche_salaries_dans_url_interdite",
    "Entité inconnue": "entite_inconnue",
    "Un salarié sorti ne peut pas être réactivé": "salarie_sorti_non_reactivable",
    "Le départ se déclare depuis la page Sorties (restitution du matériel)": "depart_depuis_page_sorties",
    "Utilisateur introuvable": "utilisateur_introuvable",
    "Le service de ce salarié vient de changer : rechargez la fiche": "fiche_service_modifie",
}
