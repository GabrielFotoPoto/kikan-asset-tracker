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
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import frMateriel from "./i18n/fr/materiel.js";
import enMateriel from "./i18n/en/materiel.js";
import frErreurs from "./i18n/fr/erreurs.js";
import enErreurs from "./i18n/en/erreurs.js";
import frExploitation from "./i18n/fr/exploitation.js";
import enExploitation from "./i18n/en/exploitation.js";
import { cleDevenirPreparation, messageSituationPreparation } from "./preparationsUi.js";

const lire = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");

describe("ecrans preparations d'echange et de restitution (#745)", () => {
  it("les cles i18n col_materiel et devenirs sont presentes en fr et en", () => {
    for (const cle of [
      "materiel.remises.col_materiel",
      "materiel.remises.col_type",
      "materiel.remises.devenir_rendu",
      "materiel.remises.devenir_stock",
      "materiel.remises.devenir_reforme",
    ]) {
      assert.ok(frMateriel[cle], `Cle FR manquante : ${cle}`);
      assert.ok(enMateriel[cle], `Cle EN manquante : ${cle}`);
    }
    assert.ok(frErreurs["erreurs.code.preparation_situation_modifiee"]);
    assert.ok(enErreurs["erreurs.code.preparation_situation_modifiee"]);
    for (const cle of [
      "exploitation.confirmations.btn.echanges_preparations.creer",
      "exploitation.confirmations.btn.restitutions_preparations.creer",
    ]) {
      assert.ok(frExploitation[cle], `Cle FR manquante : ${cle}`);
      assert.ok(enExploitation[cle], `Cle EN manquante : ${cle}`);
    }
  });

  it("cleDevenirPreparation traduit stock, rendu et reforme", () => {
    assert.equal(cleDevenirPreparation("rendu"), "materiel.remises.devenir_rendu");
    assert.equal(cleDevenirPreparation("stock"), "materiel.remises.devenir_stock");
    assert.equal(cleDevenirPreparation("reforme"), "materiel.remises.devenir_reforme");
  });

  it("messageSituationPreparation masque le prefixe technique preparation_situation_modifiee :", () => {
    const t = (cle) => frErreurs[cle] || frMateriel[cle] || cle;
    const msg = messageSituationPreparation("preparation_situation_modifiee : la situation a changé depuis la préparation", t);
    assert.equal(msg.includes("preparation_situation_modifiee"), false);
    assert.equal(msg, frErreurs["erreurs.code.preparation_situation_modifiee"]);
    assert.equal(messageSituationPreparation("", t), frMateriel["materiel.renouveler.preparation_invalide"]);
  });

  it("Assignments.jsx ne masque pas l'echec de chargement des preparations et traduit les devenirs", () => {
    const src = lire("./pages/Assignments.jsx");
    assert.equal(src.includes('api.get("/assignments/preparations").catch(() => [])'), false);
    assert.ok(src.includes("cleDevenirPreparation"));
  });

  it("Sign.jsx et Renouveler.jsx utilisent messageSituationPreparation", () => {
    assert.ok(lire("./pages/Sign.jsx").includes("messageSituationPreparation"));
    assert.ok(lire("./pages/Renouveler.jsx").includes("messageSituationPreparation"));
  });

  it("Sign.jsx et Renouveler.jsx masquent signature et consentement quand la preparation n'est plus valable", () => {
    const ren = lire("./pages/Renouveler.jsx");
    assert.ok(ren.includes("{!prepInvalide && ("));
    const sign = lire("./pages/Sign.jsx");
    assert.ok(sign.includes("{!(isPrepRestitution && recap.situation_valide === false) && ("));
    const blocInvalide = sign.split("isPrepRestitution && recap.situation_valide === false")[1].split("<section")[0];
    assert.ok(blocInvalide.includes("navigate(retour)"));
    assert.ok(blocInvalide.includes("chartes.commun.retour"));
  });

  it("Assignments.jsx passe par l'i18n pour la colonne Type des preparations", () => {
    const src = lire("./pages/Assignments.jsx");
    assert.equal(src.includes('titre: "Type"'), false);
    assert.ok(src.includes('t("materiel.remises.col_type")'));
  });
});
