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

// Lot listes A (T1) : pagination cote navigateur pour Besoins et Rapport des detentions.
// node --test frontend/src/listesPagination.test.js
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { afterEach, describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { LANGUE_DEFAUT, definirLangue, t } from "./i18n.js";
import en from "./i18n/en.js";
import fr from "./i18n/fr.js";
import { colonnesPourRole } from "./lectureMinimisee.js";
import { lignesNumerotees, urlDetentions } from "./pilotage.js";
import { TAILLE_DEFAUT, libelleTotalPagination, paginer } from "./tableau.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

const lire = (relatif) => readFileSync(fileURLToPath(new URL(relatif, import.meta.url)), "utf-8");
const sourceBesoins = () => lire("./pages/Besoins.jsx");
const sourceReports = () => lire("./pages/Reports.jsx");

describe("Lot listes A - Besoins (pagination cote navigateur)", () => {
  it("C1 : 45 besoins ouverts, 20 lignes par page -> 20 lignes et barre '1-20 sur 45 besoins' (+ parite i18n)", () => {
    const besoins = Array.from({ length: 45 }, (_, i) => ({
      id: i + 1,
      salarie: `Test Salarie ${String(i + 1).padStart(2, "0")}`,
      matricule: `ZZ-TEST-${String(i + 1).padStart(3, "0")}`,
      type: "PC portable",
      quantite: 1,
      statut: "demande",
    }));
    const pag = paginer(besoins, 1, TAILLE_DEFAUT);
    assert.equal(pag.tranche.length, 20);
    assert.equal(pag.pages, 3);
    assert.equal(
      `${pag.de}-${pag.a} ${libelleTotalPagination(pag.total, t("parcours.besoins.pagination.one"), t("parcours.besoins.pagination.other"))}`,
      "1-20 sur 45 besoins",
    );

    definirLangue("en");
    assert.equal(
      `${pag.de}-${pag.a} ${libelleTotalPagination(pag.total, t("parcours.besoins.pagination.one"), t("parcours.besoins.pagination.other"))}`,
      "1-20 of 45 needs",
    );
    for (const cle of ["parcours.besoins.pagination.one", "parcours.besoins.pagination.other"]) {
      assert.ok(cle in fr, `cle absente de fr : ${cle}`);
      assert.ok(cle in en, `cle absente de en : ${cle}`);
    }

    const src = sourceBesoins();
    assert.match(src, /import Pagination from "\.\.\/components\/Pagination\.jsx"/);
    assert.match(src, /import \{ useTableau \} from "\.\.\/useTableau\.js"/);
    assert.match(src, /paginer\(items,\s*page,\s*taille\)/);
    assert.match(src, /<Tableau[\s\S]*lignes=\{pag\.tranche\}/);
    assert.match(src, /<Pagination[\s\S]*pag=\{pag\}/);
  });

  it("C2 : changement de filtre statut ou salarie depuis la page 3 -> retour page 1", () => {
    const src = sourceBesoins();
    assert.match(src, /const changerFiltre = \(valeur\) => \{ setFiltre\(valeur\); changerPage\(1\); \};/);
    assert.match(src, /const changerSalarie = \(valeur\) => \{ setForUser\(valeur\); changerPage\(1\); \};/);
    assert.match(src, /onChange=\{\(e\) => changerFiltre\(e\.target\.value\)\}/);
    assert.match(src, /onClick=\{\(\) => changerSalarie\(""\)\}/);
  });

  it("C3 : role lecture -> ordre serveur conserve sans retri cote navigateur et aucun champ masque", () => {
    // Ordre serveur pour le role lecture : tries par nom de salarie (ordre neutre, pas par date).
    const ordreServeur = Array.from({ length: 45 }, (_, i) => ({
      id: 100 - i,
      salarie: `Salarie ${String(i + 1).padStart(2, "0")}`,
      statut: "demande",
    }));
    const p1 = paginer(ordreServeur, 1, 20);
    const p2 = paginer(ordreServeur, 2, 20);
    const p3 = paginer(ordreServeur, 3, 20);
    assert.deepEqual(
      [...p1.tranche, ...p2.tranche, ...p3.tranche].map((b) => b.id),
      ordreServeur.map((b) => b.id),
    );

    const src = sourceBesoins();
    assert.doesNotMatch(src, /\btrier\s*\(/, "Besoins.jsx ne doit pas retrier la liste cote navigateur");
    assert.match(src, /useTableau\(params,\s*setParams,\s*\[\]\)/);

    const colonnes = [
      { cle: "salarie" }, { cle: "date_arrivee" }, { cle: "materiel" },
      { cle: "date_souhaitee" }, { cle: "commentaire" }, { cle: "statut" },
    ];
    const visiblesLecture = colonnesPourRole(colonnes, "lecture", ["date_arrivee", "date_souhaitee"]).map((c) => c.cle);
    assert.equal(visiblesLecture.includes("date_arrivee"), false);
    assert.equal(visiblesLecture.includes("date_souhaitee"), false);
  });

  it("C4 : ?page=99 hors limites -> derniere page ; erreur API -> message sans barre de pagination", () => {
    const besoins = Array.from({ length: 45 }, (_, i) => ({ id: i + 1 }));
    const pag = paginer(besoins, 99, 20);
    assert.equal(pag.page, 3);
    assert.equal(pag.tranche.length, 5);
    assert.deepEqual([pag.de, pag.a], [41, 45]);

    const vide = paginer([], 99, 20);
    assert.equal(vide.total, 0);

    const src = sourceBesoins();
    assert.match(src, /\.catch\(\(e\) => \{ setErr\(errorText\(e\)\); setItems\(\[\]\); \}\)/);
    assert.match(src, /items\.length === 0 \? <Empty[\s\S]*: \(\s*<>[\s\S]*<Tableau[\s\S]*<Pagination/);
  });
});

describe("Lot listes A - Rapport des detentions (pagination cote navigateur)", () => {
  it("C5 : 6 000 detentions -> 20 lignes dans le DOM, en-tete conserve le total complet (+ parite i18n)", () => {
    const rows = Array.from({ length: 6000 }, (_, i) => ({
      entite: "DEMO-ENTITE",
      service: "DEMO-SVC",
      prenom: "Test",
      nom: `Salarie ${i + 1}`,
      type: "PC portable",
      marque: "Demo",
      modele: "M1",
      numero_serie: `ZZ-TEST-${i + 1}`,
      date_remise: "2026-01-15",
    }));
    const numerotees = lignesNumerotees(rows);
    const pag = paginer(numerotees, 1, TAILLE_DEFAUT);
    assert.equal(pag.tranche.length, 20);
    assert.equal(pag.pages, 300);
    assert.equal(pag.total, 6000);
    assert.equal(
      `${pag.de}-${pag.a} ${libelleTotalPagination(pag.total, t("accueil.rapports.pagination.one"), t("accueil.rapports.pagination.other"))}`,
      "1-20 sur 6000 détentions",
    );

    definirLangue("en");
    assert.equal(
      `${pag.de}-${pag.a} ${libelleTotalPagination(pag.total, t("accueil.rapports.pagination.one"), t("accueil.rapports.pagination.other"))}`,
      "1-20 of 6000 holdings",
    );
    for (const cle of ["accueil.rapports.pagination.one", "accueil.rapports.pagination.other"]) {
      assert.ok(cle in fr, `cle absente de fr : ${cle}`);
      assert.ok(cle in en, `cle absente de en : ${cle}`);
    }

    const src = sourceReports();
    assert.match(src, /import Pagination from "\.\.\/components\/Pagination\.jsx"/);
    assert.match(src, /import \{ useTableau \} from "\.\.\/useTableau\.js"/);
    assert.match(src, /paginer\(lignes,\s*page,\s*taille\)/);
    assert.match(src, /<Tableau[\s\S]*lignes=\{pag\.tranche\}/);
    assert.match(src, /<Pagination[\s\S]*pag=\{pag\}/);
    assert.match(src, /tn\("accueil\.rapports\.lignes",\s*data\.count\)/);
    assert.match(src, /const changerEntite = \(valeur\) => \{ setEntiteId\(valeur\); changerPage\(1\); \};/);
  });

  it("C6 : exports CSV, Excel et PDF gardent /reports/holdings?format=... sans parametre de page", () => {
    for (const fmt of ["csv", "xlsx", "pdf"]) {
      assert.equal(urlDetentions(fmt, ""), `/reports/holdings?format=${fmt}`);
      assert.equal(urlDetentions(fmt, "42"), `/reports/holdings?format=${fmt}&entite_id=42`);
      assert.equal(urlDetentions(fmt, "42").includes("page"), false);
      assert.equal(urlDetentions(fmt, "42").includes("taille"), false);
    }

    const src = sourceReports();
    assert.match(src, /downloadFile\(urlDetentions\(fmt,\s*entiteId\),\s*`kikan-detentions\.\$\{fmt\}`\)/);
  });

  it("C7 : role lecture -> colonne Service absente sur toutes les pages du rapport", () => {
    const colonnes = [
      { cle: "entite" }, { cle: "service" }, { cle: "salarie" }, { cle: "type" },
      { cle: "marque" }, { cle: "modele" }, { cle: "numero_serie" }, { cle: "date_remise" },
    ];
    const colonnesLecture = colonnesPourRole(colonnes, "lecture", ["service"]);
    assert.equal(colonnesLecture.some((c) => c.cle === "service"), false);

    const rows = Array.from({ length: 65 }, (_, i) => ({ nom: `Test ${i + 1}` }));
    const numerotees = lignesNumerotees(rows);
    for (const p of [1, 2, 3, 4]) {
      const pag = paginer(numerotees, p, 20);
      assert.ok(pag.tranche.length > 0);
      assert.equal(colonnesLecture.some((c) => c.cle === "service"), false);
    }

    const src = sourceReports();
    assert.match(src, /colonnesPourRole\(COLONNES, user\.role, \["service"\]\)/);
  });
});

describe("Listes Renouvellements, Previsions et Statistiques (pagination cote navigateur)", () => {
  const source = (page) => readFileSync(new URL(`./pages/${page}.jsx`, import.meta.url), "utf8");

  for (const [page, lignes] of [["Renouvellements", "data\\??\\.items"], ["Previsions", "p\\.items"], ["Stats", "ren\\.items"]]) {
    it(`${page} : le tableau de detail n'affiche qu'une page, dans l'ordre du serveur`, () => {
      const src = source(page);
      assert.match(src, /import Pagination from "\.\.\/components\/Pagination\.jsx"/);
      assert.match(src, /useTableau\(\w+,\s*\w+,\s*\[\]\)/);
      assert.match(src, new RegExp(`paginer\\([^;]*${lignes}[^;]*page,\\s*taille\\)`));
      assert.match(src, /lignes=\{pag\.tranche\}/);
      assert.match(src, /<Pagination[\s\S]*pag=\{pag\}/);
      assert.match(src, /changerPage\(1\)/, "un changement de filtre revient a la page 1");
    });
  }
});
