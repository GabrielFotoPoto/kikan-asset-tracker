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

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const RACINE = fileURLToPath(new URL(".", import.meta.url));

function jsx(dossier) {
  return readdirSync(dossier, { withFileTypes: true }).flatMap((e) => {
    const chemin = join(dossier, e.name);
    if (e.isDirectory()) return jsx(chemin);
    return e.name.endsWith(".jsx") ? [chemin] : [];
  });
}

test("tout lien target=_blank passe par LienExterne, qui annonce « nouvelle fenêtre » (RGAA 6.1, S32)", () => {
  const composant = readFileSync(join(RACINE, "components", "LienExterne.jsx"), "utf8");
  assert.match(composant, /t\("cadre\.lien_externe\.nouvelle_fenetre"\)/);
  assert.match(composant, /rel="noopener noreferrer"/);
  const fautifs = jsx(RACINE).filter((f) => !f.endsWith("LienExterne.jsx") && /target="_blank"/.test(readFileSync(f, "utf8")));
  assert.deepEqual(fautifs, []);
});
