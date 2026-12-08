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

// Etats vides illustres (lot A2, charte Nuit) : traces SVG en ligne, accessibilite decorative, action de sortie unique et CSS.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  ILLUSTRATIONS_VIDE, NOMS_ILLUSTRATIONS_VIDE, actionUniqueEtatVide, definitionIllustrationVide,
} from "./illustrationsVide.js";

test("illustrations d'etat vide : chaque definition possede un viewBox, une epaisseur et des formes SVG au trait", () => {
  assert.deepEqual(NOMS_ILLUSTRATIONS_VIDE, ["vide", "boite", "ticket", "courbe", "recu", "ok"]);
  for (const nom of NOMS_ILLUSTRATIONS_VIDE) {
    const def = ILLUSTRATIONS_VIDE[nom];
    assert.match(def.viewBox, /^0 0 \d+ \d+$/, `${nom} : viewBox invalide`);
    assert.match(def.strokeWidth, /^\d+(?:\.\d+)?$/, `${nom} : strokeWidth invalide`);
    assert.ok(Array.isArray(def.formes) && def.formes.length > 0, `${nom} : formes manquantes`);
    for (const [balise, attrs] of def.formes) {
      assert.ok(["circle", "path", "rect", "line"].includes(balise), `${nom} : balise SVG inattendue ${balise}`);
      assert.equal(typeof attrs, "object");
      assert.equal(attrs.style, undefined, `${nom} : aucun style en ligne autorise`);
    }
  }
});

test("definitionIllustrationVide : retourne l'illustration demandee ou se replie sur vide", () => {
  assert.equal(definitionIllustrationVide("boite"), ILLUSTRATIONS_VIDE.boite);
  assert.equal(definitionIllustrationVide("ticket"), ILLUSTRATIONS_VIDE.ticket);
  assert.equal(definitionIllustrationVide("courbe"), ILLUSTRATIONS_VIDE.courbe);
  assert.equal(definitionIllustrationVide("recu"), ILLUSTRATIONS_VIDE.recu);
  assert.equal(definitionIllustrationVide("ok"), ILLUSTRATIONS_VIDE.ok);
  assert.equal(definitionIllustrationVide("inconnue"), ILLUSTRATIONS_VIDE.vide);
  assert.equal(definitionIllustrationVide(), ILLUSTRATIONS_VIDE.vide);
});

test("actionUniqueEtatVide : garantit au plus une action de sortie et ignore les valeurs vides", () => {
  const btnA = { type: "Bouton", label: "Effacer" };
  const btnB = { type: "Bouton", label: "Autre" };
  assert.equal(actionUniqueEtatVide(null, []), null);
  assert.equal(actionUniqueEtatVide(undefined, [false, null, "   ", undefined]), null);
  assert.equal(actionUniqueEtatVide(btnA, [btnB]), btnA);
  assert.equal(actionUniqueEtatVide(null, [false, btnA, btnB]), btnA);
  assert.equal(actionUniqueEtatVide(null, btnB), btnB);
});

test("contrat composant et CSS : SVG decoratif aria-hidden, titre sans saut de niveau, aucun style inline", () => {
  const illuSource = readFileSync(new URL("./components/charte/IllustrationVide.jsx", import.meta.url), "utf8");
  assert.match(illuSource, /aria-hidden="true"/);
  assert.match(illuSource, /focusable="false"/);
  assert.match(illuSource, /fill="none"/);
  assert.match(illuSource, /stroke="currentColor"/);
  assert.doesNotMatch(illuSource, /\bstyle\s*=/);

  const stateSource = readFileSync(new URL("./components/State.jsx", import.meta.url), "utf8");
  assert.match(stateSource, /<IllustrationVide\s+nom=\{illustration\}\s*\/>/);
  assert.match(stateSource, /className="k-vide-titre"/);
  assert.match(stateSource, /<Titre className="k-vide-titre">\{title\}<\/Titre>/);
  assert.match(stateSource, /const Titre = compact \? "h3" : "h2"/);
  const introuvable = readFileSync(new URL("./components/PageIntrouvable.jsx", import.meta.url), "utf8");
  assert.match(introuvable, /<p className="code" aria-hidden="true">404<\/p>/);
  assert.match(stateSource, /actionUniqueEtatVide/);
  assert.doesNotMatch(stateSource, /<h[1-6]\b/);

  const css = readFileSync(new URL("./styles.css", import.meta.url), "utf8");
  for (const selecteur of [".state-empty, .k-vide", ".k-vide-illu", ".k-vide-titre", ".k-vide-texte", ".k-vide-actions", ".k-vide.k-vide-petit"]) {
    assert.ok(css.includes(selecteur), `selecteur absent de styles.css : ${selecteur}`);
  }
  assert.ok(css.includes("prefers-reduced-motion: reduce"));
});
