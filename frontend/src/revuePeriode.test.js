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
import {
  applicationsDues, avertissementApplication, avertissementChangement, badgeEtat, badgeEtatApplication, joursEntre, libellePeriode,
  libellePeriodeApplication, lireEntierStrict, messageEncadre, preavisApplique, texteEcheance, validerDelaisRevue, validerRelancesMail,
} from "./revuePeriode.js";

describe("libellePeriode", () => {
  it("12 mois porte la mention 1 an", () => {
    assert.equal(libellePeriode(12), "12 mois (1 an)");
    assert.equal(libellePeriode(3), "3 mois");
  });
});

describe("badgeEtat", () => {
  it("quatre etats et l'absence de revue complete", () => {
    assert.deepEqual(badgeEtat("a_jour", 290), { classe: "badge ok", texte: "à jour" });
    assert.deepEqual(badgeEtat("a_jour", 16), { classe: "badge ok", texte: "à jour (dans 16 jours)" });
    assert.deepEqual(badgeEtat("bientot_due", 5), { classe: "badge warn", texte: "bientôt due (5 jours)" });
    assert.deepEqual(badgeEtat("bientot_due", 1), { classe: "badge warn", texte: "bientôt due (1 jour)" });
    assert.deepEqual(badgeEtat("bientot_due", 0), { classe: "badge warn", texte: "due aujourd'hui" });
    assert.deepEqual(badgeEtat("en_retard", -45), { classe: "badge bad", texte: "en retard de 45 jours" });
    assert.deepEqual(badgeEtat("en_cours", -3), { classe: "badge info", texte: "revue en cours" });
    assert.deepEqual(badgeEtat("aucune", null), { classe: "badge bad", texte: "aucune revue complète" });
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
    assert.match(m.texte, /ne repoussera pas l'échéance périodique du 15\/10\/2026/);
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
    assert.match(a.texte, /en retard dès l'enregistrement \(échéance dépassée depuis le 15\/10\/2026\)/);
  });

  it("raccourcir sans retard : rien a signaler", () => {
    assert.equal(avertissementChangement(12, 3, { echeance: "2027-09-15", etat: "a_jour" }, { echeance: "2026-12-15", etat: "a_jour" }), null);
  });
});

describe("texteEcheance", () => {
  it("date ou des maintenant", () => {
    assert.equal(texteEcheance("2026-12-15"), "15/12/2026");
    assert.equal(texteEcheance(null), "dès maintenant (aucune revue complète)");
  });
});

describe("libellePeriodeApplication", () => {
  it("periode propre ou globale avec sa valeur", () => {
    assert.equal(libellePeriodeApplication(3, 12), "3 mois");
    assert.equal(libellePeriodeApplication(null, 12), "Globale (12 mois (1 an))");
    assert.equal(libellePeriodeApplication(null, 6), "Globale (6 mois)");
  });
});

describe("badgeEtatApplication", () => {
  it("aucune revue la couvrant, sinon comme la revue globale", () => {
    assert.deepEqual(badgeEtatApplication("aucune", null), { classe: "badge bad", texte: "aucune revue la couvrant" });
    assert.deepEqual(badgeEtatApplication("en_retard", -3), badgeEtat("en_retard", -3));
  });
});

describe("applicationsDues", () => {
  const app = (id, etat, acces = true) => ({ application_id: id, etat, acces_actifs: acces });
  it("en retard, bientot due ou jamais couverte, avec des acces actifs", () => {
    assert.deepEqual(applicationsDues([app(1, "en_retard"), app(2, "bientot_due"), app(3, "aucune"), app(4, "a_jour"), app(5, "en_cours"), app(6, "en_retard", false)]), [1, 2, 3]);
  });
  it("liste vide ou absente", () => {
    assert.deepEqual(applicationsDues([]), []);
    assert.deepEqual(applicationsDues(undefined), []);
  });
});

describe("avertissementApplication", () => {
  const vue = (propre) => ({
    periode_mois: propre,
    apercu: {
      globale: { periode_mois: 12, echeance: "2027-08-21", etat: "a_jour" },
      1: { periode_mois: 1, echeance: "2026-10-21", etat: "en_retard" },
      6: { periode_mois: 6, echeance: "2027-02-21", etat: "a_jour" },
    },
  });
  it("passer de 1 mois a la globale (12 mois) est un allongement", () => {
    assert.equal(avertissementApplication(vue(1), null).niveau, "warn");
  });
  it("passer de la globale a 1 mois deja depasse : en retard des l'enregistrement", () => {
    const a = avertissementApplication(vue(null), 1);
    assert.equal(a.niveau, "err");
    assert.match(a.texte, /1 mois/);
  });
  it("raccourcir sans retard : aucun avertissement", () => {
    assert.equal(avertissementApplication(vue(null), 6), null);
  });
});

describe("validation client des delais de revue et relances (lot 3)", () => {
  it("lireEntierStrict refuse vide, non entier, exposant, flottant et hors bornes", () => {
    assert.equal(lireEntierStrict("7", 1, 90).ok, true);
    assert.equal(lireEntierStrict("7", 1, 90).valeur, 7);
    assert.equal(lireEntierStrict("", 1, 90).ok, false);
    assert.equal(lireEntierStrict("²", 1, 90).ok, false);
    assert.equal(lireEntierStrict("7.5", 1, 90).ok, false);
    assert.equal(lireEntierStrict("-1", 1, 90).ok, false);
    assert.equal(lireEntierStrict("0", 1, 90).ok, false);
    assert.equal(lireEntierStrict("91", 1, 90).ok, false);
    assert.equal(lireEntierStrict("10000000000", 1, 90).ok, false);
  });

  it("validerDelaisRevue controle preavis < limite, bornes A19 (30-180) et A20 (1-24), et preavisApplique plafonne", () => {
    const ok = validerDelaisRevue({
      preavis_jours: "14",
      retrait_delai_jours: "5",
      delai_date_limite_jours: "30",
      allongement_signale_jours: "60",
      rapport_alerte_heures: "12",
    });
    assert.equal(ok.valide, true);
    assert.deepEqual(ok.valeurs, {
      preavis_jours: 14,
      retrait_delai_jours: 5,
      delai_date_limite_jours: 30,
      allongement_signale_jours: 60,
      rapport_alerte_heures: 12,
    });
    assert.equal(preavisApplique(90, 1), 14);
    assert.equal(preavisApplique(10, 1), 10);

    const koLimite = validerDelaisRevue({
      preavis_jours: "30",
      retrait_delai_jours: "7",
      delai_date_limite_jours: "30",
      allongement_signale_jours: "30",
      rapport_alerte_heures: "24",
    });
    assert.equal(koLimite.valide, false);
    assert.ok(koLimite.erreurs.preavis_jours);

    const koBornes = validerDelaisRevue({
      preavis_jours: "7",
      retrait_delai_jours: "7",
      delai_date_limite_jours: "30",
      allongement_signale_jours: "29",
      rapport_alerte_heures: "25",
    });
    assert.equal(koBornes.valide, false);
    assert.ok(koBornes.erreurs.allongement_signale_jours);
    assert.ok(koBornes.erreurs.rapport_alerte_heures);
  });

  it("validerRelancesMail autorise relance_renouv > renouv_jours et borne A18 (1-12 h)", () => {
    const ok = validerRelancesMail({
      renouv: true,
      renouv_jours: 15,
      relance_renouv_jours: "30",
      relance_jours: "7",
      securite_dpo_heures: "6",
    });
    assert.equal(ok.valide, true);
    assert.equal(ok.valeurs.securite_dpo_heures, 6);

    const koBornes = validerRelancesMail({
      renouv: true,
      renouv_jours: 90,
      relance_renouv_jours: "181",
      relance_jours: "0",
      securite_dpo_heures: "13",
    });
    assert.equal(koBornes.valide, false);
    assert.ok(koBornes.erreurs.relance_renouv_jours);
    assert.ok(koBornes.erreurs.relance_jours);
    assert.ok(koBornes.erreurs.securite_dpo_heures);
  });
});
