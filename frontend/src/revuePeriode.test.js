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

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { avertissementChangement, badgeEtat, joursEntre, libellePeriode, messageEncadre, texteEcheance } from "./revuePeriode.js";

describe("libellePeriode", () => {
  it("12 mois porte la mention 1 an", () => {
    assert.equal(libellePeriode(12), "12 mois (1 an)");
    assert.equal(libellePeriode(3), "3 mois");
  });
});

describe("badgeEtat", () => {
  it("quatre etats et l'absence de revue complete", () => {
    assert.deepEqual(badgeEtat("a_jour", 290), { classe: "badge ok", texte: "a jour" });
    assert.deepEqual(badgeEtat("a_jour", 16), { classe: "badge ok", texte: "a jour (dans 16 jours)" });
    assert.deepEqual(badgeEtat("bientot_due", 5), { classe: "badge warn", texte: "bientot due (5 jours)" });
    assert.deepEqual(badgeEtat("bientot_due", 1), { classe: "badge warn", texte: "bientot due (1 jour)" });
    assert.deepEqual(badgeEtat("bientot_due", 0), { classe: "badge warn", texte: "due aujourd'hui" });
    assert.deepEqual(badgeEtat("en_retard", -45), { classe: "badge bad", texte: "en retard de 45 jours" });
    assert.deepEqual(badgeEtat("en_cours", -3), { classe: "badge info", texte: "revue en cours" });
    assert.deepEqual(badgeEtat("aucune", null), { classe: "badge bad", texte: "aucune revue complete" });
  });
});

describe("joursEntre", () => {
  it("ecart en jours, null si une date manque", () => {
    assert.equal(joursEntre("2026-12-15", "2027-09-15"), 274);
    assert.equal(joursEntre(null, "2027-09-15"), null);
  });
});

describe("messageEncadre", () => {
  const base = { echeance: "2026-10-15", jours_restants: -45, revue_en_cours: null };

  it("a jour : aucun message", () => {
    assert.equal(messageEncadre({ ...base, etat: "a_jour", jours_restants: 200 }), null);
  });

  it("en retard : message rouge et bouton Lancer", () => {
    const m = messageEncadre({ ...base, etat: "en_retard" });
    assert.equal(m.niveau, "err");
    assert.equal(m.lancer, true);
    assert.match(m.texte, /en retard depuis le 15\/10\/2026 \(45 jours\)/);
  });

  it("bientot due : rappel de la date", () => {
    const m = messageEncadre({ ...base, etat: "bientot_due", echeance: "2026-12-06", jours_restants: 7 });
    assert.equal(m.niveau, "warn");
    assert.match(m.texte, /due le 06\/12\/2026/);
  });

  it("revue complete en cours : echeance si cloturee aujourd'hui", () => {
    const m = messageEncadre({ ...base, etat: "en_cours", revue_en_cours: { titre: "Revue T4", complete: true, echeance_si_cloturee_aujourdhui: "2027-11-29" } });
    assert.equal(m.niveau, "info");
    assert.match(m.texte, /passera au 29\/11\/2027/);
  });

  it("revue partielle en cours : ne repoussera pas l'echeance", () => {
    const m = messageEncadre({ ...base, etat: "en_cours", revue_en_cours: { titre: "ERP", complete: false } });
    assert.match(m.texte, /ne repoussera pas l'echeance periodique du 15\/10\/2026/);
  });

  it("aucune revue complete : a lancer", () => {
    const m = messageEncadre({ ...base, etat: "aucune", echeance: null });
    assert.equal(m.lancer, true);
  });
});

describe("avertissementChangement", () => {
  it("allonger : avertissement orange avec le retard induit", () => {
    const a = avertissementChangement(3, 12, { echeance: "2026-12-15", etat: "a_jour" }, { echeance: "2027-09-15", etat: "a_jour" });
    assert.equal(a.niveau, "warn");
    assert.match(a.texte, /retarde la prochaine revue de 274 jours/);
    assert.match(a.texte, /autres comptes informatique/);
  });

  it("raccourcir jusqu'au retard : avertissement rouge", () => {
    const a = avertissementChangement(12, 1, { echeance: "2027-09-15", etat: "a_jour" }, { echeance: "2026-10-15", etat: "en_retard" });
    assert.equal(a.niveau, "err");
    assert.match(a.texte, /en retard des l'enregistrement \(echeance depassee depuis le 15\/10\/2026\)/);
  });

  it("raccourcir sans retard : rien a signaler", () => {
    assert.equal(avertissementChangement(12, 3, { echeance: "2027-09-15", etat: "a_jour" }, { echeance: "2026-12-15", etat: "a_jour" }), null);
  });
});

describe("texteEcheance", () => {
  it("date ou des maintenant", () => {
    assert.equal(texteEcheance("2026-12-15"), "15/12/2026");
    assert.equal(texteEcheance(null), "des maintenant (aucune revue complete)");
  });
});
