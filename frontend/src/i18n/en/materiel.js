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
// Domaine "materiel" : cles "materiel.*" seulement, un fichier par lot d'interface (pas de conflit entre lots en parallele).
export default {
  // Duplicating an item into N copies (issue #554).
  "materiel.dupliquer.bouton": "Duplicate…",
  "materiel.dupliquer.titre": "Duplicate {id}",
  "materiel.dupliquer.nombre.libelle": "Number of copies",
  "materiel.dupliquer.nombre.aide": "From 1 to {max}. The rows below adjust.",
  "materiel.dupliquer.copie.titre": "Copied from {id}",
  "materiel.dupliquer.copie.contenu": "Type, brand, model, purchase date, warranty end, entity. Status: in stock.",
  "materiel.dupliquer.non_copie.titre": "Not copied (specific to each copy)",
  "materiel.dupliquer.non_copie.contenu": "Serial number, internal ID, external ID, renewal due date, assignment, history, tickets.",
  "materiel.dupliquer.notes.libelle": "Also copy the notes",
  "materiel.dupliquer.notes.aide": "Unticked by default: a note may contain personal information.",
  "materiel.dupliquer.tableau.legende": "One serial number or internal ID per row. Scan a code then press Enter: the cursor moves to the next row.",
  "materiel.dupliquer.colonne.rang": "No.",
  "materiel.dupliquer.colonne.serie": "Serial number",
  "materiel.dupliquer.colonne.interne": "Internal ID (optional)",
  "materiel.dupliquer.champ.serie": "Serial number, row {n}",
  "materiel.dupliquer.champ.interne": "Internal ID, row {n}",
  "materiel.dupliquer.erreurs.titre.one": "{n} row to fix",
  "materiel.dupliquer.erreurs.titre.other": "{n} rows to fix",
  "materiel.dupliquer.erreurs.corps": "Nothing is created until every row is valid: all or nothing.",
  "materiel.dupliquer.creer.one": "Create the item",
  "materiel.dupliquer.creer.other": "Create the {n} items",
  "materiel.dupliquer.annuler": "Cancel",
  "materiel.dupliquer.succes.one": "{n} item created.",
  "materiel.dupliquer.succes.other": "{n} items created.",
  "materiel.dupliquer.filtre": "New items ({n})",
};
