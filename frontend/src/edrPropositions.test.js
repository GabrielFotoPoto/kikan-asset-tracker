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

// Propositions EDR sur ticket de correctif (lot E3b) : selection visibles, filtres, pagination,
// regroupement des motifs ignores et parite FR/EN. Donnees fictives uniquement.
import { test } from "node:test";
import assert from "node:assert/strict";
import frTickets from "./i18n/fr/tickets.js";
import enTickets from "./i18n/en/tickets.js";
import {
  MOTIFS_IGNORE_CONNUS,
  MOTIFS_TRONCATURE_CONNUS,
  PAR_PAGE_DEFAUT,
  basculerSelectionLigne,
  basculerSelectionVisible,
  construireUrlPropositions,
  estPropositionCochable,
  idsCochablesVisibles,
  plageAffichage,
  resumerIgnores,
  totalPourFiltre,
  tousVisiblesCoches,
} from "./edrPropositions.js";

test("estPropositionCochable : refuse deja_sur_ticket et ambiguite, autorise rapprochee et hors_inventaire", () => {
  assert.equal(estPropositionCochable({ machine_edr_id: 1, deja_sur_ticket: false, statut_kikan: "rapprochee" }), true);
  assert.equal(estPropositionCochable({ machine_edr_id: 2, deja_sur_ticket: false, statut_kikan: "hors_inventaire" }), true);
  assert.equal(estPropositionCochable({ machine_edr_id: 3, deja_sur_ticket: true, statut_kikan: "rapprochee" }), false);
  assert.equal(estPropositionCochable({ machine_edr_id: 4, deja_sur_ticket: false, statut_kikan: "ambiguite" }), false);
  assert.equal(estPropositionCochable(null), false);
});

test("basculerSelectionVisible : ne coche/decoche que les lignes cochables de la page visible", () => {
  const page1 = [
    { machine_edr_id: 10, deja_sur_ticket: false, statut_kikan: "rapprochee" },
    { machine_edr_id: 11, deja_sur_ticket: true, statut_kikan: "rapprochee" },
    { machine_edr_id: 12, deja_sur_ticket: false, statut_kikan: "ambiguite" },
    { machine_edr_id: 13, deja_sur_ticket: false, statut_kikan: "hors_inventaire" },
  ];
  assert.deepEqual(idsCochablesVisibles(page1), [10, 13]);

  // Selection initiale contenant un ID d'une autre page (99)
  const s1 = basculerSelectionVisible(page1, new Set([99]));
  assert.deepEqual([...s1].sort((a, b) => a - b), [10, 13, 99]);
  assert.equal(tousVisiblesCoches(page1, s1), true);

  // Nouveau clic : decoche uniquement la page visible (garde 99)
  const s2 = basculerSelectionVisible(page1, s1);
  assert.deepEqual([...s2], [99]);
  assert.equal(tousVisiblesCoches(page1, s2), false);

  const s3 = basculerSelectionLigne(s2, 10);
  assert.deepEqual([...s3].sort((a, b) => a - b), [10, 99]);
  const s4 = basculerSelectionLigne(s3, 10);
  assert.deepEqual([...s4], [99]);
});

test("resumerIgnores : regroupe les motifs dans l'ordre d'apparition", () => {
  assert.deepEqual(resumerIgnores([]), []);
  assert.deepEqual(
    resumerIgnores([
      { machine_edr_id: 1, motif: "deja_sur_ticket" },
      { machine_edr_id: 2, motif: "ambiguite" },
      { machine_edr_id: 3, motif: "deja_sur_ticket" },
    ]),
    [
      { motif: "deja_sur_ticket", nombre: 2 },
      { motif: "ambiguite", nombre: 1 },
    ],
  );
});

test("plageAffichage, totalPourFiltre et construireUrlPropositions", () => {
  assert.equal(PAR_PAGE_DEFAUT, 50);
  assert.deepEqual(plageAffichage(1, 50, 0), { debut: 0, fin: 0 });
  assert.deepEqual(plageAffichage(1, 50, 120), { debut: 1, fin: 50 });
  assert.deepEqual(plageAffichage(3, 50, 120), { debut: 101, fin: 120 });

  const donnees = { total_propositions: 12, nb_concerne_cve: 8, nb_a_verifier_produit: 4 };
  assert.equal(totalPourFiltre(donnees, ""), 12);
  assert.equal(totalPourFiltre(donnees, "concerne_cve"), 8);
  assert.equal(totalPourFiltre(donnees, "a_verifier_produit"), 4);

  assert.equal(construireUrlPropositions(42, { page: 2 }), "/tickets/42/correctif/propositions-edr?page=2&par_page=50");
  assert.equal(
    construireUrlPropositions(42, { page: 1, niveau: "concerne_cve" }),
    "/tickets/42/correctif/propositions-edr?page=1&par_page=50&niveau=concerne_cve",
  );
});

test("i18n tickets.edr.* : parite FR/EN et traduction de tous les motifs connus", () => {
  const clesFr = Object.keys(frTickets).filter((k) => k.startsWith("tickets.edr.")).sort();
  const clesEn = Object.keys(enTickets).filter((k) => k.startsWith("tickets.edr.")).sort();
  assert.ok(clesFr.length > 20);
  assert.deepEqual(clesFr, clesEn);

  for (const motif of MOTIFS_TRONCATURE_CONNUS) {
    assert.ok(frTickets[`tickets.edr.troncature.${motif}`], `FR manquant : ${motif}`);
    assert.ok(enTickets[`tickets.edr.troncature.${motif}`], `EN manquant : ${motif}`);
  }
  for (const motif of MOTIFS_IGNORE_CONNUS) {
    assert.ok(frTickets[`tickets.edr.ignore.${motif}.one`], `FR .one manquant : ${motif}`);
    assert.ok(frTickets[`tickets.edr.ignore.${motif}.other`], `FR .other manquant : ${motif}`);
    assert.ok(enTickets[`tickets.edr.ignore.${motif}.one`], `EN .one manquant : ${motif}`);
    assert.ok(enTickets[`tickets.edr.ignore.${motif}.other`], `EN .other manquant : ${motif}`);
  }
});
