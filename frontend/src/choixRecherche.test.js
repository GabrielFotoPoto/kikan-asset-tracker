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
import { test } from "node:test";
import { choixCorrespond, corpsRechercheChoix, creerSequenceur, etatSaisieChoix, libelleSalarieChoix, recherchePossible } from "./choixRecherche.js";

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
