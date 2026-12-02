/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  compter,
  formaterDate,
  formaterDateHeure,
  libelleCanalTicket,
  libelleCriticiteTicket,
  libelleSecuriteTicket,
  libelleStatutSalarie,
  libelleStatutTicket,
  pluriel,
} from "./format.js";

function listerJsxJs(dir) {
  const res = [];
  for (const nom of readdirSync(dir)) {
    const p = join(dir, nom);
    if (statSync(p).isDirectory()) res.push(...listerJsxJs(p));
    else if (/\.(js|jsx)$/.test(nom)) res.push(p);
  }
  return res;
}

describe("format", () => {
  it("formaterDate : convertit AAAA-MM-JJ en JJ/MM/AAAA", () => {
    assert.equal(formaterDate("2026-11-25"), "25/11/2026");
    assert.equal(formaterDate(""), "-");
    assert.equal(formaterDate(null), "-");
  });

  it("formaterDateHeure : accepte ISO avec T, avec espace, avec fuseau ou vide", () => {
    assert.equal(formaterDateHeure(""), "-");
    assert.equal(formaterDateHeure(null), "-");
    assert.match(formaterDateHeure("2026-11-25T17:01:10.244506"), /^\d{2}\/\d{2}\/2026 \d{2}:\d{2}$/);
    assert.match(formaterDateHeure("2026-11-25 17:01:00.149468"), /^\d{2}\/\d{2}\/2026 \d{2}:\d{2}$/);
    assert.match(formaterDateHeure("2026-11-25T17:01:10Z"), /^\d{2}\/\d{2}\/2026 \d{2}:\d{2}$/);
    assert.equal(formaterDateHeure("2026-11-25"), "25/11/2026");
    assert.equal(formaterDateHeure("texte-invalide"), "texte-invalide");
  });

  it("libelles de statuts, criticite, securite et canal", () => {
    assert.equal(libelleStatutTicket("nouveau"), "Nouveau");
    assert.equal(libelleStatutTicket("en_cours"), "En cours");
    assert.equal(libelleStatutTicket("en_attente"), "En attente");
    assert.equal(libelleStatutTicket("resolu"), "Résolu");
    assert.equal(libelleStatutTicket("ferme"), "Fermé");
    assert.equal(libelleStatutTicket("annule"), "Annulé");
    assert.equal(libelleStatutTicket("inconnu"), "inconnu");
    assert.equal(libelleStatutTicket(null), "-");

    assert.equal(libelleCriticiteTicket("critique"), "Critique");
    assert.equal(libelleSecuriteTicket("sans_suite"), "Sans suite");
    assert.equal(libelleCanalTicket("it"), "IT");
    assert.equal(libelleCanalTicket("email"), "E-mail");

    assert.equal(libelleStatutSalarie("en_depart"), "En départ");
    assert.equal(libelleStatutSalarie("sorti"), "Sorti");
    assert.equal(libelleStatutSalarie("actif"), "Actif");
    assert.equal(libelleStatutSalarie("prevu"), "Prévu");
  });

  it("pluriel et compter : accord francais (0 et 1 au singulier, >= 2 au pluriel)", () => {
    assert.equal(pluriel(0, "salarié"), "salarié");
    assert.equal(pluriel(1, "salarié"), "salarié");
    assert.equal(pluriel(2, "salarié"), "salariés");
    assert.equal(pluriel(-1, "jour"), "jour");
    assert.equal(pluriel(-2, "jour"), "jours");
    assert.equal(pluriel(null, "semaine"), "semaine");
    assert.equal(pluriel(2, "cheval", "chevaux"), "chevaux");

    assert.equal(compter(0, "résultat"), "0 résultat");
    assert.equal(compter(1, "résultat"), "1 résultat");
    assert.equal(compter(77, "résultat"), "77 résultats");
    assert.equal(compter(1, "cheval", "chevaux"), "1 cheval");
    assert.equal(compter(3, "cheval", "chevaux"), "3 chevaux");
  });

  it("aucun (s) residuel dans les ecrans et helpers frontend/src", () => {
    const srcDir = dirname(fileURLToPath(import.meta.url));
    const fautifs = [];
    for (const fichier of listerJsxJs(srcDir)) {
      if (fichier.endsWith(".test.js") || fichier.endsWith(".test.jsx")) continue;
      const contenu = readFileSync(fichier, "utf8").replace(/\b(?:exec|test|ouverte|basculer|[a-z]+[A-Z][A-Za-z]*)\(s\)/g, "");
      if (/[A-Za-zÀ-ÿ]{2,}\(s\)/.test(contenu)) fautifs.push(fichier);
    }
    assert.deepEqual(fautifs, []);
  });
});
