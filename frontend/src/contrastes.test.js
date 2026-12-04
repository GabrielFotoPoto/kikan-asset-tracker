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
  ["--disabled-ink", "--disabled-bg", TEXTE, "champ desactive"],
  ["--on-brand", "--brand", TEXTE, "bouton principal"],
  ["--on-brand", "--brand-survol", TEXTE, "bouton principal survole"],
  ["--brand", "--card", GRAPHIQUE, "limite du bouton principal"],
  ["--brand", "--surface-2", GRAPHIQUE, "arc d'action de l'anneau SVG sur piste"],
  ["--link", "--soft", TEXTE, "bouton secondaire survole"],
  ["--on-danger", "--danger-fill", TEXTE, "bouton de suppression"],
  ["--on-danger", "--danger-fill-survol", TEXTE, "bouton de suppression survole"],
  ["--danger-fill", "--card", GRAPHIQUE, "limite du bouton de suppression"],
  ["--danger", "--danger-bg", GRAPHIQUE, "bordure du bouton danger discret survole"],
  ["--focus", "--danger-bg", GRAPHIQUE, "anneau de focus sur bouton danger discret survole"],
  ["--soft-ink", "--soft", TEXTE, "option active de la palette, ligne choisie"],
  ["--soft-ink", "--soft-2", TEXTE, "pastille de filtre survolee"],
  ["--soft-ink", "--info-bg", TEXTE, "badge, note et carte d'attention d'information"],
  ["--ink", "--info-bg", TEXTE, "texte sur carte d'attention info"],
  ["--muted", "--info-bg", TEXTE, "aide sur carte d'attention info"],
  ["--brand", "--info-bg", GRAPHIQUE, "bouton d'action sur carte d'attention info"],
  ["--ok-ink", "--ok-bg", TEXTE, "badge, note et carte de reussite"],
  ["--ink", "--ok-bg", TEXTE, "texte sur carte de reussite"],
  ["--muted", "--ok-bg", TEXTE, "aide sur carte de reussite"],
  ["--brand", "--ok-bg", GRAPHIQUE, "bouton d'action sur carte de reussite"],
  ["--ok-ink", "--card", TEXTE, "libelle d'interrupteur active"],
  ["--on-ok", "--ok", TEXTE, "pastille pleine de reussite et pouce d'interrupteur"],
  ["--ok", "--card", GRAPHIQUE, "interrupteur active"],
  ["--warn", "--warn-bg", TEXTE, "badge et carte attention"],
  ["--warn", "--card", TEXTE, "texte attention"],
  ["--on-warn", "--warn", TEXTE, "texte sur pastille pleine attention"],
  ["--ink", "--warn-bg", TEXTE, "note interne d'un ticket"],
  ["--muted", "--warn-bg", TEXTE, "date d'une note interne et aide de carte attention"],
  ["--brand", "--warn-bg", GRAPHIQUE, "bouton d'action sur carte attention"],
  ["--danger", "--danger-bg", TEXTE, "badge et carte danger"],
  ["--ink", "--danger-bg", TEXTE, "texte sur carte danger"],
  ["--muted", "--danger-bg", TEXTE, "aide sur carte danger"],
  ["--brand", "--danger-bg", GRAPHIQUE, "bouton d'action sur carte danger"],
  ["--err-ink", "--err-bg", TEXTE, "message d'erreur encadre"],
  ["--accent", "--bg", GRAPHIQUE, "repere orange sur le fond"],
  ["--accent", "--card", GRAPHIQUE, "repere orange (aujourd'hui, etape courante)"],
  ["--accent", "--surface-2", GRAPHIQUE, "arc orange de l'anneau SVG sur piste"],
  ["--on-accent", "--accent", TEXTE, "texte navy sur repere orange (blanc refuse)"],
  ["--ink", "--seg-actif", TEXTE, "controle segmente : choix actif"],
  ["--ink-2", "--seg-fond", TEXTE, "controle segmente : autres choix"],
  ["--ink-2", "--surface-2", TEXTE, "touche de raccourci"],
  ["--ok-ink", "--surface-2", TEXTE, "point de verification valide de l'assistant jeton"],
  ["--warn", "--surface-2", TEXTE, "point de verification a revoir de l'assistant jeton"],
  ["--brand", "--soft", GRAPHIQUE, "bordure de pastille confirmation et carte radio choisie"],
  ["--menu-ink", "--menu-bg", TEXTE, "entree de la barre laterale (repli opaque)"],
  ["--menu-ink", "--menu-survol", TEXTE, "entree survolee"],
  ["--menu-ink-2", "--menu-bg", TEXTE, "titre de section, sous-titre"],
  ["--menu-ink-2", "--menu-survol", TEXTE, "titre de section survole"],
  ["--menu-actif-ink", "--menu-actif-bg", TEXTE, "entree courante et son badge inverse"],
  ["--menu-actif-bg", "--menu-bg", GRAPHIQUE, "repere de l'entree courante"],
  ["--menu-badge-ink", "--menu-badge-bg", TEXTE, "compteur du menu"],
  ["--danger-fill", "--menu-bg", GRAPHIQUE, "compteur du menu en alerte sur barre laterale"],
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
  ["--ink", "--halo-cyan", TEXTE, "titre d'accueil sur halo cyan", "--bg"],
  ["--ink-2", "--halo-cyan", TEXTE, "phrase de resume d'accueil sur halo cyan", "--bg"],
  ["--muted", "--halo-cyan", TEXTE, "date d'accueil sur halo cyan", "--bg"],
  ["--ink", "--halo-orange", TEXTE, "titre d'accueil sur halo orange", "--bg"],
  ["--ink-2", "--halo-orange", TEXTE, "phrase de resume d'accueil sur halo orange", "--bg"],
  ["--muted", "--halo-orange", TEXTE, "date d'accueil sur halo orange", "--bg"],
  ["--muted", "--input-bg", TEXTE, "texte indicatif dans le champ central"],
  ["--ink-2", "--ok-bg", TEXTE, "phrase de l'etat Tout est a jour"],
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

test("le bleu d'action de la charte est #0a58cc en clair et le theme clair reste intact", () => {
  assert.deepEqual(couleur(JETONS, "--brand", "clair"), [10, 88, 204, 1]);
  assert.deepEqual(couleur(JETONS, "--bg", "clair"), [242, 242, 245, 1]);
  assert.deepEqual(couleur(JETONS, "--card", "clair"), [255, 255, 255, 1]);
  assert.deepEqual(couleur(JETONS, "--line", "clair"), [224, 224, 230, 1]);
});

test("palette Nuit : bleu nuit, filets opaques, cyan d'action et refus du texte blanc sur orange", () => {
  assert.deepEqual(couleur(JETONS, "--bg", "sombre"), [12, 18, 34, 1]);
  assert.deepEqual(couleur(JETONS, "--card", "sombre"), [17, 26, 46, 1]);
  assert.deepEqual(couleur(JETONS, "--line", "sombre"), [38, 49, 69, 1]);
  assert.deepEqual(couleur(JETONS, "--bord-carte", "sombre"), [38, 49, 69, 1]);
  assert.deepEqual(couleur(JETONS, "--ink", "sombre"), [226, 232, 240, 1]);
  assert.deepEqual(couleur(JETONS, "--muted", "sombre"), [154, 168, 189, 1]);
  assert.deepEqual(couleur(JETONS, "--brand", "sombre"), [6, 182, 212, 1]);
  assert.deepEqual(couleur(JETONS, "--on-brand", "sombre"), [12, 18, 34, 1]);
  assert.deepEqual(couleur(JETONS, "--accent", "sombre"), [232, 97, 58, 1]);
  assert.deepEqual(couleur(JETONS, "--ok", "sombre"), [53, 211, 157, 1]);
  assert.deepEqual(couleur(JETONS, "--warn", "sombre"), [255, 209, 102, 1]);
  assert.ok(contraste(JETONS, "--on-brand", "--brand", "sombre") >= 7.5);
  // Garde-fou : le blanc sur l'orange du logo #e8613a plafonne a 3,39:1 (< 4,5:1) ; --on-accent impose le navy.
  assert.ok(ratio(analyser("#ffffff"), analyser("#e8613a")) < TEXTE);
  assert.ok(contraste(JETONS, "--on-accent", "--accent", "sombre") >= TEXTE);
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

// ---- Mineurs P5-g1 (audit RGAA, defauts S21, S22, S23, S29) : regles de la feuille de styles, pas seulement les jetons ----

// Declarations de la premiere regle dont le selecteur est exactement `selecteur` (hors @media), en objet propriete -> valeur.
function declarations(selecteur) {
  const echappe = selecteur.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const m = new RegExp(`(?:^|\\n)${echappe}\\s*\\{([^}]*)\\}`).exec(CSS);
  assert.ok(m, `regle ${selecteur} absente de styles.css`);
  return Object.fromEntries(
    m[1].split(";").map((d) => d.split(/:(.*)/s)).filter((p) => p[1] !== undefined).map(([k, v]) => [k.trim(), v.trim()]),
  );
}
const jeton = (valeur) => /^var\((--[a-z0-9-]+)\)$/.exec(valeur)?.[1];

test("S21 : tout champ a un texte indicatif en --muted opaque (le defaut du navigateur #757575 donne 4,11:1 en sombre)", () => {
  const regle = declarations("input::placeholder, textarea::placeholder");
  assert.equal(regle.color, "var(--muted)");
  assert.equal(regle.opacity, "1");
  assert.equal(declarations(".k-hero-champ input::placeholder").opacity, "1");
  for (const theme of ["clair", "sombre"]) {
    for (const fond of ["--input-bg", "--card", "--surface-2"]) {
      const r = contraste(JETONS, "--muted", fond, theme);
      assert.ok(r >= TEXTE, `${theme}, texte indicatif sur ${fond} : ${r.toFixed(2)}:1`);
    }
  }
  // Mesure du defaut du navigateur, pour garder la raison de la regle : sous le seuil en sombre.
  assert.ok(ratio(analyser("#757575"), couleur(JETONS, "--input-bg", "sombre")) < TEXTE);
});

test("S22 : l'indicateur de tri inactif n'est plus attenue par l'opacite et atteint 3:1 dans les deux themes", () => {
  const fleche = declarations(".th-fleche");
  assert.ok(!("opacity" in fleche) || Number(fleche.opacity) === 1, `opacity ${fleche.opacity} sur .th-fleche`);
  const nom = jeton(fleche.color);
  assert.ok(nom, "la fleche prend sa couleur d'un jeton (var(--...))");
  for (const theme of ["clair", "sombre"]) {
    for (const fond of ["--bg", "--card", "--surface-2"]) {
      const r = contraste(JETONS, nom, fond, theme);
      assert.ok(r >= GRAPHIQUE, `${theme}, fleche de tri ${nom} sur ${fond} : ${r.toFixed(2)}:1`);
    }
  }
});

test("S23 : aide, sous-titre d'assistant et bouton discret restent au-dessus de 4,5:1 sur toutes leurs surfaces (mesure sur jetons)", () => {
  const usages = [[".k-aide", "color"], [".k-assist-sous", "color"], [".k-btn-discret", "color"]];
  for (const [selecteur, propriete] of usages) {
    const nom = jeton(declarations(selecteur)[propriete]);
    assert.ok(nom, `${selecteur} : couleur par jeton`);
    for (const theme of ["clair", "sombre"]) {
      for (const fond of ["--bg", "--card", "--surface-2", "--soft", "--input-bg"]) {
        const r = contraste(JETONS, nom, fond, theme);
        assert.ok(r >= TEXTE, `${theme}, ${selecteur} (${nom}) sur ${fond} : ${r.toFixed(2)}:1`);
      }
    }
  }
});

test("S29 : les liens d'intitule de « Mes tickets » sont soulignes par une regle CSS portee sur le lien du portail", () => {
  const regle = declarations('.k-tableau td a[href^="/mes-tickets/"]');
  assert.equal(regle["text-decoration"], "underline");
});

test("S30 : les boutons .k-btn peuvent passer a la ligne quand le texte est espace (WCAG 1.4.12) sans changer le rendu normal", () => {
  assert.equal(declarations(".k-btn")["white-space"], "nowrap");
  assert.match(CSS, /@media \(max-width: 480px\)\s*\{[^@]*?\.k-btn\s*\{[^}]*white-space:\s*normal/s);
});

test("S30 : le conteneur defilant contient le texte masque des en-tetes (position: relative), /a-valider a 320 px", () => {
  assert.equal(declarations(".k-defile").position, "relative");
});
