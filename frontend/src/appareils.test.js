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

import { test } from "node:test";
import assert from "node:assert/strict";
import { jourParis, lignesColees, materielsFiltres, nomAppareil, nombreCorriges } from "./appareils.js";

const materiel = (identifiant_interne, numero_serie = null) => ({ identifiant_interne, numero_serie });
const APPAREILS = [
  { id: 1, asset_id: 11, libelle: null, etat: "a_faire", materiel: materiel("DEMO-PC-01", "ZZSN001") },
  { id: 2, asset_id: 12, libelle: null, etat: "corrige", materiel: materiel("DEMO-PC-02") },
  { id: 3, asset_id: null, libelle: "ZZ Serveur", etat: "a_faire", materiel: null },
];

test("identifiants colles : casse, separateurs, serie, ligne libre et inconnus", () => {
  const { ids, inconnus } = lignesColees(APPAREILS, "demo-pc-01\nzzsn001; zz serveur, ZZ-INCONNU\n\n");
  assert.deepEqual([...ids], [1, 3]);
  assert.deepEqual(inconnus, ["ZZ-INCONNU"]);
});

test("nombre annonce : seuls les appareils a faire non signales", () => {
  assert.equal(nombreCorriges(APPAREILS, new Set()), 2);
  assert.equal(nombreCorriges(APPAREILS, new Set([1, 2])), 1);
});

test("filtre du parc : aucun critere ne prend rien, les appareils deja suivis sont exclus", () => {
  const parc = [{ id: 11, type: "PC", marque: "ZZ" }, { id: 13, type: "PC", marque: "ZZ" }, { id: 14, type: "Serveur", marque: "ZZ" }];
  assert.deepEqual(materielsFiltres(parc, { type: "", marque: "" }, APPAREILS), []);
  assert.deepEqual(materielsFiltres(parc, { type: "PC", marque: "" }, APPAREILS).map((m) => m.id), [13]);
});

test("nom d'un appareil, materiel supprime compris", () => {
  assert.deepEqual(APPAREILS.map(nomAppareil), ["DEMO-PC-01", "DEMO-PC-02", "ZZ Serveur"]);
  assert.equal(nomAppareil({ libelle: null, materiel: null }), "");
});

test("jour de Paris d'un horodatage du serveur (UTC sans fuseau)", () => {
  assert.equal(jourParis("2026-12-20T10:00:00"), "2026-12-20");
  assert.equal(jourParis("2026-12-20T23:30:00"), "2026-12-21"); // hiver, UTC+1
  assert.equal(jourParis("2026-06-30T22:30:00"), "2026-07-01"); // ete, UTC+2
  assert.equal(jourParis(new Date("2026-12-31T23:00:00Z")), "2027-01-01");
});
