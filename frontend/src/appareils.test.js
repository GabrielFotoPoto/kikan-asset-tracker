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
import {
  actionsRapides, champsAttendus, demandeResultat, laissesDeCote, lignesColees, materielsFiltres,
  nomAppareil, nombreCorriges, resoutLeTicket, resultatsPossibles, retirable,
} from "./appareils.js";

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

test("resultats proposes selon l'etat, la regression et la relance deja faite", () => {
  const echec = { etat: "en_echec", cause: null, relance_le: null };
  assert.deepEqual(resultatsPossibles(echec, "poste_eteint"), ["relance", "corrige", "en_echec", "regression", "exception", "non_concerne"]);
  assert.ok(!resultatsPossibles(echec, "erreur_installation").includes("relance"));
  assert.ok(!resultatsPossibles({ ...echec, relance_le: "2026-12-20" }, "poste_eteint").includes("relance"));
  assert.deepEqual(resultatsPossibles({ etat: "a_la_main", cause: "regression" }, ""), ["corrige", "regression", "exception"]);
  assert.deepEqual(resultatsPossibles({ etat: "a_faire" }, ""), ["corrige", "en_echec", "regression", "exception", "non_concerne"]);
  assert.deepEqual(resultatsPossibles({ etat: "corrige" }, ""), ["en_echec", "regression"]);
  assert.deepEqual(resultatsPossibles({ etat: "exception" }, ""), []);
});

test("champs attendus et demande envoyee : rien d'inutile", () => {
  assert.deepEqual(champsAttendus({ etat: "en_echec" }, "corrige"), { cause: true, action: true, motif: false, revue: false });
  assert.deepEqual(champsAttendus({ etat: "a_faire" }, "exception"), { cause: false, action: false, motif: true, revue: true });
  assert.deepEqual(champsAttendus({ etat: "regression" }, "exception"), { cause: false, action: false, motif: true, revue: true });
  assert.deepEqual(champsAttendus({ etat: "en_echec" }, "relance"), { cause: true, action: false, motif: false, revue: false });
  const saisie = { cause: "autre", action: " ZZ ", motif: "cache", date_revue: "2027-01-01", date_resultat: "2026-12-20" };
  assert.deepEqual(demandeResultat({ etat: "en_echec" }, "corrige", saisie),
    { etat: "corrige", date_resultat: "2026-12-20", cause: "autre", action: " ZZ " });
});

test("annonce : seul le passage a « Non concerné » d'un ticket non resolu le resout", () => {
  const fiche = { applicabilite: "a_analyser" };
  assert.equal(resoutLeTicket(fiche, { applicabilite: "non_concerne" }, "nouveau"), true);
  assert.equal(resoutLeTicket(fiche, { applicabilite: "non_concerne" }, "resolu"), false);
  assert.equal(resoutLeTicket(fiche, { applicabilite: "concerne" }, "en_cours"), false);
  assert.equal(resoutLeTicket({ applicabilite: "non_concerne" }, { applicabilite: "non_concerne" }, "en_cours"), false);
});

test("appareil qui a connu un echec ou une regression : aucun choix que le serveur refuse", () => {
  assert.deepEqual(resultatsPossibles({ etat: "corrige", cause: "regression" }, ""), ["regression"]);
  assert.deepEqual(resultatsPossibles({ etat: "corrige", antecedent: "regression" }, ""), ["regression"]);
  assert.deepEqual(resultatsPossibles({ etat: "a_faire", antecedent: "regression" }, ""), ["corrige", "regression", "exception"]);
  assert.deepEqual(champsAttendus({ etat: "a_faire", antecedent: "en_echec" }, "corrige"),
    { cause: true, action: true, motif: false, revue: false });
  assert.equal(nombreCorriges([{ id: 1, etat: "a_faire" }, { id: 2, etat: "a_faire", antecedent: "en_echec" }], new Set()), 1);
  assert.deepEqual(actionsRapides({ etat: "a_faire" }), ["corrige", "echec"]);
  assert.deepEqual(actionsRapides({ etat: "a_faire", antecedent: "en_echec" }), ["echec"]);
  assert.deepEqual(actionsRapides({ etat: "a_faire", antecedent: "regression" }), []);
  assert.deepEqual(actionsRapides({ etat: "en_echec" }), ["prendre"]);
  assert.deepEqual(resultatsPossibles({ etat: "a_la_main", pris_par_un_autre: true }, ""), []);
});

test("retrait propose seulement quand le serveur l'accepte, et appareils laisses de cote annonces avec la raison", () => {
  assert.equal(retirable({ etat: "a_faire" }), true);
  assert.equal(retirable({ etat: "a_faire", antecedent: "en_echec" }), false);
  assert.equal(retirable({ etat: "a_la_main", pris_par_un_autre: true }), false);
  assert.deepEqual(laissesDeCote({ pris_en_charge: 2, relance: 0, regression: 1, deja_echoue: 0 }),
    { total: 3, raisons: [["pris_en_charge", 2], ["regression", 1]] });
  assert.deepEqual(laissesDeCote({ pris_en_charge: 0, relance: 0, regression: 0, deja_echoue: 0 }), { total: 0, raisons: [] });
});
