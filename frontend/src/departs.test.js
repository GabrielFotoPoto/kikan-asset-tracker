/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

import test from "node:test";
import assert from "node:assert/strict";
import { JOURS_SORTIS_RECENTS, estSortiRecent, separerDeparts, trierDeparts } from "./departs.js";

const AUJOURDHUI = new Date("2026-12-02T12:00:00Z");

test("JOURS_SORTIS_RECENTS vaut 90", () => {
  assert.equal(JOURS_SORTIS_RECENTS, 90);
});

test("trierDeparts filtre par defaut en_depart uniquement sans muter l'entree", () => {
  const input = [
    { id: 1, nom: "Actif", prenom: "A", statut: "actif", date_sortie: null },
    { id: 2, nom: "Prévu", prenom: "B", statut: "prevu", date_sortie: null },
    { id: 3, nom: "Sorti", prenom: "C", statut: "sorti", date_sortie: "2026-11-20" },
    { id: 4, nom: "Départ", prenom: "D", statut: "en_depart", date_sortie: "2026-12-10" },
  ];
  const res = trierDeparts(input, { aujourdhui: AUJOURDHUI });
  assert.deepEqual(res.map((u) => u.id), [4]);
  assert.equal(input.length, 4);
});

test("trierDeparts(statut='en_depart') trie par date croissante, sans date en fin", () => {
  const input = [
    { id: 4, nom: "Lointain", prenom: "D", statut: "en_depart", date_sortie: "2026-12-20" },
    { id: 5, nom: "SansDateDepart", prenom: "E", statut: "en_depart", date_sortie: null },
    { id: 6, nom: "Proche", prenom: "F", statut: "en_depart", date_sortie: "2026-11-30" },
  ];
  const res = trierDeparts(input);
  assert.deepEqual(res.map((u) => u.id), [6, 4, 5]);
});

test("estSortiRecent et trierDeparts(statut='sorti') : bornes exactes a 90 jours, sans date exclu", () => {
  // Reference 2026-12-02 : 90 jours avant = 2026-09-03 ; 91 jours avant = 2026-09-02
  const jourJ = { id: 1, nom: "JourJ", prenom: "A", statut: "sorti", date_sortie: "2026-12-02" };
  const exact90 = { id: 2, nom: "Exact90", prenom: "B", statut: "sorti", date_sortie: "2026-09-03" };
  const hors91 = { id: 3, nom: "Hors91", prenom: "C", statut: "sorti", date_sortie: "2026-09-02" };
  const ancien = { id: 4, nom: "Ancien", prenom: "D", statut: "sorti", date_sortie: "2025-05-01" };
  const sansDate = { id: 5, nom: "SansDate", prenom: "E", statut: "sorti", date_sortie: null };
  const dateInvalide = { id: 6, nom: "Invalide", prenom: "F", statut: "sorti", date_sortie: "2026-02-30" };
  const enDepart = { id: 7, nom: "Depart", prenom: "G", statut: "en_depart", date_sortie: "2026-12-02" };

  assert.equal(estSortiRecent(jourJ, { aujourdhui: AUJOURDHUI }), true);
  assert.equal(estSortiRecent(exact90, { aujourdhui: AUJOURDHUI }), true);
  assert.equal(estSortiRecent(hors91, { aujourdhui: AUJOURDHUI }), false);
  assert.equal(estSortiRecent(ancien, { aujourdhui: AUJOURDHUI }), false);
  assert.equal(estSortiRecent(sansDate, { aujourdhui: AUJOURDHUI }), false);
  assert.equal(estSortiRecent(dateInvalide, { aujourdhui: AUJOURDHUI }), false);
  assert.equal(estSortiRecent(enDepart, { aujourdhui: AUJOURDHUI }), false);

  const recents = trierDeparts([hors91, exact90, jourJ, ancien, sansDate, enDepart], {
    statut: "sorti",
    aujourdhui: AUJOURDHUI,
  });
  assert.deepEqual(recents.map((u) => u.id), [1, 2]);
});

test("trierDeparts(statut='tous') place en_depart avant sortis recents, sans sortir hors 90 j", () => {
  const input = [
    { id: 1, nom: "Ancien", prenom: "A", statut: "sorti", date_sortie: "2026-01-15" },
    { id: 2, nom: "SansDateSorti", prenom: "B", statut: "sorti", date_sortie: null },
    { id: 3, nom: "Récent", prenom: "C", statut: "sorti", date_sortie: "2026-11-10" },
    { id: 4, nom: "Lointain", prenom: "D", statut: "en_depart", date_sortie: "2026-12-20" },
    { id: 5, nom: "SansDateDepart", prenom: "E", statut: "en_depart", date_sortie: null },
    { id: 6, nom: "Proche", prenom: "F", statut: "en_depart", date_sortie: "2026-11-30" },
  ];
  const res = trierDeparts(input, { statut: "tous", aujourdhui: AUJOURDHUI });
  assert.deepEqual(res.map((u) => u.id), [6, 4, 5, 3]);
});

test("separerDeparts renvoie les deux listes avec compteurs coherents, et vide sortisRecents en lecture", () => {
  const input = [
    { id: 1, nom: "Martin", prenom: "Alice", statut: "en_depart", date_sortie: "2026-12-15" },
    { id: 2, nom: "Bernard", prenom: "Luc", statut: "en_depart", date_sortie: "2026-12-05" },
    { id: 3, nom: "Durand", prenom: "Inès", statut: "sorti", date_sortie: "2026-11-01" },
    { id: 4, nom: "Ancien", prenom: "Paul", statut: "sorti", date_sortie: "2026-06-01" },
  ];
  const complet = separerDeparts(input, { parDate: true, aujourdhui: AUJOURDHUI });
  assert.deepEqual(complet.enDepart.map((u) => u.id), [2, 1]);
  assert.deepEqual(complet.sortisRecents.map((u) => u.id), [3]);

  const lecture = separerDeparts(input.map(({ date_sortie: _d, ...u }) => u), { parDate: false, aujourdhui: AUJOURDHUI });
  assert.deepEqual(lecture.enDepart.map((u) => u.id), [2, 1]);
  assert.deepEqual(lecture.sortisRecents, []);
});

test("trierDeparts departage les dates egales par nom puis prenom", () => {
  const input = [
    { id: 1, nom: "Martin", prenom: "Zoe", statut: "en_depart", date_sortie: "2026-12-01" },
    { id: 2, nom: "Bernard", prenom: "Luc", statut: "en_depart", date_sortie: "2026-12-01" },
    { id: 3, nom: "Martin", prenom: "Alice", statut: "en_depart", date_sortie: "2026-12-01" },
  ];
  const res = trierDeparts(input);
  assert.deepEqual(res.map((u) => u.id), [2, 3, 1]);
});

test("trierDeparts sans date (role lecture) trie par nom puis prenom sans trahir la date", () => {
  const input = [
    { id: 1, nom: "Martin", prenom: "A", statut: "en_depart", date_sortie: "2026-12-01" },
    { id: 2, nom: "Bernard", prenom: "B", statut: "en_depart", date_sortie: "2027-06-01" },
    { id: 3, nom: "Albert", prenom: "C", statut: "sorti" },
  ];
  assert.deepEqual(trierDeparts(input, { parDate: false }).map((u) => u.id), [2, 1]);
  assert.deepEqual(trierDeparts(input).map((u) => u.id), [1, 2]);
});

