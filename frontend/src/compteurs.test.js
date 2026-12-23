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

// Tests de la regle de rechargement des compteurs : node --test frontend/src/compteurs.test.js (aucune dependance).
import assert from "node:assert/strict";
import { test } from "node:test";
import { DELAI_MIN_MS, appliquerCompteursAccueil, fautRecharger } from "./compteurs.js";

test("premier chargement : toujours autorise", () => {
  assert.equal(fautRecharger(null, 1000), true);
  assert.equal(fautRecharger(undefined, 1000), true);
});

test("rechargement immediat (ouverture de l'accueil juste apres le menu) : ignore", () => {
  assert.equal(fautRecharger(1000, 1000), false);
  assert.equal(fautRecharger(1000, 1000 + DELAI_MIN_MS - 1), false);
});

test("rechargement apres le delai (retour sur l'accueil, focus, minuteur) : autorise", () => {
  assert.equal(fautRecharger(1000, 1000 + DELAI_MIN_MS), true);
  assert.equal(fautRecharger(1000, 1000 + 5 * 60 * 1000), true);
});

test("delai personnalise", () => {
  assert.equal(fautRecharger(0, 50, 100), false);
  assert.equal(fautRecharger(0, 100, 100), true);
});

test("rechargement force (apres une validation, un refus, une expiration) : toujours autorise", () => {
  assert.equal(fautRecharger(1000, 1000, DELAI_MIN_MS, true), true);
  assert.equal(fautRecharger(1000, 1001, DELAI_MIN_MS, true), true);
});

test("seul `true` force : l'evenement focus ou un autre argument ne contourne pas le delai", () => {
  assert.equal(fautRecharger(1000, 1001, DELAI_MIN_MS, { type: "focus" }), false);
  assert.equal(fautRecharger(1000, 1001, DELAI_MIN_MS, 1), false);
  assert.equal(fautRecharger(1000, 1001, DELAI_MIN_MS, "true"), false);
});

test("appliquerCompteursAccueil : met a jour besoins, retard, arrivees et departs en gardant les autres compteurs", () => {
  const res = appliquerCompteursAccueil(
    { anomalies: 3, tickets: 2 },
    { besoins: 5, retard: 1, arrivees: 4, departs: 2 },
  );
  assert.deepEqual(res, { anomalies: 3, tickets: 2, besoins: 5, retard: 1, arrivees: 4, departs: 2 });
});

test("appliquerCompteursAccueil : role lecture laisse retard, arrivees et departs absents", () => {
  const res = appliquerCompteursAccueil({ anomalies: 1 }, { besoins: 4 });
  assert.deepEqual(res, { anomalies: 1, besoins: 4 });
  assert.equal("retard" in res, false);
  assert.equal("arrivees" in res, false);
  assert.equal("departs" in res, false);
});

test("appliquerCompteursAccueil : role rh recoit arrivees et departs et laisse besoins et retard absents", () => {
  const res = appliquerCompteursAccueil({ anomalies: 1 }, { arrivees: 3, departs: 2 });
  assert.deepEqual(res, { anomalies: 1, arrivees: 3, departs: 2 });
  assert.equal("besoins" in res, false);
  assert.equal("retard" in res, false);
});

test("appliquerCompteursAccueil : conserve les valeurs nulles (0) et ignore une reponse invalide", () => {
  const zero = appliquerCompteursAccueil(
    { besoins: 3, retard: 2, arrivees: 1, departs: 1 },
    { besoins: 0, retard: 0, arrivees: 0, departs: 0 },
  );
  assert.deepEqual(zero, { besoins: 0, retard: 0, arrivees: 0, departs: 0 });
  const etat = { anomalies: 2 };
  assert.equal(appliquerCompteursAccueil(etat, null), etat);
  assert.deepEqual(
    appliquerCompteursAccueil(etat, { besoins: "3", retard: Number.NaN, arrivees: null, departs: undefined }),
    { anomalies: 2 },
  );
});

test("appliquerCompteursAccueil : les compteurs de la veille, omis par le serveur a zero, sont effaces", () => {
  const avant = appliquerCompteursAccueil({}, { avis_a_valider: 3, veille_jours_sans_lecture: 4 });
  assert.deepEqual(avant, { avis_a_valider: 3, veille_jours_sans_lecture: 4 });
  assert.deepEqual(appliquerCompteursAccueil(avant, { besoins: 1 }), { besoins: 1 });
});
