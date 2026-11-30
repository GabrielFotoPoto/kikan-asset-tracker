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

import test from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { colonnesPourRole, voitServiceEtDates } from "./lectureMinimisee.js";

test("service et dates : réservés aux rôles rh et informatique (refus par défaut)", () => {
  assert.equal(voitServiceEtDates("rh"), true);
  assert.equal(voitServiceEtDates("informatique"), true);
  for (const role of ["lecture", "demandeur", "", undefined, null, "RH"]) assert.equal(voitServiceEtDates(role), false, String(role));
});

test("colonnes : retirées pour la lecture (pas de colonne de tirets), inchangées pour rh et informatique", () => {
  const colonnes = [{ cle: "salarie" }, { cle: "date_arrivee" }, { cle: "materiel" }];
  assert.deepEqual(colonnesPourRole(colonnes, "lecture", ["date_arrivee"]).map((c) => c.cle), ["salarie", "materiel"]);
  assert.deepEqual(colonnesPourRole(colonnes, undefined, ["date_arrivee"]).map((c) => c.cle), ["salarie", "materiel"]);
  assert.equal(colonnesPourRole(colonnes, "rh", ["date_arrivee"]), colonnes);
  assert.equal(colonnesPourRole(colonnes, "informatique", ["date_arrivee"]), colonnes);
});

// Les ecrans decident avec ce predicat (meme regle que le serveur), pas avec un test de role recopie.
const ici = dirname(fileURLToPath(import.meta.url));
for (const [fichier, motif] of [
  ["pages/Besoins.jsx", /colonnesPourRole\(/],
  ["pages/Reports.jsx", /colonnesPourRole\(COLONNES, user\.role, \["service"\]\)/],
  ["pages/Users.jsx", /voitServiceEtDates\(user\.role\)/],
  ["pages/Dashboard.jsx", /voitServiceEtDates\(user\.role\)/],
  ["pages/Departures.jsx", /voitServiceEtDates\(user\.role\)/],
]) {
  test(`${fichier} : colonnes soumises à la règle du rôle lecture`, () => {
    assert.ok(motif.test(readFileSync(join(ici, fichier), "utf-8")));
  });
}

// Une seule definition du predicat : une copie pourrait diverger de la regle du serveur sans qu'aucun test ne le voie.
const sources = (dossier) => readdirSync(join(ici, dossier), { withFileTypes: true }).flatMap((f) => {
  const chemin = dossier ? `${dossier}/${f.name}` : f.name;
  if (f.isDirectory()) return sources(chemin);
  return /\.jsx?$/.test(f.name) && !/\.test\.js$/.test(f.name) ? [chemin] : [];
});

test("voitServiceEtDates : définie dans lectureMinimisee.js seulement, importée de là partout", () => {
  const definitions = [];
  const importsAilleurs = [];
  for (const fichier of sources("")) {
    const source = readFileSync(join(ici, fichier), "utf-8");
    if (/(const|function)\s+voitServiceEtDates\b/.test(source)) definitions.push(fichier);
    for (const [, noms, module] of source.matchAll(/import\s*\{([^}]*)\}\s*from\s*"([^"]+)"/g)) {
      if (/\bvoitServiceEtDates\b/.test(noms) && !module.endsWith("/lectureMinimisee.js")) importsAilleurs.push(fichier);
    }
  }
  assert.deepEqual(definitions, ["lectureMinimisee.js"]);
  assert.deepEqual(importsAilleurs, []);
});

test("Rapports : la colonne Service n'est rendue que pour les rôles détaillés", () => {
  const source = readFileSync(join(ici, "pages/Reports.jsx"), "utf-8");
  // Charte (lot 5) : une seule definition de colonne Service, retiree par colonnesPourRole pour le role lecture.
  assert.equal(source.match(/cle: "service"/g)?.length, 1);
  assert.ok(/colonnesPourRole\(COLONNES, user\.role, \["service"\]\)/.test(source));
  const colonnes = [{ cle: "entite" }, { cle: "service" }, { cle: "salarie" }];
  assert.deepEqual(colonnesPourRole(colonnes, "lecture", ["service"]).map((c) => c.cle), ["entite", "salarie"]);
  assert.deepEqual(colonnesPourRole(colonnes, "rh", ["service"]).map((c) => c.cle), ["entite", "service", "salarie"]);
});
