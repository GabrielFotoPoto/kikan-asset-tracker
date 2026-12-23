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

// Entre 00h et 02h a Paris, le jour UTC est la veille : les dates montrees ou proposees doivent etre celles du jour local.
import { readFileSync } from "node:fs";
import { it } from "node:test";
import assert from "node:assert/strict";
import { formaterJour } from "./format.js";
import { dansTroisMois, mentionRetour } from "./parc.js";

process.env.TZ = "Europe/Paris";

it("propose le jour local de Paris a 00h30, et non le jour UTC", () => {
  assert.equal(dansTroisMois(new Date("2026-06-14T22:30:00Z")), "2026-09-15");   // 15/06 00h30 a Paris
  assert.equal(dansTroisMois(new Date("2026-01-14T23:30:00Z")), "2026-04-15");   // 15/01 00h30 a Paris
});

it("affiche le jour local d'un horodatage UTC du serveur", () => {
  assert.equal(formaterJour("2026-06-14T22:30:00"), "15/06/2026");
  assert.equal(formaterJour("2026-06-14"), "14/06/2026");
  assert.equal(formaterJour(null), "-");
  assert.match(mentionRetour("2026-06-14T22:30:00"), /15\/06\/2026/);
});

it("ne tronque plus un horodatage du serveur au jour UTC dans les ecrans", () => {
  for (const f of ["pages/Acces.jsx", "pages/ParametresRevue.jsx", "pages/Policies.jsx", "pages/Revues.jsx"]) {
    assert.doesNotMatch(readFileSync(new URL(f, import.meta.url), "utf8"), /(cloture_le|depose_le|String\(d \|\| "").{0,12}slice\(0, 10\)/, f);
  }
});
