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

// Critere 7 de l'issue #486 : le code de delegation reste dans l'etat du composant. Garde statique sur le source ; le parcours
// navigateur (tests/e2e/parcours/25-delegation-assistant.spec.js) verifie le comportement reel (stockage, adresse, rechargement).
const source = readFileSync(fileURLToPath(new URL("./components/DelegationAssistant.jsx", import.meta.url)), "utf8");
const code = source.split("\n").filter((ligne) => !/^\s*(\/\/|\*)/.test(ligne)).join("\n");

describe("le code de delegation ne quitte jamais l'etat du composant", () => {
  it("aucun stockage du navigateur, cookie, historique, adresse, journal ni notification", () => {
    const interdits = [/localStorage/, /sessionStorage/, /indexedDB/, /document\.cookie/, /history\./, /location\./, /useNavigate/,
      /navigate\(/, /console\./, /useNotify/, /Feedback/, /setSearchParams/, /BroadcastChannel/, /postMessage/, /caches\./];
    for (const interdit of interdits) assert.doesNotMatch(code, interdit, `motif interdit : ${interdit}`);
  });

  it("le code n'entre que dans le champ en lecture seule et le presse-papiers", () => {
    const usages = code.split("\n").filter((ligne) => /code\.valeur/.test(ligne));
    assert.equal(usages.length, 2, usages.join(" | "));
    assert.ok(usages.some((ligne) => /clipboard\.writeText\(code\.valeur\)/.test(ligne)));
    assert.ok(usages.some((ligne) => /value=\{code\.valeur\}/.test(ligne)));
  });

  it("le code est efface a la mise en cache de la page ; un seul champ le porte, en lecture seule", () => {
    assert.match(code, /addEventListener\("pagehide"/);
    assert.equal((code.match(/<textarea/g) || []).length, 1);
    assert.match(code, /<textarea[^>]*readOnly/s);
  });

  it("pas de bouton Prolonger ni Afficher (choix valides le 2026-12-11)", () => {
    assert.doesNotMatch(code, /Prolonger/);
    assert.doesNotMatch(code, />\s*Afficher/);
  });
});
