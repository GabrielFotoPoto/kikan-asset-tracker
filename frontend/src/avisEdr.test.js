/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini).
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

// Compteurs EDR sur la vue "Avis a valider" (lot E5) : regles d'affichage pures FR/EN. Donnees fictives.
import { afterEach, test } from "node:test";
import assert from "node:assert/strict";
import { LANGUE_DEFAUT, definirLangue } from "./i18n.js";
import { badgesCompteurAvisEdr, detailsCompteurAvisEdr, doitChargerCompteursAvisEdr } from "./avisEdr.js";

afterEach(() => { definirLangue(LANGUE_DEFAUT); });

test("E5-01 : 3 concernees CVE et 1 a verifier produit", () => {
  const badges = badgesCompteurAvisEdr(
    {
      etat_fiche: "lue",
      nb_concerne_cve: 3,
      nb_a_verifier_produit: 1,
      nb_hors_inventaire: 1,
      nb_sans_correspondance: 39,
      tronque: false,
      aucune_correspondance_fiable: false,
    },
    { etat_cves: "lue", etat_logiciels: "lue" },
  );
  assert.deepEqual(
    badges.map((b) => [b.ton, b.texte]),
    [
      ["danger", "3 concernées (CVE trouvée)"],
      ["attention", "1 à vérifier (produit présent)"],
    ],
  );
  const details = detailsCompteurAvisEdr(
    { nb_hors_inventaire: 1, nb_sans_correspondance: 39 },
    { couverture_configuree: true, nb_hors_couverture: 6, etat_cves: "lue", etat_logiciels: "lue" },
  );
  assert.match(details, /1 hors inventaire Kikan/);
  assert.match(details, /39 machines lues sans correspondance/);
  assert.match(details, /6 hors couverture/);
});

test("E5-02 : aucune correspondance fiable uniquement si fiche lue, CVE+logiciels lus et calcul complet", () => {
  const badges = badgesCompteurAvisEdr(
    {
      etat_fiche: "lue",
      nb_concerne_cve: 0,
      nb_a_verifier_produit: 0,
      tronque: false,
      aucune_correspondance_fiable: true,
    },
    { etat_cves: "lue", etat_logiciels: "lue" },
  );
  assert.deepEqual(badges.map((b) => [b.ton, b.texte]), [["neutre", "Aucune correspondance (EDR)"]]);

  definirLangue("en");
  const badgesEn = badgesCompteurAvisEdr(
    {
      etat_fiche: "lue",
      nb_concerne_cve: 0,
      nb_a_verifier_produit: 0,
      tronque: false,
      aucune_correspondance_fiable: true,
    },
    { etat_cves: "lue", etat_logiciels: "lue" },
  );
  assert.deepEqual(badgesEn.map((b) => [b.ton, b.texte]), [["neutre", "No match (EDR)"]]);
});

test("E5 : fiche non lue, illisible, partie non lue ou calcul partiel -> jamais Aucune correspondance", () => {
  const enAttente = badgesCompteurAvisEdr(
    { etat_fiche: "en_attente", nb_concerne_cve: 0, nb_a_verifier_produit: 0, tronque: false, aucune_correspondance_fiable: false },
    { etat_cves: "lue", etat_logiciels: "lue" },
  );
  assert.equal(enAttente.some((b) => /Aucune correspondance/i.test(b.texte)), false);
  assert.match(enAttente[0].texte, /pas encore lue/i);

  const echec = badgesCompteurAvisEdr(
    { etat_fiche: "echec", nb_concerne_cve: 0, nb_a_verifier_produit: 0, tronque: false, aucune_correspondance_fiable: false },
    { etat_cves: "lue", etat_logiciels: "lue" },
  );
  assert.equal(echec.some((b) => /Aucune correspondance/i.test(b.texte)), false);
  assert.match(echec[0].texte, /illisible/i);

  const cvesNonLues = badgesCompteurAvisEdr(
    { etat_fiche: "lue", nb_concerne_cve: 0, nb_a_verifier_produit: 0, tronque: false, aucune_correspondance_fiable: false },
    { etat_cves: "non_lue", etat_logiciels: "lue" },
  );
  assert.equal(cvesNonLues.some((b) => /Aucune correspondance/i.test(b.texte)), false);
  assert.equal(cvesNonLues.some((b) => /CVE : Non lue/i.test(b.texte)), true);

  const partiel = badgesCompteurAvisEdr(
    { etat_fiche: "lue", nb_concerne_cve: 0, nb_a_verifier_produit: 2, tronque: true, aucune_correspondance_fiable: false },
    { etat_cves: "lue", etat_logiciels: "lue" },
  );
  assert.equal(partiel.some((b) => /au moins 2/i.test(b.texte)), true);

  const partielZero = badgesCompteurAvisEdr(
    { etat_fiche: "lue", nb_concerne_cve: 0, nb_a_verifier_produit: 0, tronque: true, aucune_correspondance_fiable: false },
    { etat_cves: "lue", etat_logiciels: "lue" },
  );
  assert.equal(partielZero.some((b) => /Aucune correspondance/i.test(b.texte)), false);
  assert.equal(partielZero.some((b) => /partiel/i.test(b.texte)), true);
});

test("Lot B point 2 : etat_fiche vide -> Fiche sans CVE ni produit (EDR) FR/EN et details vides", () => {
  const badges = badgesCompteurAvisEdr(
    { etat_fiche: "vide", nb_concerne_cve: 0, nb_a_verifier_produit: 0, tronque: false, aucune_correspondance_fiable: false },
    { etat_cves: "lue", etat_logiciels: "lue" },
  );
  assert.deepEqual(badges.map((b) => [b.ton, b.texte]), [["neutre", "Fiche sans CVE ni produit (EDR)"]]);
  assert.equal(detailsCompteurAvisEdr({ etat_fiche: "vide", nb_sans_correspondance: 10 }, { etat_cves: "lue", etat_logiciels: "lue" }), "");

  definirLangue("en");
  const badgesEn = badgesCompteurAvisEdr(
    { etat_fiche: "vide", nb_concerne_cve: 0, nb_a_verifier_produit: 0, tronque: false, aucune_correspondance_fiable: false },
    { etat_cves: "lue", etat_logiciels: "lue" },
  );
  assert.deepEqual(badgesEn.map((b) => [b.ton, b.texte]), [["neutre", "Advisory sheet without CVE or product (EDR)"]]);
});

test("Lot B point 3 : nb_sans_correspondance masque si tronque ou partie non lue", () => {
  const complet = detailsCompteurAvisEdr(
    { etat_fiche: "lue", nb_hors_inventaire: 0, nb_sans_correspondance: 39, tronque: false },
    { etat_cves: "lue", etat_logiciels: "lue" },
  );
  assert.match(complet, /39 machines lues sans correspondance/);

  const tronque = detailsCompteurAvisEdr(
    { etat_fiche: "lue", nb_hors_inventaire: 0, nb_sans_correspondance: 39, tronque: true },
    { etat_cves: "lue", etat_logiciels: "lue" },
  );
  assert.doesNotMatch(tronque, /sans correspondance/);

  const cveNonLue = detailsCompteurAvisEdr(
    { etat_fiche: "lue", nb_hors_inventaire: 0, nb_sans_correspondance: 39, tronque: false },
    { etat_cves: "non_lue", etat_logiciels: "lue" },
  );
  assert.doesNotMatch(cveNonLue, /sans correspondance/);

  const logNonLue = detailsCompteurAvisEdr(
    { etat_fiche: "lue", nb_hors_inventaire: 0, nb_sans_correspondance: 39, tronque: false },
    { etat_cves: "lue", etat_logiciels: "non_lue" },
  );
  assert.doesNotMatch(logNonLue, /sans correspondance/);
});

test("Lot B point 4 : CVE/Logiciels Non lue et Calcul partiel affiches meme avec un resultat", () => {
  const prodAvecCveNonLue = badgesCompteurAvisEdr(
    { etat_fiche: "lue", nb_concerne_cve: 0, nb_a_verifier_produit: 2, tronque: false, aucune_correspondance_fiable: false },
    { etat_cves: "non_lue", etat_logiciels: "lue" },
  );
  assert.deepEqual(
    prodAvecCveNonLue.map((b) => [b.ton, b.texte]),
    [
      ["attention", "2 à vérifier (produit présent)"],
      ["neutre", "CVE : Non lue"],
    ],
  );

  const cveAvecLogNonLueEtTronque = badgesCompteurAvisEdr(
    { etat_fiche: "lue", nb_concerne_cve: 1, nb_a_verifier_produit: 2, tronque: true, aucune_correspondance_fiable: false },
    { etat_cves: "lue", etat_logiciels: "non_lue" },
  );
  assert.deepEqual(
    cveAvecLogNonLueEtTronque.map((b) => [b.ton, b.texte]),
    [
      ["danger", "1 concernée (CVE trouvée)"],
      ["attention", "Au moins 2 à vérifier (produit présent)"],
      ["attention", "Calcul partiel (EDR)"],
      ["neutre", "Logiciels : Non lue"],
    ],
  );
});

test("Lot B point 6 : doitChargerCompteursAvisEdr evite le recalcul quand toutes les refs sont deja en cache", () => {
  const cache = new Map([
    ["CERTFR-2026-ALE-901", { reference: "CERTFR-2026-ALE-901" }],
    ["CERTFR-2026-AVI-9015", { reference: "CERTFR-2026-AVI-9015" }],
  ]);
  const etatActif = { source_active: true };
  assert.equal(doitChargerCompteursAvisEdr([], etatActif, cache), false);
  assert.equal(doitChargerCompteursAvisEdr(["CERTFR-2026-ALE-901"], null, cache), true);
  assert.equal(doitChargerCompteursAvisEdr(["CERTFR-2026-AVI-9015"], etatActif, cache), false);
  assert.equal(doitChargerCompteursAvisEdr(["CERTFR-2026-AVI-9015", "CERTFR-2026-AVI-9020"], etatActif, cache), true);
  assert.equal(doitChargerCompteursAvisEdr(["CERTFR-2026-AVI-9020"], { source_active: false }, new Map()), false);
});
