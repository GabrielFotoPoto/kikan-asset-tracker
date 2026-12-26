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

import assert from "node:assert/strict";
import test from "node:test";
import {
  DUREE_DELEGATION_MIN,
  limiteeParLaSession,
  partRestante,
  seuilFranchi,
  seuilProcheSecondes,
  seuilsAnnonceSecondes,
} from "./delegation.js";
import {
  DEFAUTS_DUREES_JETONS_ASSISTANT,
  construirePayloadDurees,
  validerDureesJetonsAssistant,
} from "./dureesJetonsAssistant.js";
import { definirLangue } from "./i18n.js";
import {
  aideAssistant,
  dureesProposees,
  erreurEtapeJeton,
  formulaireInitialJeton,
  joursValides,
  simulerActionJeton,
  verifierPreparationJeton,
} from "./jetons.js";

test("validation client durees jetons et assistant : valeurs valides", () => {
  definirLangue("fr");
  const res = validerDureesJetonsAssistant(DEFAUTS_DUREES_JETONS_ASSISTANT);
  assert.equal(res.valide, true);
  assert.deepEqual(res.erreurs, {});
  assert.deepEqual(construirePayloadDurees(DEFAUTS_DUREES_JETONS_ASSISTANT), DEFAUTS_DUREES_JETONS_ASSISTANT);
});

test("validation client : champ vide, non entier, hors bornes et A6 > A5", () => {
  definirLangue("fr");
  const res = validerDureesJetonsAssistant({
    confirmation_validite_min: "",
    delegation_duree_max_min: "12.5",
    delegation_fin_visible_min: "99",
    conservation_technique_heures: "0",
    jeton_duree_max_jours: "90",
    jeton_duree_defaut_jours: "120",
  });
  assert.equal(res.valide, false);
  assert.ok(res.erreurs.confirmation_validite_min);
  assert.ok(res.erreurs.delegation_duree_max_min);
  assert.ok(res.erreurs.delegation_fin_visible_min);
  assert.ok(res.erreurs.conservation_technique_heures);
  assert.ok(res.erreurs.jeton_duree_defaut_jours);
  assert.equal(res.erreurs.jeton_duree_max_jours, undefined);
});

test("delegation.js : seuils adaptes quand la delegation dure 5 minutes", () => {
  assert.deepEqual(seuilsAnnonceSecondes(DUREE_DELEGATION_MIN), [600, 300, 60]);
  assert.deepEqual(seuilsAnnonceSecondes(5), [60]);
  assert.equal(seuilFranchi(650, 590, 5), null);
  assert.equal(seuilFranchi(310, 290, 5), null);
  assert.equal(seuilFranchi(65, 55, 5), 1);
  assert.equal(seuilProcheSecondes(30), 300);
  assert.equal(seuilProcheSecondes(5), 60);
  assert.equal(partRestante(150, 5), 50);
  const maintenant = Date.UTC(2026, 5, 1, 10, 0, 0);
  const finCourte = new Date(maintenant + 120 * 1000).toISOString();
  const finPleine = new Date(maintenant + 290 * 1000).toISOString();
  assert.equal(limiteeParLaSession(finCourte, maintenant, 5), true);
  assert.equal(limiteeParLaSession(finPleine, maintenant, 5), false);
});

test("jetons.js : durees proposees, validation et textes suivent A1/A2/A5/A6", () => {
  definirLangue("fr");
  const durees = {
    confirmation_validite_min: 12,
    delegation_duree_max_min: 45,
    jeton_duree_max_jours: 90,
    jeton_duree_defaut_jours: 30,
  };
  const init = formulaireInitialJeton(durees);
  assert.equal(init.jours, 30);
  assert.equal(joursValides(90, 90), true);
  assert.equal(joursValides(180, 90), false);
  const props = dureesProposees(durees);
  assert.equal(props.some((p) => p.jours === 365), false);
  assert.ok(props.some((p) => p.jours === 30));
  assert.ok(props.some((p) => p.jours === 90));
  const err = erreurEtapeJeton({ ...init, jours: 180 }, 5, durees);
  assert.match(err, /90/);
  assert.doesNotMatch(err, /365/);
  const aide = aideAssistant(durees);
  assert.match(aide, /12/);
  assert.match(aide, /45/);
  const verif = verifierPreparationJeton({ ...init, jours: 60 }, durees);
  const itemDuree = verif.items.find((i) => i.id === "duree");
  assert.equal(itemDuree.ok, false);
  assert.match(itemDuree.libelle, /30/);
  assert.match(itemDuree.libelle, /90/);
  const sim = simulerActionJeton({ ...init, usage: "assistant", roles: ["rh"], droits: ["users_ecriture"] }, "permis", durees);
  assert.match(sim.message, /12/);
  assert.match(sim.message, /45/);

  definirLangue("en");
  const aideEn = aideAssistant(durees);
  assert.match(aideEn, /12/);
  assert.match(aideEn, /45/);
  assert.doesNotMatch(aideEn, /not configurable/i);
  const errEn = erreurEtapeJeton({ ...init, jours: 180 }, 5, durees);
  assert.match(errEn, /90/);
  assert.doesNotMatch(errEn, /365/);
  definirLangue("fr");
});
