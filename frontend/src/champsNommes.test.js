/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 * Licence GPLv3 (voir LICENSE).
 */

// Garde-fou statique : chaque champ de saisie (input, select, textarea) des ecrans a un nom accessible. L'audit axe-core
// ne voit que les tableaux remplis au moment du passage ; ce test lit le code, lignes de tableaux vides comprises (#268).
// Nom accepte : aria-label ou aria-labelledby, champ englobe dans un <label>, ou id litteral relie a un htmlFor du fichier.
import { test } from "node:test";
import assert from "node:assert/strict";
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

// Balise ouvrante complete : s'arrete au premier > hors des accolades JSX.
function baliseDepuis(source, debut) {
  let profondeur = 0;
  for (let i = debut; i < source.length; i++) {
    const c = source[i];
    if (c === "{") profondeur++;
    else if (c === "}") profondeur--;
    else if (c === ">" && profondeur === 0) return source.slice(debut, i + 1);
  }
  return source.slice(debut);
}

function dansUnLabel(source, position) {
  const avant = source.slice(0, position);
  return avant.lastIndexOf("<label") > avant.lastIndexOf("</label>");
}

function idRelie(source, balise) {
  const id = balise.match(/\bid="([^"]+)"/);
  if (!id) return /\bid=\{/.test(balise);  // id calcule : relie par un htmlFor calcule, a verifier par l'audit
  return source.includes(`htmlFor="${id[1]}"`);
}

export function champsSansNom(source) {
  const fautifs = [];
  for (const m of source.matchAll(/<(input|select|textarea)\b/g)) {
    const balise = baliseDepuis(source, m.index);
    if (/type="(hidden|submit)"/.test(balise)) continue;
    if (/aria-label(ledby)?=/.test(balise) || dansUnLabel(source, m.index) || idRelie(source, balise)) continue;
    fautifs.push(`ligne ${source.slice(0, m.index).split("\n").length} : ${balise.slice(0, 100)}`);
  }
  return fautifs;
}

test("le detecteur repere un champ de tableau sans nom et accepte les champs nommes", () => {
  assert.equal(champsSansNom(`<td><input type="checkbox" checked={x} onChange={() => f()} /></td>`).length, 1);
  assert.equal(champsSansNom(`<select value={v}><option /></select>`).length, 1);
  assert.equal(champsSansNom(`<input id="a" />`).length, 1);  // id sans label relie
  assert.deepEqual(champsSansNom(`<input aria-label={\`Gammes pour \${c.nom}\`} value={v} />`), []);
  assert.deepEqual(champsSansNom(`<label>Nom<input value={v} /></label>`), []);
  assert.deepEqual(champsSansNom(`<label htmlFor="a">Nom</label><input id="a" />`), []);
  assert.deepEqual(champsSansNom(`<input type="hidden" value="1" />`), []);
});

test("tous les champs des ecrans ont un nom accessible", () => {
  const fautifs = fichiersJsx(RACINE).flatMap((f) =>
    champsSansNom(readFileSync(f, "utf-8").replace(/\r\n/g, "\n")).map((x) => `${relative(RACINE, f)} ${x}`));
  assert.deepEqual(fautifs, []);
});
