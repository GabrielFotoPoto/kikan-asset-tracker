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
  // Duplication d'un materiel en N exemplaires (issue #554).
  "materiel.dupliquer.bouton": "Dupliquer…",
  "materiel.dupliquer.titre": "Dupliquer {id}",
  "materiel.dupliquer.nombre.libelle": "Nombre d'exemplaires",
  "materiel.dupliquer.nombre.aide": "De 1 à {max}. Les lignes ci-dessous s'adaptent.",
  "materiel.dupliquer.copie.titre": "Copié de {id}",
  "materiel.dupliquer.copie.contenu": "Type, marque, modèle, date d'achat, fin de garantie, entité. Statut : en stock.",
  "materiel.dupliquer.non_copie.titre": "Non copié (propre à chaque exemplaire)",
  "materiel.dupliquer.non_copie.contenu": "N° de série, id interne, id externe, échéance de renouvellement, affectation, historique, tickets.",
  "materiel.dupliquer.notes.libelle": "Copier aussi les notes",
  "materiel.dupliquer.notes.aide": "Décoché par défaut : une note peut contenir des informations personnelles.",
  "materiel.dupliquer.tableau.legende": "Un numéro de série ou un id interne par ligne. Scannez un code puis Entrée : le curseur passe à la ligne suivante.",
  "materiel.dupliquer.colonne.rang": "N°",
  "materiel.dupliquer.colonne.serie": "N° de série",
  "materiel.dupliquer.colonne.interne": "Id interne (facultatif)",
  "materiel.dupliquer.champ.serie": "N° de série, ligne {n}",
  "materiel.dupliquer.champ.interne": "Id interne, ligne {n}",
  "materiel.dupliquer.erreurs.titre.one": "{n} ligne à corriger",
  "materiel.dupliquer.erreurs.titre.other": "{n} lignes à corriger",
  "materiel.dupliquer.erreurs.corps": "Rien n'est créé tant que toutes les lignes ne sont pas valides : tout ou rien.",
  "materiel.dupliquer.creer.one": "Créer le matériel",
  "materiel.dupliquer.creer.other": "Créer les {n} matériels",
  "materiel.dupliquer.annuler": "Annuler",
  "materiel.dupliquer.succes.one": "{n} matériel créé.",
  "materiel.dupliquer.succes.other": "{n} matériels créés.",
  "materiel.dupliquer.filtre": "Nouveaux matériels ({n})",
};
