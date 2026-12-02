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

// Contrastes des jetons de la charte (styles.css) : chaque paire d'usage doit rester conforme a WCAG 2.2 AA, en clair et
// en sombre. Texte : 4,5:1 (1.4.3). Composant ou repere graphique : 3:1 (1.4.11). Barres translucides : la barre est
// composee sur le pire contenu qui peut defiler dessous, le texte le plus contraste de la page (--ink : quasi noir en
// clair, quasi blanc en sombre). Ajouter ici toute nouvelle paire texte/fond introduite par la charte.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { analyser, composer, contraste, couleur, lireJetons, ratio } from "./contrastes.js";

const CSS = readFileSync(new URL("./styles.css", import.meta.url), "utf8");
const JETONS = lireJetons(CSS);
const TEXTE = 4.5;
const GRAPHIQUE = 3;

// [texte ou repere, fond, seuil, usage, contenu qui defile sous une barre translucide]
const PAIRES = [
  ...["--bg", "--card", "--surface-2"].flatMap((fond) => [
    ["--ink", fond, TEXTE, "texte principal"],
    ["--ink-2", fond, TEXTE, "texte secondaire"],
    ["--muted", fond, TEXTE, "texte attenue, en-tetes de tableau"],
    ["--link", fond, TEXTE, "lien et bouton secondaire"],
    ["--danger", fond, TEXTE, "message d'erreur, chiffre en alerte"],
    ["--field", fond, GRAPHIQUE, "bordure de champ"],
    ["--focus", fond, GRAPHIQUE, "anneau de focus"],
  ]),
  ["--ink", "--input-bg", TEXTE, "saisie"],
  ["--field", "--input-bg", GRAPHIQUE, "bordure de champ sur sa saisie"],
  ["--on-brand", "--brand", TEXTE, "bouton principal"],
  ["--on-brand", "--brand-survol", TEXTE, "bouton principal survole"],
  ["--brand", "--card", GRAPHIQUE, "limite du bouton principal"],
  ["--on-danger", "--danger-fill", TEXTE, "bouton de suppression"],
  ["--on-danger", "--danger-fill-survol", TEXTE, "bouton de suppression survole"],
  ["--danger-fill", "--card", GRAPHIQUE, "limite du bouton de suppression"],
  ["--danger", "--danger-bg", GRAPHIQUE, "bordure du bouton danger discret survole"],
  ["--focus", "--danger-bg", GRAPHIQUE, "anneau de focus sur bouton danger discret survole"],
  ["--soft-ink", "--soft", TEXTE, "option active de la palette, ligne choisie"],
  ["--soft-ink", "--soft-2", TEXTE, "pastille de filtre survolee"],
  ["--soft-ink", "--info-bg", TEXTE, "badge et note d'information"],
  ["--ok-ink", "--ok-bg", TEXTE, "badge et note de reussite"],
  ["--on-ok", "--ok", TEXTE, "pastille pleine de reussite"],
  ["--ok", "--card", GRAPHIQUE, "interrupteur active"],
  ["--warn", "--warn-bg", TEXTE, "badge attention"],
  ["--warn", "--card", TEXTE, "texte attention"],
  ["--ink", "--warn-bg", TEXTE, "note interne d'un ticket"],
  ["--muted", "--warn-bg", TEXTE, "date d'une note interne"],
  ["--danger", "--danger-bg", TEXTE, "badge danger"],
  ["--err-ink", "--err-bg", TEXTE, "message d'erreur encadre"],
  ["--accent", "--card", GRAPHIQUE, "repere orange (aujourd'hui, etape courante)"],
  ["--ink", "--seg-actif", TEXTE, "controle segmente : choix actif"],
  ["--ink-2", "--seg-fond", TEXTE, "controle segmente : autres choix"],
  ["--ink-2", "--surface-2", TEXTE, "touche de raccourci"],
  ["--menu-ink", "--menu-bg", TEXTE, "entree de la barre laterale (repli opaque)"],
  ["--menu-ink", "--menu-survol", TEXTE, "entree survolee"],
  ["--menu-ink-2", "--menu-bg", TEXTE, "titre de section, sous-titre"],
  ["--menu-actif-ink", "--menu-actif-bg", TEXTE, "entree courante"],
  ["--menu-actif-bg", "--menu-bg", GRAPHIQUE, "repere de l'entree courante"],
  ["--menu-badge-ink", "--menu-badge-bg", TEXTE, "compteur du menu"],
  ["--on-danger", "--danger-fill", TEXTE, "compteur du menu en alerte"],
  ["--menu-focus", "--menu-bg", GRAPHIQUE, "focus dans la barre laterale"],
  ["--menu-ink", "--barre-laterale-translucide", TEXTE, "barre laterale translucide", "--ink"],
  ["--menu-ink-2", "--barre-laterale-translucide", TEXTE, "titre de section sur barre translucide", "--ink"],
  ["--menu-focus", "--barre-laterale-translucide", GRAPHIQUE, "focus sur barre translucide", "--ink"],
  ["--ink", "--barre-translucide", TEXTE, "barre d'outils translucide", "--ink"],
  ["--muted", "--barre-translucide", TEXTE, "fil d'Ariane sur barre translucide", "--ink"],
  ["--link", "--barre-translucide", TEXTE, "lien du fil d'Ariane", "--ink"],
  ["--ink-2", "--surface-2", TEXTE, "bouton de recherche de la barre d'outils"],
  ["--field", "--barre-translucide", GRAPHIQUE, "bordure du bouton de recherche", "--ink"],
];

for (const theme of ["clair", "sombre"]) {
  for (const [avant, fond, seuil, usage, sous] of PAIRES) {
    test(`${theme} : ${usage} (${avant} sur ${fond}) >= ${seuil}:1`, () => {
      const r = contraste(JETONS, avant, fond, theme, sous);
      assert.ok(r >= seuil, `${r.toFixed(2)}:1 seulement`);
    });
  }
}

test("tous les jetons de couleur cites sont definis dans styles.css", () => {
  for (const [avant, fond, , , sous] of PAIRES) {
    for (const nom of [avant, fond, sous].filter(Boolean)) assert.ok(JETONS[nom], `${nom} absent de :root`);
  }
});

test("le bleu d'action de la charte est #0a58cc en clair", () => {
  assert.deepEqual(couleur(JETONS, "--brand", "clair"), [10, 88, 204, 1]);
});

test("ratio : noir sur blanc 21:1, blanc sur blanc 1:1", () => {
  assert.equal(Math.round(ratio(analyser("#000"), analyser("#ffffff"))), 21);
  assert.equal(ratio(analyser("#fff"), analyser("#fff")), 1);
});

test("composition d'une couleur translucide sur un fond", () => {
  assert.deepEqual(composer(analyser("rgba(255, 255, 255, 0.5)"), analyser("#000000")), [127.5, 127.5, 127.5, 1]);
});

test("light-dark et alias var() sont resolus ; une couleur inconnue est refusee", () => {
  const j = lireJetons(":root {\n  --a: light-dark(#111111, rgba(1, 2, 3, 0.5));\n  /* --z: #000; */\n  --b: var(--a);\n}");
  assert.deepEqual(couleur(j, "--b", "clair"), [17, 17, 17, 1]);
  assert.deepEqual(couleur(j, "--b", "sombre"), [1, 2, 3, 0.5]);
  assert.equal(j["--z"], undefined);
  assert.throws(() => analyser("hsl(0 0% 0%)"));
  assert.throws(() => contraste(j, "--a", "--b", "sombre"), /translucide/);
});
