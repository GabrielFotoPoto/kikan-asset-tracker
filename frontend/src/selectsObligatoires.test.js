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
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

const SRC = path.dirname(fileURLToPath(import.meta.url));

// RGAA 8.2 : un <select required> dont la premiere option n'est pas vide rend "required" inoperant
// (le select a toujours une valeur selectionnee, la validation native ne se declenche jamais).
// Chaque select obligatoire doit donc commencer par une option vide, et l'etat initial du
// formulaire doit etre vide pour que la garde native ait un effet.
const FICHIERS_CONCERNES = ["pages/DepartParcours.jsx", "pages/MesTickets.jsx", "pages/Tickets.jsx"];

// Renvoie l'index juste apres la fermeture de la balise ouvrante <Champ ...> dont le "<" est a
// `debut`. Le ">" d'une fleche JSX (=>) ne ferme pas la balise : on l'ignore.
function finBaliseOuvrante(source, debut) {
  for (let i = debut + 1; i < source.length; i++) {
    if (source[i] === ">" && source[i - 1] !== "=") return i + 1;
  }
  return source.length;
}

function selectsObligatoiresSansOptionVide(relatif) {
  const source = readFileSync(path.join(SRC, relatif), "utf8");
  const fautifs = [];
  let obligatoires = 0;
  for (const m of source.matchAll(/<Champ\b/g)) {
    const fin = finBaliseOuvrante(source, m.index);
    const tag = source.slice(m.index, fin);
    if (!/element="select"/.test(tag)) continue;
    if (!/(^|\s)required(\s|>|\/|$)/.test(tag)) continue;
    obligatoires++;
    const premiere = source.slice(fin).match(/^\s*<option\b[^>]*>/);
    if (!premiere || !/value=""/.test(premiere[0])) fautifs.push(relatif);
  }
  return { obligatoires, fautifs };
}

describe("selects obligatoires (RGAA 8.2)", () => {
  it("chaque select required des ecrans concernes commence par une option vide", () => {
    for (const relatif of FICHIERS_CONCERNES) {
      const { obligatoires, fautifs } = selectsObligatoiresSansOptionVide(relatif);
      assert.ok(obligatoires > 0, `${relatif} : aucun select required trouve, le test ne verifierait rien`);
      assert.deepEqual(fautifs, [], `${relatif} : un select required n'a pas d'option vide en premiere position`);
    }
  });

  it("l'etat initial des champs obligatoires est vide", () => {
    const depart = readFileSync(path.join(SRC, "pages/DepartParcours.jsx"), "utf8");
    assert.match(depart, /const \[motif, setMotif\] = useState\(""\)/);
    const tickets = readFileSync(path.join(SRC, "pages/MesTickets.jsx"), "utf8");
    assert.match(tickets, /nature_code: ""/);
    const support = readFileSync(path.join(SRC, "pages/Tickets.jsx"), "utf8");
    assert.match(support, /nature_code: ""/);
  });
});
