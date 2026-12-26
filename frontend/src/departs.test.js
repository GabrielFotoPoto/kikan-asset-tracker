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

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  LIMITE_DEPARTS_ACCUEIL, etatAccueil, normaliserAccueil, pourcentageAnneau, texteTroncatureDeparts,
} from "./departs.js";

test("constantes d'accueil : 50 lignes, et plus de 90 jours en dur dans le frontend", () => {
  assert.equal(LIMITE_DEPARTS_ACCUEIL, 50);
  const departs = readFileSync(new URL("./departs.js", import.meta.url), "utf8");
  const dashboard = readFileSync(new URL("./pages/Dashboard.jsx", import.meta.url), "utf8");
  const fr = readFileSync(new URL("./i18n/fr/accueil.js", import.meta.url), "utf8");
  const en = readFileSync(new URL("./i18n/en/accueil.js", import.meta.url), "utf8");
  for (const source of [departs, dashboard]) assert.doesNotMatch(source, /JOURS_SORTIS_RECENTS|90\s*jours|90\s*days/);
  assert.doesNotMatch(fr, /90 jours/);
  assert.doesNotMatch(en, /90 days/);
});

test("pourcentageAnneau : null quand total est nul ou invalide, ratio borne entre 0 et 100 sinon", () => {
  assert.equal(pourcentageAnneau(0, 0), null);
  assert.equal(pourcentageAnneau(5, 0), null);
  assert.equal(pourcentageAnneau(0, 10), 0);
  assert.equal(pourcentageAnneau(25, 100), 25);
  assert.equal(pourcentageAnneau(150, 100), 100);
});

test("etatAccueil : distingue chargement, indisponible et pret sans afficher de faux zeros", () => {
  assert.equal(etatAccueil(null, null), "chargement");
  assert.equal(etatAccueil(null, "Erreur reseau"), "indisponible");
  assert.equal(etatAccueil({ utilisateurs: { total: 0, en_depart: 0 } }, null), "pret");
  assert.equal(etatAccueil({ utilisateurs: { total: 0, en_depart: 0 } }, "Erreur"), "pret");
});

test("normaliserAccueil : renvoie null quand la reponse n'est pas encore chargee", () => {
  assert.equal(normaliserAccueil(null, { avecDate: true }), null);
  assert.equal(normaliserAccueil(undefined, { avecDate: false }), null);
});

test("normaliserAccueil : reponse informatique/rh complete avec totaux superieurs a la borne de 50", () => {
  const res = normaliserAccueil({
    utilisateurs: { total: 420, en_depart: 65 },
    actifs: { total: 900, affecte: 720, stock: 120 },
    compteurs: { besoins: 12, anomalies: 3, retard: 7, arrivees: 4, departs: 65 },
    departs: {
      limite: 50,
      jours_sortis_recents: 30,
      en_depart: [{ id: 1, nom: "Martin", prenom: "Alice", matricule: "M1", statut: "en_depart", date_sortie: "2026-12-10" }],
      en_depart_total: 65,
      sortis_recents: [{ id: 2, nom: "Durand", prenom: "Luc", matricule: "M2", statut: "sorti", date_sortie: "2026-11-20" }],
      sortis_recents_total: 58,
    },
  }, { avecDate: true });
  assert.deepEqual(res.utilisateurs, { total: 420, enDepart: 65 });
  assert.deepEqual(res.actifs, { total: 900, affecte: 720, stock: 120 });
  assert.deepEqual(res.compteurs, { besoins: 12, anomalies: 3, retard: 7, arrivees: 4, departs: 65 });
  assert.equal(res.departs.enDepart.length, 1);
  assert.equal(res.departs.enDepartTotal, 65);
  assert.equal(res.departs.sortisRecents.length, 1);
  assert.equal(res.departs.sortisRecentsTotal, 58);
  assert.equal(res.departs.joursSortisRecents, 30);
});

test("normaliserAccueil : la duree des sortis recents vient du serveur, sans repli 90 en dur", () => {
  const base = {
    utilisateurs: { total: 1, en_depart: 0 },
    actifs: { total: 0, affecte: 0, stock: 0 },
    compteurs: {},
    departs: { limite: 50, en_depart: [], en_depart_total: 0, sortis_recents: [], sortis_recents_total: 0 },
  };
  assert.equal(normaliserAccueil({ ...base, departs: { ...base.departs, jours_sortis_recents: 45 } }, { avecDate: true })
    .departs.joursSortisRecents, 45);
  for (const valeur of [undefined, null, 0, -1, "30", 90.5, Infinity]) {
    assert.equal(normaliserAccueil({ ...base, departs: { ...base.departs, jours_sortis_recents: valeur } }, { avecDate: true })
      .departs.joursSortisRecents, null, String(valeur));
  }
});

test("normaliserAccueil : role lecture (avecDate=false) tolere l'absence de sortis_recents, retard, arrivees et departs", () => {
  const res = normaliserAccueil({
    utilisateurs: { total: 40, en_depart: 2 },
    actifs: { total: 80, affecte: 60, stock: 15 },
    compteurs: { besoins: 4, anomalies: 1 },
    departs: {
      limite: 50,
      en_depart: [{ id: 1, nom: "Bernard", prenom: "Claire", matricule: "M3", statut: "en_depart" }],
      en_depart_total: 2,
    },
  }, { avecDate: false });
  assert.equal(res.compteurs.besoins, 4);
  assert.equal(res.compteurs.anomalies, 1);
  assert.equal(res.compteurs.retard, undefined);
  assert.equal(res.compteurs.arrivees, undefined);
  assert.equal(res.compteurs.departs, undefined);
  assert.equal(res.departs.enDepartTotal, 2);
  assert.deepEqual(res.departs.sortisRecents, []);
  assert.equal(res.departs.sortisRecentsTotal, 0);
});

test("texteTroncatureDeparts : null si tout est affiche, mention explicite avec ordre si tronque", () => {
  assert.equal(texteTroncatureDeparts(0, 0), null);
  assert.equal(texteTroncatureDeparts(12, 12), null);
  assert.equal(texteTroncatureDeparts(50, 50), null);
  const msgSansOrdre = texteTroncatureDeparts(50, 73);
  assert.match(msgSansOrdre, /50 premiers sur 73/);
  assert.match(msgSansOrdre, /Voir toutes les sorties/);
  const msgEnDepart = texteTroncatureDeparts(50, 73, { ordre: "du plus proche au plus lointain" });
  assert.match(msgEnDepart, /50 premiers \(du plus proche au plus lointain\) sur 73/);
  const msgSortis = texteTroncatureDeparts(50, 61, { ordre: "du plus récent au plus ancien" });
  assert.match(msgSortis, /50 premiers \(du plus récent au plus ancien\) sur 61/);
  const msgLecture = texteTroncatureDeparts(50, 52, { ordre: "par ordre alphabétique" });
  assert.match(msgLecture, /50 premiers \(par ordre alphabétique\) sur 52/);
});

test("contrat Dashboard.jsx : appelle GET /accueil, jamais /users ni /assets, gere etats accessibles et note de troncature reliee au tableau", () => {
  const source = readFileSync(new URL("./pages/Dashboard.jsx", import.meta.url), "utf8");
  const tableauSource = readFileSync(new URL("./components/charte/Tableau.jsx", import.meta.url), "utf8");
  assert.match(source, /api\.get\(["']\/accueil["']\)/);
  assert.doesNotMatch(source, /api\.get\(["']\/users["']\)/);
  assert.doesNotMatch(source, /api\.get\(["']\/assets["']\)/);
  assert.match(source, /etat === "chargement"/);
  assert.match(source, /etat === "indisponible"/);
  assert.match(source, /role="status"/);
  assert.match(source, /aria-live="polite"/);
  assert.match(source, /id="note-troncature-departs"/);
  assert.match(source, /decritPar=\{noteTroncature \? "note-troncature-departs" : undefined\}/);
  assert.match(source, /joursSortisRecents/);
  assert.match(source, /t\("accueil\.dashboard\.legende_sortis",\s*\{\s*jours:/);
  assert.match(source, /t\("accueil\.dashboard\.vide_sortis",\s*\{\s*jours:/);
  assert.match(tableauSource, /aria-describedby=\{decritPar \|\| undefined\}/);
});
