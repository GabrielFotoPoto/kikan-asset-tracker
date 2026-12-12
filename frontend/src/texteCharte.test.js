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

// Texte extrait de la charte (RGAA 1.1 et 1.8, lot P5-1) : textes d'interface et noms accessibles (fonctions pures).
// Le rendu du texte (echappement React, aucune injection) est verifie par la statique (accessibiliteStatique.test.js)
// et par le parcours E2E (tests/e2e/parcours/20-charte-texte.spec.js) : le depot n'a ni jsdom ni testing-library.
import { afterEach, test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { LANGUE_DEFAUT, definirLangue } from "./i18n.js";
import {
  PHRASE_AIDE, TITRE_BLOC, altPage, empreinteCourte, messagePage, messageStatut, phraseAide, repereTexte, titreBloc,
} from "./texteCharte.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

const pages = [{ page: 1, texte: "DEMO-ALPHA" }, { page: 2, texte: "" }];

test("avant le chargement du texte, le nom des images reste le nom court", () => {
  assert.equal(altPage(1, 2, null), "Charte, page 1 sur 2");
});

test("apres chargement, une page avec texte renvoie vers la zone de texte", () => {
  assert.equal(altPage(1, 2, { statut: "partiel", pages }),
    "Charte, page 1 sur 2. Texte de cette page : voir la zone « Texte de la charte » sous les pages.");
});

test("une page sans texte, ou un statut absent ou illisible, garde le nom court", () => {
  assert.equal(altPage(2, 2, { statut: "partiel", pages }), "Charte, page 2 sur 2");
  assert.equal(altPage(1, 2, { statut: "absent", pages: [{ page: 1, texte: "" }] }), "Charte, page 1 sur 2");
  assert.equal(altPage(1, 2, { statut: "illisible", pages: [{ page: 1, texte: "\ufffd\ufffd" }] }), "Charte, page 1 sur 2");
});

test("la phrase d'aide dit que le document signe est le PDF et qu'il fait foi", () => {
  assert.match(PHRASE_AIDE, /extrait automatiquement/);
  assert.match(PHRASE_AIDE, /Le document signé est le PDF de la charte/);
  assert.match(PHRASE_AIDE, /c'est lui qui fait foi/);
  assert.match(PHRASE_AIDE, /texte masqué \(invisible à l'écran\) ou omettre du texte visible/);
  assert.equal(TITRE_BLOC, "Texte de la charte (aide à la lecture)");
});

test("messages par statut : absent et illisible remplacent le texte, complet et partiel non", () => {
  assert.match(messageStatut({ statut: "absent" }), /texte n'est pas disponible/);
  assert.match(messageStatut({ statut: "illisible" }), /texte n'est pas lisible/);
  assert.equal(messageStatut({ statut: "complet" }), null);
  assert.equal(messageStatut({ statut: "partiel" }), null);
});

test("page sans texte : renvoi vers l'image ; page avec texte : aucun message", () => {
  assert.equal(messagePage({ page: 2, texte: "" }), "Cette page ne contient pas de texte lisible, consultez l'image de la page.");
  assert.equal(messagePage({ page: 1, texte: "x" }), null);
  assert.equal(messagePage({ page: 3, texte: " \n " }), "Cette page ne contient pas de texte lisible, consultez l'image de la page.");
});

test("repere de page et empreinte courte", () => {
  assert.equal(repereTexte(2, 5), "Page 2 sur 5");
  assert.equal(empreinteCourte("0123456789abcdef0123"), "0123456789ab");
  assert.equal(empreinteCourte(null), "");
});

test("le composant n'injecte jamais de HTML : texte rendu comme enfant React, sans innerHTML", () => {
  const source = readFileSync(fileURLToPath(new URL("./components/PolicyViewer.jsx", import.meta.url)), "utf8");
  assert.doesNotMatch(source, /dangerouslySetInnerHTML|innerHTML|insertAdjacentHTML|marked|markdown/i);
  assert.match(source, /\{\s*p\.texte\s*\}/);
});

test("en anglais, les libelles d'aide de PolicyViewer passent en anglais", () => {
  definirLangue("en");
  assert.equal(titreBloc(), "Policy text (reading aid)");
  assert.match(phraseAide(), /The signed document is the policy PDF/);
  assert.equal(altPage(1, 2, null), "Policy, page 1 of 2");
  assert.equal(repereTexte(2, 5), "Page 2 of 5");
  assert.match(messageStatut({ statut: "absent" }), /not available/);
});
