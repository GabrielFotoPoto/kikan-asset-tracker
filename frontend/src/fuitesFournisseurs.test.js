/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini).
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

import { test } from "node:test";
import assert from "node:assert/strict";
import {
  etatBandeauxVeille,
  libelleActionTicket,
  messageCreationTicket,
  nomTropCourt,
  parserAlias,
  sansReglagesInchanges,
  suggestionsRestantes,
} from "./fuitesFournisseurs.js";

test("nomTropCourt avertit si le nom ou un alias fait 3 caracteres ou moins", () => {
  assert.equal(nomTropCourt("OVH", []), true);
  assert.equal(nomTropCourt("Alpha ZZ-TEST", ["AB"]), true);
  assert.equal(nomTropCourt("Alpha ZZ-TEST", ["Beta ZZ-TEST"]), false);
  assert.equal(nomTropCourt("   ", [""]), false);
});

test("suggestionsRestantes calcule le nombre restant au-dela de 200", () => {
  assert.equal(suggestionsRestantes(235, 200), 35);
  assert.equal(suggestionsRestantes(42, 42), 0);
  assert.equal(suggestionsRestantes(0, 0), 0);
});

test("etatBandeauxVeille lit ignorees et entrees_manquees (jamais ignores ni trou_possible)", () => {
  const etat = etatBandeauxVeille({
    active: false,
    source_url: "https://frenchbreaches.com/feed.xml",
    derniere_lecture: "2026-12-28T08:00:00Z",
    ignorees: 96,
    ignores: 12,
    entrees_manquees: true,
    trou_possible: false,
    entrees_illisibles: 2,
    alerte_panne: true,
    erreur: "delai_depasse",
    derniere_erreur_le: "2026-12-28T09:00:00Z",
    intervalle_heures: 6,
  });
  assert.equal(etat.desactivee, true);
  assert.equal(etat.alertePanne, true);
  assert.equal(etat.entreesManquees, true);
  assert.equal(etat.ignorees, 96);
  assert.equal(etat.entreesIllisibles, 2);
  assert.equal(etat.sourceUrl, "https://frenchbreaches.com/feed.xml");
});

test("parserAlias decoupe par virgule et deduplique sans casse", () => {
  assert.deepEqual(parserAlias("Alpha ZZ-TEST, alpha zz-test ; Beta ZZ-TEST\n"), ["Alpha ZZ-TEST", "Beta ZZ-TEST"]);
});

test("libelleActionTicket gere les codes connus et affiche tout code inconnu sans planter", () => {
  assert.ok(libelleActionTicket("contacter_fournisseur").length > 0);
  assert.equal(libelleActionTicket("code_futur_inconnu"), "code_futur_inconnu");
});

test("messageCreationTicket distingue creation et reprise idempotente", () => {
  const cree = messageCreationTicket({ ticket_id: 42, deja_cree: false });
  const repris = messageCreationTicket({ ticket_id: 42, deja_cree: true });
  assert.equal(cree.ticketId, 42);
  assert.equal(cree.dejaCree, false);
  assert.equal(repris.ticketId, 42);
  assert.equal(repris.dejaCree, true);
});

test("sansReglagesInchanges ne renvoie que les champs modifies", () => {
  const enregistre = { active: false, intervalle_heures: 6, alerte_heures: 48, conservation_decision_jours: 90, conservation_sans_decision_jours: 180, bandeau_manquees_jours: 7 };
  assert.deepEqual(sansReglagesInchanges(enregistre, { ...enregistre, active: true, intervalle_heures: 12 }), {
    active: true,
    intervalle_heures: 12,
  });
  assert.deepEqual(sansReglagesInchanges(enregistre, enregistre), {});
});
