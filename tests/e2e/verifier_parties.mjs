// Kikan - suivi des actifs et remise de materiel signee
// Copyright (C) 2026 Gabriel Chollet
// Developpe avec l'assistance d'une IA (Claude, Anthropic).
// This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License
// as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version.
// Licence GPLv3 (voir LICENSE).

// Audit d'accessibilite en deux parties : les tests reellement listes par Playwright (aucun navigateur ni pile requis) pour
// les parties 1 et 2 reunies sont ceux d'un passage complet, chacun une fois et une seule, et chaque ecran est audite dans les
// deux themes. A lancer depuis tests/e2e apres "npm ci".
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { dirname } from "node:path";
import { fileURLToPath } from "node:url";

const ici = dirname(fileURLToPath(import.meta.url));

function lister(partie) {
  const sortie = execFileSync(process.execPath, ["node_modules/@playwright/test/cli.js", "test", "--list",
    "--project=accessibilite", "--reporter=json"],
  { cwd: ici, env: { ...process.env, KIKAN_A11Y_PARTIE: partie }, encoding: "utf-8", maxBuffer: 64 * 1024 * 1024 });
  const titres = [];
  const parcourir = (suite) => {
    for (const s of suite.specs || []) {
      if (s.tests.some((t) => t.projectName === "accessibilite")) titres.push(`${s.file} > ${s.title}`);
    }
    (suite.suites || []).forEach(parcourir);
  };
  JSON.parse(sortie).suites.forEach(parcourir);
  return titres.sort();
}

const complet = lister("");
const parties = [lister("1"), lister("2")];
const audits = complet.filter((t) => /axe\.a11y\.js > .* \((clair|sombre)\)$/.test(t));
const ecrans = new Set(audits.map((t) => t.replace(/ \((clair|sombre)\)$/, "")));

assert.ok(ecrans.size > 100, `catalogue trop court : ${ecrans.size} ecrans`);
assert.equal(audits.length, ecrans.size * 2, "chaque ecran doit etre audite en clair et en sombre");
assert.equal(new Set(complet).size, complet.length, "test liste deux fois dans un passage complet");
assert.deepEqual([...parties[0], ...parties[1]].sort(), complet, "les deux parties doivent couvrir chaque test une fois et une seule");
assert.ok(Math.abs(parties[0].length - parties[1].length) <= complet.length / 20,
  `parties desequilibrees : ${parties[0].length} / ${parties[1].length}`);
for (const invalide of ["0", "3", "x"]) {
  assert.throws(() => lister(invalide), `KIKAN_A11Y_PARTIE=${invalide} doit etre refusee`);
}
console.log(`PASS parties d'accessibilite : ${ecrans.size} ecrans x 2 themes, ${parties[0].length} + ${parties[1].length} = ${complet.length} tests`);
