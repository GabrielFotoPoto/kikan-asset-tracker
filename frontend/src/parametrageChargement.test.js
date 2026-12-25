/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (DeepSeek).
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

// Parametrage > Support > Tickets : les reglages n'affichent leurs champs et Enregistrer qu'apres le chargement,
// et un chargement en echec ne permet pas d'enregistrer les valeurs par defaut.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ici = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(join(ici, "pages/parametres/ThemeSupport.jsx"), "utf-8");
const tickets = source.slice(source.indexOf("function TicketsSettings("), source.indexOf("// Contenu du theme"));
const pdf = source.slice(source.indexOf("function PdfTemplate("), source.indexOf("function Etat("));

test("Support > Tickets : chargement initial avec l'ecran d'attente, sans champs ni Enregistrer", () => {
  assert.match(tickets, /const \[charge, setCharge\] = useState\(false\)/);
  assert.match(tickets, /if \(!charge\) return <Loading label=\{t\("commun\.chargement"\)\} \/>;/);
  assert.match(tickets, /setCharge\(true\)/, "le chargement abouti rend les reglages utilisables");
});

test("Support > Tickets : aucun enregistrement tant que le chargement n'a pas abouti", () => {
  assert.match(tickets, /const saveCfg = async \(e\) => \{\s*e\.preventDefault\(\);\s*if \(!charge\) return;/);
  assert.match(tickets, /const saveCorrectifs = async \(e\) => \{\s*e\.preventDefault\(\);\s*if \(!charge\) return;/);
});

test("Support > PDF : chargement initial avec l'ecran d'attente et saisie gardee apres depot du logo", () => {
  assert.match(pdf, /const \[charge, setCharge\] = useState\(false\)/);
  assert.match(pdf, /if \(!charge\) return <Loading label=\{t\("commun\.chargement"\)\} \/>;/);
  assert.match(pdf, /setCharge\(true\)/);
  assert.match(pdf, /const save = async \(e\) => \{\s*e\.preventDefault\(\);\s*if \(!charge\) return;/);
  assert.doesNotMatch(pdf, /await load\(\);/, "le depot du logo ne doit pas recharger le formulaire");
});
