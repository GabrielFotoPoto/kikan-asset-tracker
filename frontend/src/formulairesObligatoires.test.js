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

test("Champ : un champ required affiche une mention visible « obligatoire » reliee au libelle", () => {
  const source = lit("components/charte/Champ.jsx");
  assert.match(source, /className="k-obligatoire"/, "la mention visible porte la classe k-obligatoire");
  assert.match(source, /obligatoire/, "le mot « obligatoire » est affiche");
  assert.match(source, /saisie\.required/, "la mention depend de la prop required");
});

test("Champ : la mention est dans le libelle, en texte (pas la couleur seule), masquee a l'annonce (required natif)", () => {
  const source = lit("components/charte/Champ.jsx");
  const libelle = source.match(/<label[^>]*>[\s\S]*?<\/label>/);
  assert.ok(libelle, "un <label> existe");
  assert.match(libelle[0], /k-obligatoire/, "la mention est a l'interieur du <label>");
  assert.match(libelle[0], /k-obligatoire" aria-hidden="true"/, "pas de double annonce : required natif + nom accessible inchange");
});

test("styles : .k-obligatoire est defini", () => {
  assert.match(lit("styles.css"), /\.k-obligatoire\s*\{/);
});

test("ThemeSupport : une etiquette ne contient pas deux controles (S12)", () => {
  const source = lit("pages/parametres/ThemeSupport.jsx");
  const rappel = source.match(/function Rappel[\s\S]*?\r?\n}\r?\n/);
  assert.ok(rappel, "composant Rappel trouve");
  assert.doesNotMatch(rappel[0], /<label/, "le Rappel n'enveloppe plus la case et le champ numerique dans un <label>");
  assert.match(rappel[0], /aria-labelledby/, "la case est nommee par le texte de la phrase");
});
