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

// Recherche pour choisir (formulaire de ticket) : node --test frontend/src/choixRecherche.test.js (aucune dependance).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { afterEach, test } from "node:test";
import { api, lireRetryAfter, messagePlafondRecherche } from "./api.js";
import { choixCorrespond, corpsRechercheChoix, creerSequenceur, etatSaisieChoix, libelleSalarieChoix, recherchePossible } from "./choixRecherche.js";
import { LANGUE_DEFAUT, definirLangue } from "./i18n.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

test("la recherche ne part qu'a partir de 2 caracteres utiles, espaces et accents ignores", () => {
  assert.equal(recherchePossible(""), false);
  assert.equal(recherchePossible("m"), false);
  assert.equal(recherchePossible("  m "), false);
  assert.equal(recherchePossible("ma"), true);
  assert.equal(recherchePossible("é"), false);
  assert.equal(recherchePossible(null), false);
});

test("corps de recherche : terme dans le corps, un seul groupe, 10 suggestions au plus", () => {
  assert.deepEqual(corpsRechercheChoix("utilisateurs", " mar "), { q: "mar", groupes: ["utilisateurs"], limit: 10 });
  assert.deepEqual(corpsRechercheChoix("materiel", "dell").groupes, ["materiel"]);
});

test("libelle d'un salarie : Prenom Nom (matricule), sans parenthese vide", () => {
  assert.equal(libelleSalarieChoix({ prenom: "Alex", nom: "Fictif", matricule: "DEMO-001" }), "Alex Fictif (DEMO-001)");
  assert.equal(libelleSalarieChoix({ prenom: null, nom: "Fictif", matricule: null }), "Fictif");
});

test("un choix n'est valable que tant que le texte n'a pas ete modifie", () => {
  const choix = { id: 3, libelle: "Alex Fictif (DEMO-001)" };
  assert.equal(choixCorrespond("Alex Fictif (DEMO-001)", choix), true);
  assert.equal(choixCorrespond("Alex Fictif (DEMO-00", choix), false);
  assert.equal(choixCorrespond("Alex Fictif (DEMO-001)", null), false);
});

test("etat sous le champ : 2 caracteres minimum, recherche indisponible, aucun resultat", () => {
  assert.equal(etatSaisieChoix({ texte: "", charge: false, erreur: false, nb: 0 }), "");
  assert.equal(etatSaisieChoix({ texte: "m", charge: false, erreur: false, nb: 0 }), "court");
  assert.equal(etatSaisieChoix({ texte: "mar", charge: true, erreur: true, nb: 0 }), "indisponible");
  assert.equal(etatSaisieChoix({ texte: "mar", charge: true, erreur: false, nb: 0 }), "aucun");
  assert.equal(etatSaisieChoix({ texte: "mar", charge: true, erreur: false, nb: 2 }), "");
  assert.equal(etatSaisieChoix({ texte: "mar", charge: false, erreur: false, nb: 0 }), "");
});

test("le formulaire de ticket ne charge plus les listes completes /users et /assets", () => {
  const source = readFileSync(new URL("./pages/Tickets.jsx", import.meta.url), "utf8");
  assert.doesNotMatch(source, /api\.get\(["`]\/users/);
  assert.doesNotMatch(source, /api\.get\(["`]\/assets\?/);
  assert.match(source, /api\.post\(["`]\/palette["`]/);
});

test("en mode choix, une frappe vide les suggestions precedentes avant la nouvelle recherche", () => {
  const source = readFileSync(new URL("./components/Autocomplete.jsx", import.meta.url), "utf8");
  assert.match(source, /onChange=\{\(e\) => \{[^}]*if \(choix\) \{ setList\(\[\]\); setLoaded\(false\); \}/);
});

test("une reponse arrivee apres une nouvelle frappe est ignoree, meme avant le depart de la requete suivante", () => {
  const seq = creerSequenceur();
  const premiere = seq.demarrer();
  assert.equal(seq.courante(premiere), true);
  seq.invalider();  // frappe : la reponse de la requete en vol ne doit plus etre affichee
  assert.equal(seq.courante(premiere), false);
  const seconde = seq.demarrer();
  assert.equal(seq.courante(premiere), false);
  assert.equal(seq.courante(seconde), true);
});

test("l'autocompletion invalide la reponse precedente des la frappe, pas au depart du delai", () => {
  const source = readFileSync(new URL("./components/Autocomplete.jsx", import.meta.url), "utf8");
  assert.match(source, /const search = \(q, delay = 150\) => \{\s*clearTimeout\(timer\.current\);\s*sequence\.invalider\(\);/);
});

test("etat sous le champ : plafond 429 distinct de indisponible", () => {
  assert.equal(etatSaisieChoix({ texte: "mar", charge: true, erreur: true, plafond: true, nb: 0 }), "plafond");
  assert.equal(etatSaisieChoix({ texte: "mar", charge: true, erreur: true, plafond: false, nb: 0 }), "indisponible");
  assert.equal(etatSaisieChoix({ texte: "m", charge: true, erreur: true, plafond: true, nb: 0 }), "court");
  assert.equal(etatSaisieChoix({ texte: "mar", charge: false, erreur: true, plafond: true, nb: 0 }), "");
});

test("lireRetryAfter extrait un entier strictement positif en secondes, sinon null", () => {
  assert.equal(lireRetryAfter("42"), 42);
  assert.equal(lireRetryAfter(" 7 "), 7);
  assert.equal(lireRetryAfter(15), 15);
  assert.equal(lireRetryAfter(null), null);
  assert.equal(lireRetryAfter(""), null);
  assert.equal(lireRetryAfter("0"), null);
  assert.equal(lireRetryAfter("-5"), null);
  assert.equal(lireRetryAfter("1.5"), null);
  assert.equal(lireRetryAfter("Wed, 21 Oct 2026 07:28:00 GMT"), null);
});

test("messagePlafondRecherche affiche N s avec Retry-After et un repli sans en-tete, en FR et EN", () => {
  assert.equal(messagePlafondRecherche(30), "Trop de recherches, réessayez dans 30 s");
  assert.equal(messagePlafondRecherche(null), "Trop de recherches, réessayez dans un instant");
  assert.equal(messagePlafondRecherche(0), "Trop de recherches, réessayez dans un instant");

  definirLangue("en");
  assert.equal(messagePlafondRecherche(30), "Too many searches, try again in 30 s");
  assert.equal(messagePlafondRecherche(null), "Too many searches, try again in a moment");
});

test("api.post propage status 429 et retryAfter depuis l'en-tete Retry-After (ou undefined sans en-tete)", async () => {
  const fetchOrig = globalThis.fetch;
  try {
    globalThis.fetch = async () => new Response(JSON.stringify({ detail: "Trop de recherches" }), {
      status: 429,
      headers: { "Content-Type": "application/json", "Retry-After": "25" },
    });
    await assert.rejects(
      () => api.post("/palette", { q: "demo" }),
      (err) => err.status === 429 && err.retryAfter === 25,
    );

    globalThis.fetch = async () => new Response(JSON.stringify({ detail: "Trop de recherches" }), {
      status: 429,
      headers: { "Content-Type": "application/json" },
    });
    await assert.rejects(
      () => api.post("/palette", { q: "demo" }),
      (err) => err.status === 429 && err.retryAfter === undefined,
    );
  } finally {
    globalThis.fetch = fetchOrig;
  }
});

test("Palette et Autocomplete distinguent le statut 429 sans dependre d'un code d'erreur", () => {
  const pal = readFileSync(new URL("./components/Palette.jsx", import.meta.url), "utf8");
  const ac = readFileSync(new URL("./components/Autocomplete.jsx", import.meta.url), "utf8");
  assert.match(pal, /status === 429/);
  assert.match(pal, /messagePlafondRecherche/);
  assert.match(ac, /status === 429/);
  assert.match(ac, /messagePlafondRecherche/);
});
