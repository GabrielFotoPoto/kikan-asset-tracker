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

// Tableaux en cartes empilees (#166, fiche P5-3, S02 et S25, RGAA 5.6 et 5.7) : node --test frontend/src/tableauxEmpiles.test.js
// Controles statiques sur les sources ; le rendu (arbre d'accessibilite a 390 et 320 px) est verifie par
// tests/e2e/parcours/20-tableaux-empiles.spec.js.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const RACINE = dirname(fileURLToPath(import.meta.url));
const lire = (chemin) => readFileSync(join(RACINE, chemin), "utf8");

// Bloc @media (max-width: 760px) qui porte les regles .k-empilable.
function blocEmpilable() {
  const css = lire("styles.css");
  const debut = css.search(/@media \(max-width: 760px\) \{\r?\n\s*\/\* En-tetes/);
  assert.ok(debut >= 0, "bloc @media des tableaux empiles introuvable");
  const fin = css.indexOf("\n}", debut);
  return css.slice(debut, fin);
}

test("ThTri : l'en-tete triable porte scope=\"col\" et garde aria-sort et son bouton", () => {
  const source = lire("components/ThTri.jsx");
  const th = source.match(/<th\b[^>]*>/s);
  assert.ok(th, "<th> introuvable dans ThTri.jsx");
  assert.match(th[0], /\bscope="col"/);
  assert.match(th[0], /\baria-sort=/);
  assert.match(source, /<button type="button" className="th-tri"/);
});

test("tableaux empiles : le thead n'est plus retire de l'arbre d'accessibilite (pas de display none)", () => {
  const bloc = blocEmpilable();
  assert.ok(!/thead\s*\{[^}]*display:\s*none/.test(bloc), "thead en display: none");
  const regle = bloc.match(/\.k-tableau\.k-empilable thead\s*\{([^}]*)\}/);
  assert.ok(regle, "regle du thead empile introuvable");
  assert.match(regle[1], /position:\s*absolute/);
  assert.match(regle[1], /clip:\s*rect\(0 0 0 0\)/);
});

test("tableaux empiles : au clavier, le bandeau d'en-tetes redevient visible quand un bouton de tri a le focus", () => {
  assert.match(blocEmpilable(), /thead:focus-within/);
});

test("tableaux empiles : le titre de colonne devant la valeur a un texte de remplacement vide, avec repli", () => {
  const bloc = blocEmpilable();
  assert.match(bloc, /content:\s*attr\(data-titre\);[^}]*content:\s*attr\(data-titre\) \/ "";/s);
});
