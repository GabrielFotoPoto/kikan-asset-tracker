/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 * Licence GPLv3 (voir LICENSE).
 */

// Lot P5-9 (issue #166, RGAA 11.10 et 8.2, defauts S10 et S12) : le caractere obligatoire d'un champ est visible
// (pas seulement l'attribut natif) et une etiquette ne contient qu'un seul controle. Garde-fous statiques.
import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const RACINE = dirname(fileURLToPath(import.meta.url));
const lit = (relatif) => readFileSync(join(RACINE, relatif), "utf8");

test("styles : un champ required affiche « (obligatoire) » apres son libelle (texte, pas la couleur seule)", () => {
  const css = lit("styles.css");
  const regle = css.match(/\.k-champ:has\(\.k-saisie:required\) > \.k-libelle::after \{([^}]*)\}/);
  assert.ok(regle, "regle ::after sur le libelle des champs required");
  assert.match(regle[1], /content: " \(obligatoire\)"/);
});

test("Champ : le texte du libelle n'est pas modifie (nom accessible et tests inchanges)", () => {
  const source = lit("components/charte/Champ.jsx");
  assert.match(source, /<label className="k-libelle" htmlFor=\{id\}>\{libelle\}<\/label>/);
});

test("ThemeSupport : une etiquette ne contient pas deux controles (S12)", () => {
  const source = lit("pages/parametres/ThemeSupport.jsx");
  const rappel = source.match(/function Rappel[\s\S]*?\r?\n}\r?\n/);
  assert.ok(rappel, "composant Rappel trouve");
  const etiquettes = [...rappel[0].matchAll(/<label[^>]*>(.*?)<\/label>/g)].map((m) => m[1]);
  assert.deepEqual(etiquettes, ["{avant}", "{apres}"], "les etiquettes ne portent que du texte, jamais le champ numerique");
  assert.doesNotMatch(rappel[0], /aria-labelledby/, "le nom de la case vient d'un vrai <label htmlFor>");
  assert.match(rappel[0], /<label htmlFor=\{id\}>\{avant\}<\/label>/, "cliquer sur le texte coche la case (label htmlFor)");
  assert.match(rappel[0], /<input type="checkbox" id=\{id\}/, "la case porte l'id cible par les etiquettes");
  assert.match(rappel[0], /\{champ\}/, "le champ numerique est hors des etiquettes");
  assert.doesNotMatch(source, /<\/Rappel>/, "tout Rappel passe par avant/champ/apres (pas de contenu enfant, qui ne serait pas affiche)");
});
