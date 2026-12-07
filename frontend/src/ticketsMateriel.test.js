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

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { conserverAssetPourSalarie, grouperParType, listeMaterielProposee } from "./ticketsMateriel.js";

describe("ticketsMateriel", () => {
  const parc = [
    { id: 1, identifiant_interne: "PC-01" },
    { id: 2, identifiant_interne: "PC-02" },
    { id: 3, identifiant_interne: "IMP-01" },
  ];
  const salarieA = [{ id: 2, identifiant_interne: "PC-02" }];

  it("sans salarie : renvoie tout le parc", () => {
    assert.deepEqual(
      listeMaterielProposee({ userId: "", assetsParc: parc, assetsSalarie: salarieA, horsAffectation: false }),
      parc,
    );
  });

  it("avec salarie et horsAffectation=false : renvoie uniquement ses actifs affectes", () => {
    assert.deepEqual(
      listeMaterielProposee({ userId: "10", assetsParc: parc, assetsSalarie: salarieA, horsAffectation: false }),
      salarieA,
    );
  });

  it("avec salarie et horsAffectation=true : rouvre tout le parc", () => {
    assert.deepEqual(
      listeMaterielProposee({ userId: "10", assetsParc: parc, assetsSalarie: salarieA, horsAffectation: true }),
      parc,
    );
  });

  it("changement de salarie : vide assetId si absent des actifs du nouveau salarie", () => {
    assert.equal(conserverAssetPourSalarie("2", salarieA), "2");
    assert.equal(conserverAssetPourSalarie("1", salarieA), "");
    assert.equal(conserverAssetPourSalarie("", salarieA), "");
  });
});

describe("grouperParType (RGAA 11.8)", () => {
  const liste = [
    { id: 1, type: "Smartphone" }, { id: 2, type: "PC portable" }, { id: 3, type: "Smartphone" }, { id: 4, type: "" },
    { id: 5, type: "Écran" },
  ];

  it("un groupe par type, tries en francais, ordre conserve dans le groupe, rien de perdu", () => {
    const groupes = grouperParType(liste);
    assert.deepEqual(groupes.map((g) => g.type), ["Écran", "PC portable", "Smartphone", "Autre matériel"]);
    assert.deepEqual(groupes[2].actifs.map((a) => a.id), [1, 3]);
    assert.equal(groupes.flatMap((g) => g.actifs).length, liste.length);
  });

  it("liste absente ou vide : aucun groupe", () => {
    assert.deepEqual(grouperParType(undefined), []);
    assert.deepEqual(grouperParType([]), []);
  });
});
