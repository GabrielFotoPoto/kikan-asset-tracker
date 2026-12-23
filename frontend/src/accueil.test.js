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
  TITRE_ACCUEIL,
  TITRE_DOCUMENT_ACCUEIL,
  actionsFrequentesAccueil,
  cartesAttentionAccueil,
  listerEnFrancais,
  phraseResumeAccueil,
  texteToutEstAJour,
  titreSectionAttention,
} from "./accueil.js";

test("titres de l'ecran d'accueil : Aujourd'hui", () => {
  assert.equal(TITRE_ACCUEIL, "Aujourd'hui");
  assert.equal(TITRE_DOCUMENT_ACCUEIL, "Aujourd'hui - Kikan");
});

test("actions frequentes : informatique, rh, lecture et refus par defaut", () => {
  const it = actionsFrequentesAccueil("informatique");
  assert.deepEqual(it.map((a) => a.libelle), [
    "Préparer une arrivée",
    "Ouvrir un ticket",
    "Remettre du matériel",
    "Déclarer un départ",
  ]);
  assert.deepEqual(it.map((a) => a.vers), ["/utilisateurs", "/tickets?nouveau=1", "/remises", "/sorties"]);

  const rh = actionsFrequentesAccueil("rh");
  assert.deepEqual(rh.map((a) => a.libelle), [
    "Préparer une arrivée",
    "Saisir un besoin",
    "Déclarer un départ",
    "Examiner les accès",
  ]);
  for (const a of rh) {
    assert.ok(!a.vers.startsWith("/tickets"), "RH ne doit jamais recevoir d'action ticket");
    assert.ok(!a.vers.startsWith("/remises"), "RH ne doit jamais recevoir d'action remise");
    assert.ok(!a.vers.includes("vue=renouvellements"), "RH ne doit jamais recevoir d'action renouvellement");
  }

  assert.deepEqual(actionsFrequentesAccueil("lecture"), []);
  assert.deepEqual(actionsFrequentesAccueil("demandeur"), []);
  assert.deepEqual(actionsFrequentesAccueil("inconnu"), []);
  assert.deepEqual(actionsFrequentesAccueil(null), []);
});

test("cartes d'attention : seules les valeurs > 0 sont retournees, filtrees par role", () => {
  const plein = { validations: 2, tickets: 3, besoins: 4, retard: 1, anomalies: 5, enDepart: 2 };

  const it = cartesAttentionAccueil("informatique", plein);
  assert.deepEqual(it.map((c) => c.cle), ["valider", "tickets", "besoins", "retard", "anomalies"]);
  assert.equal(it[0].court, "2 validations");
  assert.equal(it[1].court, "3 nouveaux tickets");
  assert.equal(it[2].court, "4 besoins à préparer");
  assert.equal(it[3].court, "1 renouvellement en retard");
  assert.equal(it[4].court, "5 anomalies d'accès");

  const rh = cartesAttentionAccueil("rh", plein);
  assert.deepEqual(rh.map((c) => c.cle), ["valider", "departs", "anomalies"]);
  assert.equal(rh[1].court, "2 départs à suivre");

  const lecture = cartesAttentionAccueil("lecture", plein);
  assert.deepEqual(lecture.map((c) => c.cle), ["besoins", "anomalies"]);
  assert.deepEqual(lecture.map((c) => c.action), ["Consulter", "Consulter"]);

  assert.deepEqual(cartesAttentionAccueil("inconnu", plein), []);
});

test("cartes d'attention : rien a traiter renvoie une liste vide pour les trois roles", () => {
  const vide = { validations: 0, tickets: 0, besoins: 0, retard: 0, anomalies: 0, enDepart: 0 };
  for (const role of ["informatique", "rh", "lecture"]) {
    assert.deepEqual(cartesAttentionAccueil(role, vide), []);
    assert.deepEqual(cartesAttentionAccueil(role, {}), []);
  }
  // Valeurs negatives ou invalides ignorees
  assert.deepEqual(cartesAttentionAccueil("informatique", { besoins: -2, anomalies: NaN, retard: Infinity }), []);
});

test("listerEnFrancais : 0, 1, 2 et 3+ elements", () => {
  assert.equal(listerEnFrancais([]), "");
  assert.equal(listerEnFrancais(["1 validation"]), "1 validation");
  assert.equal(listerEnFrancais(["1 validation", "2 besoins"]), "1 validation et 2 besoins");
  assert.equal(listerEnFrancais(["a", "b", "c"]), "a, b et c");
});

test("phrase de resume par regles fixes : chargement, indisponible, tout a jour, 1 point, plusieurs points, lecture", () => {
  assert.equal(phraseResumeAccueil("informatique", [], { etat: "chargement" }), "");
  assert.equal(phraseResumeAccueil("informatique", [], { etat: "indisponible" }), "");

  assert.equal(
    phraseResumeAccueil("informatique", []),
    "Tout est à jour sur votre périmètre. Vous pouvez préparer la suite sans urgence.",
  );
  assert.equal(
    phraseResumeAccueil("rh", []),
    "Tout est à jour sur votre périmètre. Vous pouvez préparer la suite sans urgence.",
  );
  assert.equal(
    phraseResumeAccueil("lecture", []),
    "Vous consultez Kikan en lecture seule : tout est à jour sur votre périmètre.",
  );

  const unPoint = cartesAttentionAccueil("informatique", { besoins: 1 });
  assert.equal(
    phraseResumeAccueil("informatique", unPoint),
    "Un point demande votre attention : 1 besoin à préparer.",
  );

  const troisPoints = cartesAttentionAccueil("informatique", { besoins: 2, retard: 1, anomalies: 3 });
  assert.equal(
    phraseResumeAccueil("informatique", troisPoints),
    "3 points demandent votre attention : 2 besoins à préparer, 1 renouvellement en retard et 3 anomalies d'accès.",
  );

  const lecturePlein = cartesAttentionAccueil("lecture", { besoins: 2, anomalies: 1 });
  assert.equal(
    phraseResumeAccueil("lecture", lecturePlein),
    "Vous consultez Kikan en lecture seule : aucune action n'est attendue de votre part.",
  );
});

test("titre de section et texte Tout est a jour selon le role", () => {
  assert.equal(titreSectionAttention("informatique"), "À traiter");
  assert.equal(titreSectionAttention("rh"), "À traiter");
  assert.equal(titreSectionAttention("lecture"), "Pour consulter");
  assert.equal(texteToutEstAJour("informatique").titre, "Tout est à jour");
  assert.equal(texteToutEstAJour("lecture").titre, "Tout est à jour");
  assert.match(texteToutEstAJour("informatique").phrase, /Aucun point en attente/);
  assert.match(texteToutEstAJour("lecture").phrase, /consultation/);
});

test("contrat C1 : Dashboard.jsx et Palette.jsx partagent le noyau POST /palette sans nouvel endpoint ni touche a nav.js", () => {
  const dash = readFileSync(new URL("./pages/Dashboard.jsx", import.meta.url), "utf8");
  const pal = readFileSync(new URL("./components/Palette.jsx", import.meta.url), "utf8");
  assert.match(pal, /export function useRecherchePalette/);
  assert.match(pal, /export function ListeResultatsPalette/);
  assert.match(pal, /export function RecherchePaletteIntegree/);
  assert.match(pal, /api\.post\(["']\/palette["']/);
  assert.match(dash, /RecherchePaletteIntegree/);
  assert.match(dash, /titreAccueil/);
  assert.match(dash, /titreDocumentAccueil/);
  assert.match(dash, /IllustrationVide\s+nom="ok"/);
  assert.match(dash, /actionsFrequentesAccueil/);
  assert.match(dash, /cartesAttentionAccueil/);
  assert.match(dash, /phraseResumeAccueil/);
  assert.doesNotMatch(dash, /from ["']\.\.\/nav\.js["']/);
});

test("veille CERT-FR : deux cartes pour l'informatique seule, vers la vue des avis", () => {
  const compteurs = { avis: 3, veilleJours: 3 };
  const cartes = cartesAttentionAccueil("informatique", compteurs);
  assert.deepEqual(cartes.map((c) => [c.cle, c.ton, c.vers, c.valeur ?? c.n]), [
    ["avis", "info", "/tickets?vue=avis", 3],
    ["veille", "attention", "/tickets?vue=avis", "3 jours"],
  ]);
  assert.equal(cartes[0].label, "Avis à valider");
  assert.equal(cartes[1].label, "Veille CERT-FR sans lecture");
  for (const role of ["rh", "lecture", "demandeur"]) assert.deepEqual(cartesAttentionAccueil(role, compteurs), []);
  assert.deepEqual(cartesAttentionAccueil("informatique", { avis: 0 }), []);
});
