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
import { t } from "./i18n.js";
import {
  corpsCreationTicket,
  etatBandeauxVeille,
  libelleActionTicket,
  libelleErreurVeille,
  messageCreationTicket,
  nomTropCourt,
  parserAlias,
  propositionInitialeTicket,
  sansReglagesInchanges,
  suggestionsRestantes,
  tonNiveau,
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

test("etatBandeauxVeille lit ignorees comme illisibles et masque l'alerte de panne si desactivee", () => {
  const active = etatBandeauxVeille({
    active: true,
    source_url: "https://frenchbreaches.com/feed.xml",
    derniere_lecture: "2026-12-28T08:00:00Z",
    ignorees: 2,
    entrees_manquees: true,
    alerte_panne: true,
    erreur: "delai_depasse",
    derniere_erreur_le: "2026-12-28T09:00:00Z",
    intervalle_heures: 6,
  });
  assert.equal(active.desactivee, false);
  assert.equal(active.alertePanne, true);
  assert.equal(active.entreesManquees, true);
  assert.equal(active.entreesIllisibles, 2);

  const desactivee = etatBandeauxVeille({
    active: false,
    source_url: "https://frenchbreaches.com/feed.xml",
    ignorees: 0,
    entrees_manquees: false,
    alerte_panne: true,
    erreur: "delai_depasse",
    intervalle_heures: 6,
  });
  assert.equal(desactivee.desactivee, true);
  assert.equal(desactivee.alertePanne, false);
});

test("tonNiveau associe danger a confirmed, info a confirmed_provider et attention aux revendications", () => {
  assert.equal(tonNiveau("confirmed"), "danger");
  assert.equal(tonNiveau("confirmed_provider"), "info");
  assert.equal(tonNiveau("credible"), "attention");
  assert.equal(tonNiveau("potential_provider"), "attention");
  assert.equal(tonNiveau("non_confirme"), "attention");
});

test("libelleErreurVeille traduit les codes connus et gere un code inconnu", () => {
  assert.notEqual(libelleErreurVeille("delai_depasse"), "delai_depasse");
  assert.notEqual(libelleErreurVeille("format_inattendu"), "format_inattendu");
  assert.notEqual(libelleErreurVeille("erreur_inattendue"), "erreur_inattendue");
  assert.ok(libelleErreurVeille("code_inconnu_zz").length > 0);
  assert.notEqual(libelleErreurVeille("code_inconnu_zz"), "code_inconnu_zz");
});

test("propositionInitialeTicket et corpsCreationTicket preparent le panneau de creation", () => {
  const conf = propositionInitialeTicket({ id: 1, titre: "Fuite Alpha ZZ-TEST", confirme: true });
  assert.equal(conf.criticite, "haute");
  assert.ok(conf.titre.includes("Fuite Alpha ZZ-TEST"));

  const rev = propositionInitialeTicket({ id: 2, titre: "Rumeur Beta ZZ-TEST", confirme: false });
  assert.equal(rev.criticite, "moyenne");
  assert.ok(rev.titre.includes("Rumeur Beta ZZ-TEST"));
  assert.notEqual(conf.titre.slice(0, 10), rev.titre.slice(0, 10));

  assert.deepEqual(corpsCreationTicket({ titre: " Mon titre ", entiteId: "", criticite: "haute" }), {
    titre: "Mon titre",
    entite_id: null,
    criticite: "haute",
  });
  assert.deepEqual(corpsCreationTicket({ titre: "Mon titre", entiteId: "12", criticite: "faible" }), {
    titre: "Mon titre",
    entite_id: 12,
    criticite: "faible",
  });
  assert.deepEqual(corpsCreationTicket({ titre: "Mon titre", entiteId: "", criticite: "critique" }), {
    titre: "Mon titre",
    entite_id: null,
    criticite: "critique",
  });
  assert.deepEqual(corpsCreationTicket({ titre: "Mon titre", entiteId: "", criticite: "basse" }), {
    titre: "Mon titre",
    entite_id: null,
    criticite: "moyenne",
  });
});

test("parserAlias decoupe par virgule et deduplique sans casse", () => {
  assert.deepEqual(parserAlias("Alpha ZZ-TEST, alpha zz-test ; Beta ZZ-TEST\n"), ["Alpha ZZ-TEST", "Beta ZZ-TEST"]);
});

test("libelleActionTicket gere les codes connus et affiche tout code inconnu sans planter", () => {
  assert.equal(libelleActionTicket("contacter_fournisseur"), "Contacter le fournisseur");
  assert.equal(libelleActionTicket("verifier_donnees"), "Savoir si nos données sont touchées");
  assert.equal(libelleActionTicket("renouveler_acces"), "Renouveler les mots de passe et accès");
  assert.equal(libelleActionTicket("prevenir_hameconnage"), "Prévenir les équipes du risque de hameçonnage");
  assert.equal(libelleActionTicket("saisir_dpo"), "Saisir le DPO");
  assert.equal(libelleActionTicket("code_futur_inconnu"), "code_futur_inconnu");
  assert.notEqual(t("fuites.ticket.clos"), "fuites.ticket.clos");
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
