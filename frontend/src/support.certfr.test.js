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

import assert from "node:assert/strict";
import test from "node:test";
import erreursEn from "./i18n/en/erreurs.js";
import erreursFr from "./i18n/fr/erreurs.js";
import { codeErreur, differencesAvis, lienCve, testRequisHoteCertFr } from "./support.js";

test("lienCve ne construit un lien que pour un identifiant CVE bien forme", () => {
  assert.equal(lienCve("CVE-2026-99001"), "https://www.cve.org/CVERecord?id=CVE-2026-99001");
  assert.equal(lienCve("CVE-2026-99001&x=1"), null);
  assert.equal(lienCve("<img src=x>"), null);
});

test("differencesAvis montre les elements ajoutes et retires d'une liste, et l'avant / apres d'un texte", () => {
  const rendu = differencesAvis([
    { champ: "cves", avant: ["CVE-2026-1001", "CVE-2026-1002"], apres: ["CVE-2026-1002", "CVE-2026-1003"] },
    { champ: "titre", avant: "Ancien", apres: "Nouveau" },
    { champ: "avis_editeurs", avant: null, apres: [{ titre: "Bulletin", url: "https://editeur.exemple.test/a", date_publication: "2026-12-18" }] },
    { champ: "date_cloture", avant: null, apres: "2026-12-20" },
  ]);
  assert.deepEqual(rendu[0], { champ: "cves", liste: true, ajoutes: ["CVE-2026-1003"], retires: ["CVE-2026-1001"] });
  assert.deepEqual(rendu[1], { champ: "titre", liste: false, avant: "Ancien", apres: "Nouveau" });
  assert.deepEqual(rendu[2], { champ: "avis_editeurs", liste: true, ajoutes: ["2026-12-18 - Bulletin - https://editeur.exemple.test/a"], retires: [] });
  assert.deepEqual(rendu[3], { champ: "date_cloture", liste: false, avant: "", apres: "2026-12-20" });
});

test("une nouvelle adresse du CERT-FR doit etre testee avant d'etre enregistree", () => {
  const reglage = { enregistre: "cert.cyber.gouv.fr", teste: null };
  assert.equal(testRequisHoteCertFr({ ...reglage, saisi: "cert.cyber.gouv.fr" }), false);
  assert.equal(testRequisHoteCertFr({ ...reglage, saisi: "nouveau.exemple.test" }), true);
  assert.equal(testRequisHoteCertFr({ ...reglage, saisi: " Nouveau.Exemple.test ", teste: "nouveau.exemple.test" }), false);
  // Revenir a l'adresse par defaut ne demande pas de test.
  assert.equal(testRequisHoteCertFr({ enregistre: "nouveau.exemple.test", teste: null, saisi: "cert.cyber.gouv.fr" }), false);
});

test("codeErreur lit le code d'une erreur de l'API, et rien d'un message quelconque", () => {
  assert.equal(codeErreur(new Error(JSON.stringify({ detail: "x", code: "certfr_reference_invalide" }))), "certfr_reference_invalide");
  assert.equal(codeErreur(new Error("panne")), null);
});

test("une reference refusee finit par la consigne de la coller seule, en francais et en anglais", () => {
  const cle = "erreurs.code.certfr_reference_invalide";
  assert.ok(erreursFr[cle].endsWith("collez la référence seule."), erreursFr[cle]);
  assert.ok(erreursEn[cle].endsWith("paste the reference on its own."), erreursEn[cle]);
});
