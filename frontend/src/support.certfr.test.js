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
import ticketsEn from "./i18n/en/tickets.js";
import ticketsFr from "./i18n/fr/tickets.js";
import {
  avisIncomplet,
  codeErreur,
  differencesAvis,
  estChampTotalAvis,
  estMajTotauxSeule,
  libelleValeurDifference,
  lienCve,
  SEUIL_CVES_VISIBLES,
  testRequisHoteCertFr,
} from "./support.js";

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

test("SEUIL_CVES_VISIBLES vaut 50 et avisIncomplet distingue tronque, ancienne copie a 200 et complet", () => {
  assert.equal(SEUIL_CVES_VISIBLES, 50);
  // Tronque connu (cves_total > len)
  assert.deepEqual(avisIncomplet(2000, 2345), { etat: "tronque", gardes: 2000, total: 2345 });
  assert.deepEqual(avisIncomplet(200, 235), { etat: "tronque", gardes: 200, total: 235 });
  // Ancienne copie sans total a exactement 200
  assert.deepEqual(avisIncomplet(200, null), { etat: "peut_etre_incomplet" });
  assert.deepEqual(avisIncomplet(200, undefined), { etat: "peut_etre_incomplet" });
  // Complet (meme a 200 si total == 200, ou < 200 sans total)
  assert.equal(avisIncomplet(200, 200), null);
  assert.equal(avisIncomplet(1568, 1568), null);
  assert.equal(avisIncomplet(199, null), null);
  assert.equal(avisIncomplet(0, 0), null);
});

test("differencesAvis reste rapide et exact sur 2000 CVE", () => {
  const avant = Array.from({ length: 200 }, (_, i) => `CVE-2026-${String(i).padStart(5, "0")}`);
  const apres = Array.from({ length: 1568 }, (_, i) => `CVE-2026-${String(i).padStart(5, "0")}`);
  const rendu = differencesAvis([{ champ: "cves", avant, apres }]);
  assert.equal(rendu[0].ajoutes.length, 1368);
  assert.equal(rendu[0].retires.length, 0);
});

test("les libelles i18n FR et EN pour l'incompletude et le depliage CVE sont presents", () => {
  const cles = [
    "tickets.certfr.cves_afficher_tout",
    "tickets.certfr.cves_reduire",
    "tickets.certfr.cves_incomplet",
    "tickets.certfr.produits_incomplet",
    "tickets.certfr.liste_peut_etre_incomplete",
  ];
  for (const cle of cles) {
    assert.ok(ticketsFr[cle], `Cle FR manquante : ${cle}`);
    assert.ok(ticketsEn[cle], `Cle EN manquante : ${cle}`);
  }
  assert.equal(ticketsFr["tickets.certfr.liste_peut_etre_incomplete"], "Liste peut-être incomplète. Actualisez l'avis ou consultez le CERT-FR.");
  assert.equal(ticketsFr["tickets.certfr.cves_incomplet"], "Liste incomplète : {gardes} CVE sur {total}. Voir l'avis d'origine.");
  assert.equal(ticketsFr["tickets.certfr.cves_afficher_tout"], "Afficher les {total} CVE");
});

test("les differences de totaux seuls sont reconnues, formatees sans nom technique en FR et EN", () => {
  assert.equal(estChampTotalAvis("cves_total"), true);
  assert.equal(estChampTotalAvis("produits_total"), true);
  assert.equal(estChampTotalAvis("cves"), false);

  const diffsTotaux = [
    { champ: "cves_total", avant: null, apres: "200" },
    { champ: "produits_total", avant: null, apres: "250" },
  ];
  assert.equal(estMajTotauxSeule(diffsTotaux), true);
  assert.equal(estMajTotauxSeule([{ champ: "produits_total", avant: "250", apres: "260" }]), false);
  assert.equal(estMajTotauxSeule([{ champ: "cves", avant: [], apres: ["CVE-2026-00001"] }]), false);
  assert.equal(estMajTotauxSeule([]), false);

  const rendu = differencesAvis(diffsTotaux);
  assert.deepEqual(rendu, [
    { champ: "cves_total", liste: false, avant: "", apres: "200" },
    { champ: "produits_total", liste: false, avant: "", apres: "250" },
  ]);

  assert.equal(libelleValeurDifference("cves_total", ""), ticketsFr["tickets.certfr.non_enregistre"]);
  assert.equal(libelleValeurDifference("cves_total", "200"), "200");
  assert.equal(libelleValeurDifference("titre", ""), ticketsFr["tickets.certfr.non_fourni"]);

  const cles = [
    "tickets.certfr.champ.cves_total",
    "tickets.certfr.champ.produits_total",
    "tickets.certfr.non_enregistre",
    "tickets.certfr.differences_totaux_titre",
  ];
  for (const cle of cles) {
    assert.ok(ticketsFr[cle], `Cle FR manquante : ${cle}`);
    assert.ok(ticketsEn[cle], `Cle EN manquante : ${cle}`);
    assert.ok(!/cves_total|produits_total/i.test(ticketsFr[cle]), `Nom technique en FR : ${ticketsFr[cle]}`);
    assert.ok(!/cves_total|produits_total/i.test(ticketsEn[cle]), `Nom technique en EN : ${ticketsEn[cle]}`);
  }
});
