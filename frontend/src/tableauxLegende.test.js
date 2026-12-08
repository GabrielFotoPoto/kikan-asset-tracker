/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 * Licence GPLv3 (voir LICENSE).
 */

// Lot P5-13 (issue #166, RGAA 5.4, defaut S20) : tout tableau de donnees a un nom. Le composant Tableau emet toujours une
// <caption> (masquee ou non) ; chaque <table> ecrite a la main doit commencer par sa propre <caption>.
import assert from "node:assert/strict";
import test from "node:test";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const RACINE = dirname(fileURLToPath(import.meta.url));

function fichiersJsx(dossier) {
  return readdirSync(dossier, { withFileTypes: true }).flatMap((e) => {
    const chemin = join(dossier, e.name);
    if (e.isDirectory()) return fichiersJsx(chemin);
    return e.name.endsWith(".jsx") ? [chemin] : [];
  });
}

export function tablesSansCaption(source) {
  const fautives = [];
  for (const m of source.matchAll(/<table\b[^>]*>\s*(<caption\b)?/g)) {
    const debutLigne = source.lastIndexOf("\n", m.index) + 1;
    if (/^\s*(\/\/|\*|\/\*)/.test(source.slice(debutLigne, m.index))) continue;  // commentaire
    if (!m[1]) fautives.push(`ligne ${source.slice(0, m.index).split("\n").length}`);
  }
  return fautives;
}

test("tablesSansCaption : detecte une table sans caption et accepte une table legendee", () => {
  assert.equal(tablesSansCaption("<table><thead></thead></table>").length, 1);
  assert.equal(tablesSansCaption('<table className="x">\n  <caption className="visually-hidden">Titre</caption>').length, 0);
});

test("toute <table> ecrite a la main commence par une <caption>", () => {
  const fautifs = [];
  for (const chemin of fichiersJsx(RACINE)) {
    for (const l of tablesSansCaption(readFileSync(chemin, "utf8"))) fautifs.push(`${relative(RACINE, chemin)} ${l}`);
  }
  assert.deepEqual(fautifs, []);
});
