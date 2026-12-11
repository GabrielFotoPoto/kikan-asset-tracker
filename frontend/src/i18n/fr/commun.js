/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */
// Textes communs a tout ecran (boutons et mots courants). Cles "commun.*". Pas de nouvelle cle ici pendant les lots d'interface
// en parallele : chaque lot garde ses propres cles dans son domaine, quitte a repeter un mot ; on factorise ensuite.
export default {
  "commun.annuler": "Annuler",
  "commun.enregistrer": "Enregistrer",
  "commun.fermer": "Fermer",
  "commun.supprimer": "Supprimer",
  "commun.modifier": "Modifier",
  "commun.ajouter": "Ajouter",
  "commun.rechercher": "Rechercher",
  "commun.chargement": "Chargement...",
  "commun.oui": "Oui",
  "commun.non": "Non",
  "commun.resultats.one": "{n} résultat",
  "commun.resultats.other": "{n} résultats",
};
