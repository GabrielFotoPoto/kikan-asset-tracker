/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google).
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

// Tests unitaires de la densite des listes : node --test frontend/src/densite.test.js (sans DOM).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  CHOIX_DENSITE,
  CLE_DENSITE,
  DENSITE_COMPACT,
  DENSITE_CONFORTABLE,
  DENSITE_DEFAUT,
  HAUTEURS_LIGNE_PX,
  appliquerAttributDensite,
  enregistrerDensite,
  estDensiteValide,
  lireDensite,
  surChangementDensite,
} from "./densite.js";

function creerStockage(initial = {}) {
  const donnees = new Map(Object.entries(initial));
  return {
    getItem: (cle) => (donnees.has(cle) ? donnees.get(cle) : null),
    setItem: (cle, val) => { donnees.set(cle, String(val)); },
    removeItem: (cle) => { donnees.delete(cle); },
  };
}

function creerRacine() {
  const attrs = new Map();
  return {
    setAttribute: (nom, val) => { attrs.set(nom, String(val)); },
    removeAttribute: (nom) => { attrs.delete(nom); },
    getAttribute: (nom) => (attrs.has(nom) ? attrs.get(nom) : null),
  };
}

test("valeur par defaut : Confortable (60 px) quand localStorage est vide ou indisponible", () => {
  assert.equal(CLE_DENSITE, "kikan_densite");
  assert.equal(DENSITE_DEFAUT, "confortable");
  assert.equal(HAUTEURS_LIGNE_PX[DENSITE_CONFORTABLE], 60);
  assert.equal(HAUTEURS_LIGNE_PX[DENSITE_COMPACT], 40);
  assert.deepEqual(CHOIX_DENSITE, [["confortable", "Confortable"], ["compact", "Compact"]]);

  const vide = creerStockage();
  assert.equal(lireDensite(vide), "confortable");
  assert.equal(lireDensite(undefined), "confortable");
  assert.equal(lireDensite(null), "confortable");

  const bloque = {
    getItem: () => { throw new Error("SecurityError"); },
    setItem: () => { throw new Error("SecurityError"); },
  };
  assert.equal(lireDensite(bloque), "confortable");
});

test("persistance : enregistrer Compact puis Confortable met a jour localStorage et data-densite", () => {
  const stockage = creerStockage();
  const racine = creerRacine();

  assert.equal(enregistrerDensite("compact", stockage, racine), "compact");
  assert.equal(stockage.getItem(CLE_DENSITE), "compact");
  assert.equal(lireDensite(stockage), "compact");
  assert.equal(racine.getAttribute("data-densite"), "compact");

  assert.equal(enregistrerDensite("confortable", stockage, racine), "confortable");
  assert.equal(stockage.getItem(CLE_DENSITE), "confortable");
  assert.equal(lireDensite(stockage), "confortable");
  assert.equal(racine.getAttribute("data-densite"), null);
});

test("valeur invalide ignoree : a la lecture comme a l'ecriture", () => {
  for (const invalide of ["", "dense", "40", "60", "COMPACT", "{}", null, undefined, 40]) {
    assert.equal(estDensiteValide(invalide), false);
  }
  assert.equal(estDensiteValide("confortable"), true);
  assert.equal(estDensiteValide("compact"), true);

  for (const corrompue of ["", "autre", "40px", "COMPACT", '{"densite":"compact"}']) {
    const stockage = creerStockage({ [CLE_DENSITE]: corrompue });
    assert.equal(lireDensite(stockage), "confortable");
  }

  // Une ecriture invalide ne remplace pas un choix valide deja enregistre et n'emet pas d'evenement.
  const stockage = creerStockage({ [CLE_DENSITE]: "compact" });
  const racine = creerRacine();
  appliquerAttributDensite("compact", racine);
  const notifications = [];
  const desabonner = surChangementDensite((v) => notifications.push(v));
  try {
    assert.equal(enregistrerDensite("invalide", stockage, racine), "compact");
    assert.equal(enregistrerDensite(null, stockage, racine), "compact");
    assert.equal(enregistrerDensite(40, stockage, racine), "compact");
    assert.equal(stockage.getItem(CLE_DENSITE), "compact");
    assert.equal(racine.getAttribute("data-densite"), "compact");
    assert.deepEqual(notifications, []);
  } finally {
    desabonner();
  }
});

test("synchronisation : surChangementDensite notifie les abonnes meme en navigation privee", () => {
  const bloque = {
    getItem: () => { throw new Error("SecurityError"); },
    setItem: () => { throw new Error("SecurityError"); },
  };
  const racine = creerRacine();
  const recus = [];
  const desabonner = surChangementDensite((v) => recus.push(v));
  try {
    assert.equal(enregistrerDensite("compact", bloque, racine), "compact");
    assert.equal(racine.getAttribute("data-densite"), "compact");
    assert.deepEqual(recus, ["compact"]);
  } finally {
    desabonner();
  }
  enregistrerDensite("confortable", bloque, racine);
  assert.deepEqual(recus, ["compact"]);
});
