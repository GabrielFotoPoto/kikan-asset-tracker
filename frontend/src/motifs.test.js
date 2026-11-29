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
import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import * as motifs from "./motifs.js";

// Le navigateur applique un motif `pattern` a la valeur entiere, avec le drapeau `v`.
const commeLeNavigateur = (motif) => new RegExp(`^(?:${motif})$`, "v");

const SRC = path.dirname(fileURLToPath(import.meta.url));
const sources = readdirSync(SRC, { recursive: true })
  .filter((f) => /\.jsx?$/.test(f) && !/\.test\.js$/.test(f))
  .map((f) => ({ fichier: f, texte: readFileSync(path.join(SRC, f), "utf8") }));
const attributs = sources.flatMap(({ fichier, texte }) =>
  [...texte.matchAll(/\bpattern=(\{[^}]*\}|"[^"]*"|'[^']*')/g)].map((m) => ({ fichier, valeur: m[1] })));

describe("motifs des attributs pattern", () => {
  it("chaque motif exporte se compile en mode v, comme dans Chrome", () => {
    const noms = Object.keys(motifs);
    assert.ok(noms.length > 0);
    for (const nom of noms) {
      assert.doesNotThrow(() => commeLeNavigateur(motifs[nom]), `${nom} invalide en mode v`);
    }
  });

  it("l'interface n'ecrit aucun motif en dur : chaque pattern vient de motifs.js", () => {
    assert.ok(attributs.length > 0, "aucun attribut pattern trouve : le test ne verifierait rien");
    for (const { fichier, valeur } of attributs) {
      const nom = valeur.match(/^\{\s*(\w+)\s*\}$/)?.[1];
      assert.ok(nom && Object.hasOwn(motifs, nom), `${fichier} : pattern=${valeur} doit etre une constante de motifs.js`);
    }
  });

  it("un motif non echappe est bien refuse en mode v (garde du test)", () => {
    assert.throws(() => commeLeNavigateur("[a-z][a-z0-9_-]{1,29}"), SyntaxError);
  });
});

describe("MOTIF_SOURCE_JETON suit la regle du serveur", () => {
  const motif = commeLeNavigateur(motifs.MOTIF_SOURCE_JETON);
  const serveur = /^[a-z][a-z0-9_-]{1,29}$/;
  const acceptes = ["api", "ab", "glpi", "ocs_inventory", "script-rh", "a1", "a" + "b".repeat(29)];
  const refuses = ["", "a", "Api", "GLPI", "1api", "_api", "-api", "mon api", "api.rh", "api/rh", "apie\u0301",
    "\u00e9quipe", "api\n", "a" + "b".repeat(30)];

  it("accepte les identifiants valides", () => {
    for (const v of acceptes) {
      assert.ok(serveur.test(v), `jeu de test : ${v} devrait etre valide cote serveur`);
      assert.ok(motif.test(v), `${v} devrait etre accepte`);
    }
  });

  it("refuse ce que le serveur refuse", () => {
    for (const v of refuses) {
      assert.ok(!serveur.test(v), `jeu de test : ${JSON.stringify(v)} devrait etre refuse cote serveur`);
      assert.ok(!motif.test(v), `${JSON.stringify(v)} devrait etre refuse`);
    }
  });
});
