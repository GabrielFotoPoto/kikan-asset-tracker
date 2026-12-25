/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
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
import { readFileSync } from "node:fs";
import { SECTIONS_PARAMETRAGE, sectionDeAdresse, themeDeAdresse } from "./parametrage.js";
import { sectionsDuTheme, themeDeSection } from "./parametrageThemes.js";

test("la section Accueil est rangee dans Support et conformite et lue dans l'adresse", () => {
  assert.ok(SECTIONS_PARAMETRAGE.some(([cle]) => cle === "accueil"));
  assert.equal(themeDeSection("accueil"), "support");
  assert.ok(sectionsDuTheme("support").includes("accueil"));
  assert.equal(sectionDeAdresse("?onglet=accueil"), "accueil");
  assert.equal(themeDeAdresse("?onglet=accueil"), "support");
});

test("la carte Accueil charge et enregistre /parametres/accueil, sans 90 en dur", () => {
  const source = readFileSync(new URL("./pages/parametres/ThemeSupport.jsx", import.meta.url), "utf8");
  assert.match(source, /case "accueil": return <AccueilSettings/);
  assert.match(source, /api\.get\("\/parametres\/accueil"\)/);
  assert.match(source, /api\.put\("\/parametres\/accueil"/);
  assert.match(source, /jours_sortis_recents/);
  assert.match(source, /min=\{data\.min\}/);
  assert.match(source, /max=\{data\.max\}/);
  assert.doesNotMatch(source, /90\s*jours/);
});
