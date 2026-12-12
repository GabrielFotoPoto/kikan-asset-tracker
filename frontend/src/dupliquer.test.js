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
import { adresseNouveaux, ajusterLignes, corpsDuplication, idsNouveaux, ligneSuivante, nombreExemplaires, refusParLigne } from "./dupliquer.js";
import { definirLangue, t, tn } from "./i18n.js";

test("le nombre d'exemplaires est ramene entre 1 et 50, null tant que la saisie n'est pas un entier", () => {
  assert.equal(nombreExemplaires("4"), 4);
  assert.equal(nombreExemplaires("0"), 1);
  assert.equal(nombreExemplaires("-3"), 1);
  assert.equal(nombreExemplaires("51"), 50);
  assert.equal(nombreExemplaires("999"), 50);
  assert.equal(nombreExemplaires(""), null);
  assert.equal(nombreExemplaires("abc"), null);
});

test("les lignes s'adaptent au nombre : saisies gardees, lignes vides ajoutees, dernieres retirees", () => {
  const trois = ajusterLignes([{ numero_serie: "DEMO-SN-2", identifiant_interne: "" }], 3);
  assert.equal(trois.length, 3);
  assert.equal(trois[0].numero_serie, "DEMO-SN-2");
  assert.deepEqual(trois[2], { numero_serie: "", identifiant_interne: "" });
  assert.notEqual(trois[1], trois[2], "chaque ligne vide est un objet distinct");
  assert.deepEqual(ajusterLignes(trois, 1), [trois[0]]);
});

test("le corps envoie des valeurs rognees, vide = null, et copie les notes seulement si la case est cochee", () => {
  const lignes = [{ numero_serie: "  DEMO-SN-2 ", identifiant_interne: "" }, { numero_serie: "", identifiant_interne: "DEMO-PC-3" }];
  assert.deepEqual(corpsDuplication(lignes, false), {
    exemplaires: [{ numero_serie: "DEMO-SN-2", identifiant_interne: null }, { numero_serie: null, identifiant_interne: "DEMO-PC-3" }],
    copier_notes: false,
  });
  assert.equal(corpsDuplication(lignes, true).copier_notes, true);
});

test("douchette : Entree passe a la ligne suivante, sur la derniere elle ne cree rien", () => {
  assert.equal(ligneSuivante(0, 3), 1);
  assert.equal(ligneSuivante(1, 3), 2);
  assert.equal(ligneSuivante(2, 3), null);
  assert.equal(ligneSuivante(0, 1), null);
});

test("refus du serveur : une erreur par ligne et par champ", () => {
  const ex = new Error(JSON.stringify({
    detail: "2 lignes à corriger : rien n'est créé tant que toutes les lignes ne sont pas valides.",
    lignes: [
      { ligne: 3, champ: "numero_serie", erreur: "Déjà utilisé par DEMO-PC-001." },
      { ligne: 4, champ: "numero_serie", erreur: "Saisissez un n° de série ou un id interne." },
      { ligne: 4, champ: "identifiant_interne", erreur: "Déjà saisi à la ligne 2." },
      { ligne: "x", champ: "numero_serie", erreur: "ignoree" },
    ],
  }));
  const refus = refusParLigne(ex);
  assert.deepEqual(Object.keys(refus.parLigne), ["3", "4"]);
  assert.equal(refus.parLigne[3].numero_serie, "Déjà utilisé par DEMO-PC-001.");
  assert.equal(refus.parLigne[4].identifiant_interne, "Déjà saisi à la ligne 2.");
});

test("toute autre erreur n'est pas un refus par ligne", () => {
  assert.equal(refusParLigne(new Error(JSON.stringify({ detail: "Actif introuvable" }))), null);
  assert.equal(refusParLigne(new Error("pas du json")), null);
  assert.equal(refusParLigne(new Error(JSON.stringify({ detail: [{ loc: ["body"], msg: "x" }] }))), null);
});

test("les identifiants des nouveaux materiels vont et viennent par l'adresse, valeurs douteuses ignorees", () => {
  assert.equal(adresseNouveaux([12, 13, 14]), "12,13,14");
  assert.deepEqual(idsNouveaux("12,13,14"), [12, 13, 14]);
  assert.deepEqual(idsNouveaux("12,abc,-4,1.5,,0"), [12]);
  assert.deepEqual(idsNouveaux(null), []);
});

test("libelles de la feuille : francais et anglais, pluriels", () => {
  assert.equal(tn("materiel.dupliquer.succes", 4), "4 matériels créés.");
  assert.equal(tn("materiel.dupliquer.creer", 1), "Créer le matériel");
  assert.equal(t("materiel.dupliquer.titre", { id: "DEMO-PC-001" }), "Dupliquer DEMO-PC-001");
  definirLangue("en");
  try {
    assert.equal(tn("materiel.dupliquer.succes", 4), "4 items created.");
    assert.equal(tn("materiel.dupliquer.succes", 1), "1 item created.");
    assert.equal(t("materiel.dupliquer.titre", { id: "DEMO-PC-001" }), "Duplicate DEMO-PC-001");
  } finally { definirLangue("fr"); }
});
