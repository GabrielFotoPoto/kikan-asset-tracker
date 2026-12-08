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
  assert.doesNotMatch(rappel[0], /<label/, "le Rappel n'enveloppe plus la case et le champ numerique dans un <label>");
  assert.match(rappel[0], /aria-labelledby/, "la case est nommee par le texte de la phrase");
});
