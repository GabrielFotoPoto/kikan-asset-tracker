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

// Bloc « Texte de la charte » de PolicyViewer (lot P5-1, #166) : fonctions pures et garde-fou statique
// (le texte extrait d'un PDF depose est une donnee non fiable : jamais de HTML injecte dans le composant).
import { test } from "node:test";

import assert from "node:assert/strict";

import { readFileSync } from "node:fs";

import { dirname, join } from "node:path";

import { fileURLToPath } from "node:url";

import {
  altPageCharte, messageStatutTexte, PHRASE_AIDE_LECTURE, PHRASE_PAGE_SANS_TEXTE, PHRASE_TRONQUE,
} from "./texteCharte.js";


const RACINE = dirname(fileURLToPath(import.meta.url));

const TEXTE = {
  statut: "complet", nb_pages: 2, pages_sans_texte: [2], tronque: false,
  pages: [{ page: 1, texte: "DEMO-ALPHA" }, { page: 2, texte: "" }],
};

test("alt des images : court au depart, enrichi quand le texte est charge, court pour une page sans texte", () => {
  assert.equal(altPageCharte(1, 2, null), "Charte, page 1 sur 2");
  assert.equal(altPageCharte(1, 2, TEXTE),
    "Charte, page 1 sur 2. Texte de cette page : voir la zone « Texte de la charte » sous les pages.");
  assert.equal(altPageCharte(2, 2, TEXTE), "Charte, page 2 sur 2");
  assert.equal(altPageCharte(1, 2, { ...TEXTE, statut: "absent" }), "Charte, page 1 sur 2");
  assert.equal(altPageCharte(1, 2, { ...TEXTE, statut: "illisible" }), "Charte, page 1 sur 2");
});

test("message de statut : absent et illisible explicites, sinon null", () => {
  assert.match(messageStatutTexte("absent"), /pas de texte lisible/);
  assert.match(messageStatutTexte("illisible"), /pas pu être extrait/);
  assert.equal(messageStatutTexte("complet"), null);
  assert.equal(messageStatutTexte("partiel"), null);
});

test("phrases d'interface : aide a la lecture, le document signe fait foi, page sans texte, troncature", () => {
  assert.match(PHRASE_AIDE_LECTURE, /extrait automatiquement/);
  assert.match(PHRASE_AIDE_LECTURE, /document signé est le PDF de la charte/);
  assert.match(PHRASE_AIDE_LECTURE, /c'est lui qui fait foi/);
  assert.match(PHRASE_PAGE_SANS_TEXTE, /consultez l'image de la page/);
  assert.match(PHRASE_TRONQUE, /tronqué/);
});

test("PolicyViewer.jsx ne rend jamais de HTML injecte (texte React uniquement)", () => {
  const src = readFileSync(join(RACINE, "components", "PolicyViewer.jsx"), "utf8");
  assert.ok(!/dangerouslySetInnerHTML|innerHTML/.test(src), "aucun dangerouslySetInnerHTML ni innerHTML");
  assert.match(src, /<details/);
  assert.match(src, /Texte de la charte \(aide à la lecture\)/);
  assert.match(src, /tabIndex=\{0\}/);
});
