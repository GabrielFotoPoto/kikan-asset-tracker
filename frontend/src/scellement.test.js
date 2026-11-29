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
import { ligneChaine } from "./scellement.js";

describe("ligneChaine", () => {
  it("absente : texte simple, sans alerte", () => {
    assert.deepEqual(ligneChaine({ etat: "absente", certificats: 0, emetteurs: [], message: null }), { texte: "absente", alerte: false });
  });

  it("valide : presente avec le nombre de certificats", () => {
    assert.deepEqual(ligneChaine({ etat: "valide", certificats: 2, emetteurs: ["AC À", "AC R"], message: null }),
      { texte: "présente (2 certificats)", alerte: false });
  });

  it("valide avec un seul certificat : singulier", () => {
    assert.equal(ligneChaine({ etat: "valide", certificats: 1 }).texte, "présente (1 certificat)");
  });

  it("invalide : alerte avec le motif", () => {
    assert.deepEqual(ligneChaine({ etat: "invalide", certificats: 0, message: "AC emettrice absente de la chaîne" }),
      { etiquette: "invalide", texte: "AC emettrice absente de la chaîne", alerte: true });
  });

  it("invalide sans motif : alerte quand meme", () => {
    const l = ligneChaine({ etat: "invalide" });
    assert.equal(l.alerte, true);
    assert.equal(l.texte, "motif non précisé");
  });

  it("etat inconnu : traite comme une alerte, jamais comme valide", () => {
    assert.equal(ligneChaine({ etat: "autre" }).alerte, true);
  });

  it("champ absent (API plus ancienne) : pas de ligne", () => {
    assert.equal(ligneChaine(undefined), null);
    assert.equal(ligneChaine(null), null);
  });
});
