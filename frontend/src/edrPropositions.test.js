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

// Propositions EDR sur ticket de correctif (lot E3b) : selection visibles, filtres, pagination,
// regroupement des motifs ignores et parite FR/EN. Donnees fictives uniquement.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import frTickets from "./i18n/fr/tickets.js";
import enTickets from "./i18n/en/tickets.js";
import frJetons from "./i18n/fr/jetons.js";
import enJetons from "./i18n/en/jetons.js";
import {
  MOTIFS_IGNORE_CONNUS,
  MOTIFS_TRONCATURE_CONNUS,
  PAR_PAGE_DEFAUT,
  basculerSelectionLigne,
  basculerSelectionVisible,
  cleVidePropositionsEdr,
  construireUrlPropositions,
  estPremierChargementPropositions,
  estPropositionCochable,
  idsCochablesVisibles,
  plageAffichage,
  reinitialiserErreurAjoutSiSucces,
  resumerIgnores,
  totalPourFiltre,
  tousVisiblesCoches,
} from "./edrPropositions.js";

const ici = dirname(fileURLToPath(import.meta.url));

test("estPropositionCochable : refuse deja_sur_ticket et ambiguite, autorise rapprochee et hors_inventaire", () => {
  assert.equal(estPropositionCochable({ machine_edr_id: 1, deja_sur_ticket: false, statut_kikan: "rapprochee" }), true);
  assert.equal(estPropositionCochable({ machine_edr_id: 2, deja_sur_ticket: false, statut_kikan: "hors_inventaire" }), true);
  assert.equal(estPropositionCochable({ machine_edr_id: 3, deja_sur_ticket: true, statut_kikan: "rapprochee" }), false);
  assert.equal(estPropositionCochable({ machine_edr_id: 4, deja_sur_ticket: false, statut_kikan: "ambiguite" }), false);
  assert.equal(estPropositionCochable(null), false);
});

test("basculerSelectionVisible : ne coche/decoche que les lignes cochables de la page visible", () => {
  const page1 = [
    { machine_edr_id: 10, deja_sur_ticket: false, statut_kikan: "rapprochee" },
    { machine_edr_id: 11, deja_sur_ticket: true, statut_kikan: "rapprochee" },
    { machine_edr_id: 12, deja_sur_ticket: false, statut_kikan: "ambiguite" },
    { machine_edr_id: 13, deja_sur_ticket: false, statut_kikan: "hors_inventaire" },
  ];
  assert.deepEqual(idsCochablesVisibles(page1), [10, 13]);

  // Selection initiale contenant un ID d'une autre page (99)
  const s1 = basculerSelectionVisible(page1, new Set([99]));
  assert.deepEqual([...s1].sort((a, b) => a - b), [10, 13, 99]);
  assert.equal(tousVisiblesCoches(page1, s1), true);

  // Nouveau clic : decoche uniquement la page visible (garde 99)
  const s2 = basculerSelectionVisible(page1, s1);
  assert.deepEqual([...s2], [99]);
  assert.equal(tousVisiblesCoches(page1, s2), false);

  const s3 = basculerSelectionLigne(s2, 10);
  assert.deepEqual([...s3].sort((a, b) => a - b), [10, 99]);
  const s4 = basculerSelectionLigne(s3, 10);
  assert.deepEqual([...s4], [99]);
});

test("resumerIgnores : regroupe les motifs dans l'ordre d'apparition", () => {
  assert.deepEqual(resumerIgnores([]), []);
  assert.deepEqual(
    resumerIgnores([
      { machine_edr_id: 1, motif: "deja_sur_ticket" },
      { machine_edr_id: 2, motif: "ambiguite" },
      { machine_edr_id: 3, motif: "deja_sur_ticket" },
    ]),
    [
      { motif: "deja_sur_ticket", nombre: 2 },
      { motif: "ambiguite", nombre: 1 },
    ],
  );
});

test("plageAffichage, totalPourFiltre et construireUrlPropositions", () => {
  assert.equal(PAR_PAGE_DEFAUT, 50);
  assert.deepEqual(plageAffichage(1, 50, 0), { debut: 0, fin: 0 });
  assert.deepEqual(plageAffichage(1, 50, 120), { debut: 1, fin: 50 });
  assert.deepEqual(plageAffichage(3, 50, 120), { debut: 101, fin: 120 });

  const donnees = { total_propositions: 12, nb_concerne_cve: 8, nb_a_verifier_produit: 4 };
  assert.equal(totalPourFiltre(donnees, ""), 12);
  assert.equal(totalPourFiltre(donnees, "concerne_cve"), 8);
  assert.equal(totalPourFiltre(donnees, "a_verifier_produit"), 4);

  assert.equal(construireUrlPropositions(42, { page: 2 }), "/tickets/42/correctif/propositions-edr?page=2&par_page=50");
  assert.equal(
    construireUrlPropositions(42, { page: 1, niveau: "concerne_cve" }),
    "/tickets/42/correctif/propositions-edr?page=1&par_page=50&niveau=concerne_cve",
  );
});

test("i18n tickets.edr.* : parite FR/EN et traduction de tous les motifs connus", () => {
  const clesFr = Object.keys(frTickets).filter((k) => k.startsWith("tickets.edr.")).sort();
  const clesEn = Object.keys(enTickets).filter((k) => k.startsWith("tickets.edr.")).sort();
  assert.ok(clesFr.length > 20);
  assert.deepEqual(clesFr, clesEn);

  for (const motif of MOTIFS_TRONCATURE_CONNUS) {
    assert.ok(frTickets[`tickets.edr.troncature.${motif}`], `FR manquant : ${motif}`);
    assert.ok(enTickets[`tickets.edr.troncature.${motif}`], `EN manquant : ${motif}`);
  }
  for (const motif of MOTIFS_IGNORE_CONNUS) {
    assert.ok(frTickets[`tickets.edr.ignore.${motif}.one`], `FR .one manquant : ${motif}`);
    assert.ok(frTickets[`tickets.edr.ignore.${motif}.other`], `FR .other manquant : ${motif}`);
    assert.ok(enTickets[`tickets.edr.ignore.${motif}.one`], `EN .one manquant : ${motif}`);
    assert.ok(enTickets[`tickets.edr.ignore.${motif}.other`], `EN .other manquant : ${motif}`);
  }
});

test("mention de securite EDR : formulation exacte FR et EN sur ticket et Source EDR", () => {
  const frAttendu = "L'absence de correspondance ne veut pas dire que la machine est à l'abri.";
  const enAttendu = "No match does not mean the machine is safe.";
  assert.equal(frTickets["tickets.edr.mention_securite"], frAttendu);
  assert.equal(enTickets["tickets.edr.mention_securite"], enAttendu);
  assert.equal(frJetons["jetons.edr.mention_securite"], frAttendu);
  assert.equal(enJetons["jetons.edr.mention_securite"], enAttendu);
});

test("rechargement apres erreur 409/503 : efface errAjout au succes et le conserve en echec", () => {
  const err409 = "La liste des appareils vient de changer : rechargez le ticket";
  const err503 = "Journal d'audit momentanement indisponible.";
  assert.equal(reinitialiserErreurAjoutSiSucces(err409, true), null);
  assert.equal(reinitialiserErreurAjoutSiSucces(err503, true), null);
  assert.equal(reinitialiserErreurAjoutSiSucces(err409, false), err409);
  assert.equal(reinitialiserErreurAjoutSiSucces(err503, false), err503);

  const source = readFileSync(join(ici, "components/PropositionsEdr.jsx"), "utf-8");
  assert.match(source, /setErrAjout\(\(cur\) => reinitialiserErreurAjoutSiSucces\(cur, true\)\)|setErrAjout\(null\)/);
  const blocCharger = source.slice(source.indexOf("const charger = useCallback"), source.indexOf("const basculerOuverture"));
  assert.match(blocCharger, /reinitialiserErreurAjoutSiSucces/);
});

test("bandeau Propositions EDR : aligne a gauche dans styles.css", () => {
  const css = readFileSync(join(ici, "styles.css"), "utf-8");
  assert.match(css, /\.k-edr-prop-bandeau\s*\{[^}]*align-items:\s*(?:flex-start|stretch)/);
});

test("points 1 a 7 : sans avis, source desactivee, chargement sans perte de focus, 503 lecture, repetitions, aide types et 390px", () => {
  // Point 1 : ticket sans avis CERT-FR importe (FR/EN)
  assert.equal(
    frTickets["tickets.edr.sans_avis_certfr"],
    "Ce ticket n'a pas d'avis CERT-FR importé : il n'y a rien à comparer.",
  );
  assert.equal(
    enTickets["tickets.edr.sans_avis_certfr"],
    "This ticket has no imported CERT-FR advisory: there is nothing to compare.",
  );

  // Point 2 : source EDR desactivee entre-temps (FR/EN)
  assert.equal(frTickets["tickets.edr.source_desactivee"], "La source EDR est désactivée.");
  assert.equal(enTickets["tickets.edr.source_desactivee"], "The EDR source is disabled.");

  // Point 3 : premier chargement vs rechargement filtre/page
  assert.equal(estPremierChargementPropositions(null, "chargement"), true);
  assert.equal(estPremierChargementPropositions({ propositions: [] }, "chargement"), false);
  assert.equal(estPremierChargementPropositions(null, "pret"), false);

  // Point 5 : 503 a la lecture (ne parle pas de selection ni d'enregistrement)
  assert.equal(
    frTickets["tickets.edr.erreur_503_lecture"],
    "Le journal d'audit est occupé, la liste n'a pas pu être affichée. Réessayez.",
  );
  assert.equal(
    enTickets["tickets.edr.erreur_503_lecture"],
    "The audit log is busy, the list could not be displayed. Please try again.",
  );
  assert.doesNotMatch(frTickets["tickets.edr.erreur_503_lecture"], /sélection|enregistr/i);
  assert.doesNotMatch(enTickets["tickets.edr.erreur_503_lecture"], /selection|saved/i);

  // Point 7 : aide types suivis sans "portee globale" / "global scope"
  assert.equal(
    frJetons["jetons.edr.aide_types_suivis"],
    "Seuls ces types comptent dans la couverture, avec les machines virtuelles. Sans type choisi, la couverture n'est pas chiffrée.",
  );
  assert.doesNotMatch(frJetons["jetons.edr.aide_types_suivis"], /portée globale/i);
  assert.doesNotMatch(enJetons["jetons.edr.aide_types_suivis"], /global scope/i);

  // Verifications structurelles sur PropositionsEdr.jsx
  const source = readFileSync(join(ici, "components/PropositionsEdr.jsx"), "utf-8");
  assert.match(source, /verrouChargementRef/);
  assert.match(source, /estPremierChargementPropositions/);
  assert.match(source, /tickets\.edr\.erreur_503_lecture/);
  assert.match(source, /tickets\.edr\.source_desactivee/);
  assert.match(source, /tickets\.edr\.sans_avis_certfr/);
  // Point 4 : msgAjout rendu au-dessus de errChargement
  assert.ok(
    source.indexOf("{msgAjout &&") < source.indexOf("{errChargement &&") && source.indexOf("{msgAjout &&") > -1,
    "msgAjout doit rester affiche au-dessus de errChargement",
  );
  // Point 6 : un seul lien Source EDR et plus de repetition de hors_couverture en bas
  const liensSource = source.match(/to=\{LIEN_SOURCE_EDR\}/g) || [];
  assert.equal(liensSource.length, 1, "un seul lien vers Source EDR dans PropositionsEdr.jsx");
  assert.doesNotMatch(source, /tickets\.edr\.hors_couverture/);

  // Point 7 : regle mobile 390 px pour que la pastille ne se coupe pas a droite
  const css = readFileSync(join(ici, "styles.css"), "utf-8");
  assert.match(css, /\.k-edr-prop-col-justif/);
  assert.match(css, /\.k-edr-prop-carte\s+\.k-empilable/);
});

test("focus clavier pendant chargement : aria-disabled sur filtres/pagination et focus indicateur en bout de pagination", () => {
  const source = readFileSync(join(ici, "components/PropositionsEdr.jsx"), "utf-8");
  assert.match(source, /aria-disabled=\{occupe \? "true" : undefined\}/);
  assert.match(source, /aria-disabled=\{donnees\.page > 1 && occupe \? "true" : undefined\}/);
  assert.match(source, /aria-disabled=\{donnees\.page < donnees\.total_pages && occupe \? "true" : undefined\}/);
  assert.match(source, /ref=\{indicateurPageRef\}\s+tabIndex=\{-1\}/);
  assert.match(source, /indicateurPageRef\.current\?\.focus\(\)/);

  const css = readFileSync(join(ici, "styles.css"), "utf-8");
  assert.match(css, /\.k-edr-prop-carte\s+\.k-btn\[aria-disabled="true"\]/);
});

test("E4b critere 4 : PropositionsEdr affiche non lue quand etat_cves ou etat_logiciels vaut non_lue, jamais 0", () => {
  const source = readFileSync(join(ici, "components/PropositionsEdr.jsx"), "utf-8");
  assert.match(source, /etat_cves === "non_lue"/);
  assert.match(source, /etat_logiciels === "non_lue"/);
  assert.ok(frTickets["tickets.edr.filtre_cve_non_lue"]);
  assert.ok(enTickets["tickets.edr.filtre_cve_non_lue"]);
  assert.ok(frTickets["tickets.edr.filtre_produit_non_lue"]);
  assert.ok(enTickets["tickets.edr.filtre_produit_non_lue"]);
  assert.doesNotMatch(frTickets["tickets.edr.filtre_cve_non_lue"], /\b0\b|aucune/i);
  assert.doesNotMatch(frTickets["tickets.edr.filtre_produit_non_lue"], /\b0\b|aucune/i);
});

test("E4b point 6 : cleVidePropositionsEdr distingue CVE ou logiciels non lus du filtre vide standard", () => {
  assert.equal(
    cleVidePropositionsEdr({ etat_cves: "non_lue", etat_logiciels: "lue" }, "concerne_cve"),
    "tickets.edr.vide_cves_non_lues",
  );
  assert.equal(
    cleVidePropositionsEdr({ etat_cves: "lue", etat_logiciels: "non_lue" }, "a_verifier_produit"),
    "tickets.edr.vide_logiciels_non_lus",
  );
  assert.equal(
    cleVidePropositionsEdr({ etat_cves: "non_lue", etat_logiciels: "non_lue" }, ""),
    "tickets.edr.vide",
  );
  assert.equal(
    cleVidePropositionsEdr({ etat_cves: "lue", etat_logiciels: "lue" }, "concerne_cve"),
    "tickets.edr.vide",
  );
  assert.equal(cleVidePropositionsEdr(null, "concerne_cve"), "tickets.edr.vide");

  assert.match(frTickets["tickets.edr.vide_cves_non_lues"], /CVE/i);
  assert.match(frTickets["tickets.edr.vide_logiciels_non_lus"], /logiciels/i);
  assert.match(enTickets["tickets.edr.vide_cves_non_lues"], /CVE/i);
  assert.match(enTickets["tickets.edr.vide_logiciels_non_lus"], /software/i);
});
