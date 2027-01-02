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

// Source d'inventaire et de vulnerabilites EDR (lot E2b) : validation des bornes, import CSV,
// fraicheur du dernier import, parite FR/EN et garde contre l'ecrasement de saisie. Donnees fictives.
import { afterEach, test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { LANGUE_DEFAUT, definirLangue } from "./i18n.js";
import {
  BORNES_REGLAGES_API_EDR,
  BORNES_REGLAGES_EDR,
  CHAMPS_REGLAGES_API,
  CHAMPS_REGLAGES_CSV,
  NOUVELLE_SOURCE,
  afficherBadgesCompteApi,
  avecVerrouSynchrone,
  champsImportEdr,
  conservationEdrReduite,
  correspondanceOuModifiee,
  corpsSynchroApiEdr,
  derniereLectureSources,
  doitDemarrerSondageApi,
  enregistrerReglagesEdr,
  estImportAncien,
  etatImportEdr,
  etatPartieCompteApi,
  executerAvecRechargementSources,
  libelleBadgePartieEdr,
  messageAlerteReductionApi,
  messageErreurActionApiEdr,
  messageFinSynchroApi,
  normaliserCleOuEdr,
  normaliserIdsTypesEdr,
  parserComptesIgnoresEdr,
  peutLancerApercuEdr,
  peutTesterOuSynchroniserApi,
  peutValiderImportEdr,
  sansReglagesEdrInchanges,
  sonderEtatApiEdr,
  sourcesAnciennes,
  sourcesDuModeEdr,
  totauxSources,
  typesMaterielAffichablesEdr,
  validerCorrespondanceOuEdr,
  validerReglagesDernierUtilisateurEdr,
  validerReglagesEdr,
  variablesEnvManquantesEdr,
} from "./edrSource.js";

const ici = dirname(fileURLToPath(import.meta.url));
afterEach(() => definirLangue(LANGUE_DEFAUT));

test("validation des reglages EDR : payload complet (actif, seuil_obsolescence_jours, seuil_alerte_heures, conservation_jours, conservation_sans_lecture_jours, max_cves_par_machine, max_cves_total, max_logiciels_par_machine, types_materiel_suivis_ids)", () => {
  assert.deepEqual(CHAMPS_REGLAGES_CSV, [
    "seuil_obsolescence_jours",
    "seuil_alerte_heures",
    "conservation_jours",
    "conservation_sans_lecture_jours",
    "max_cves_par_machine",
    "max_cves_total",
    "max_logiciels_par_machine",
  ]);
  const res = validerReglagesEdr({
    actif: true,
    source_active: true,
    seuil_obsolescence_jours: "7",
    seuil_alerte_heures: "48",
    conservation_jours: "30",
    conservation_sans_lecture_jours: "30",
    max_cves_par_machine: "10000",
    max_cves_total: "200000",
    max_logiciels_par_machine: "10000",
    types_materiel_suivis_ids: [3, 1, 3],
  });
  assert.equal(res.valide, true);
  assert.deepEqual(res.erreurs, {});
  assert.deepEqual(res.valeurs, {
    actif: true,
    seuil_obsolescence_jours: 7,
    seuil_alerte_heures: 48,
    conservation_jours: 30,
    conservation_sans_lecture_jours: 30,
    max_cves_par_machine: 10000,
    max_cves_total: 200000,
    max_logiciels_par_machine: 10000,
    types_materiel_suivis_ids: [1, 3],
  });
  assert.equal("source_active" in res.valeurs, false);
});

test("validation des reglages EDR : hors bornes, vide ou non entier refuse avec erreur par champ (FR et EN)", () => {
  const resFr = validerReglagesEdr({
    seuil_obsolescence_jours: "0",
    seuil_alerte_heures: "500",
    conservation_jours: "12.5",
    max_cves_par_machine: "1999",
    max_cves_total: "9999",
    max_logiciels_par_machine: "50001",
  });
  assert.equal(resFr.valide, false);
  assert.ok(resFr.erreurs.seuil_obsolescence_jours.includes("1"));
  assert.ok(resFr.erreurs.seuil_obsolescence_jours.includes("90"));
  assert.ok(resFr.erreurs.seuil_alerte_heures.includes("6"));
  assert.ok(resFr.erreurs.seuil_alerte_heures.includes("168"));
  assert.ok(resFr.erreurs.conservation_jours.length > 0);
  assert.ok(resFr.erreurs.max_cves_par_machine.includes("2000"));
  assert.ok(resFr.erreurs.max_cves_par_machine.includes("50000"));
  assert.ok(resFr.erreurs.max_cves_total.includes("10000"));
  assert.ok(resFr.erreurs.max_cves_total.includes("1000000"));
  assert.ok(resFr.erreurs.max_logiciels_par_machine.includes("2000"));
  assert.ok(resFr.erreurs.max_logiciels_par_machine.includes("50000"));

  definirLangue("en");
  const resEn = validerReglagesEdr({
    seuil_obsolescence_jours: "7",
    seuil_alerte_heures: "48",
    conservation_jours: "3",
    max_cves_par_machine: "10000",
    max_cves_total: "200000",
    max_logiciels_par_machine: "10000",
  });
  assert.equal(resEn.valide, false);
  assert.equal(resEn.erreurs.seuil_obsolescence_jours, undefined);
  assert.equal(resEn.erreurs.seuil_alerte_heures, undefined);
  assert.equal(resEn.erreurs.max_cves_par_machine, undefined);
  assert.equal(resEn.erreurs.max_cves_total, undefined);
  assert.equal(resEn.erreurs.max_logiciels_par_machine, undefined);
  assert.ok(resEn.erreurs.conservation_jours.includes("7"));
  assert.ok(resEn.erreurs.conservation_jours.includes("365"));
});

test("bornes EDR alignees sur edr_socle.py pour les champs affiches", () => {
  assert.deepEqual(Object.keys(BORNES_REGLAGES_EDR), [
    "seuil_obsolescence_jours",
    "seuil_alerte_heures",
    "conservation_jours",
    "conservation_sans_lecture_jours",
    "max_cves_par_machine",
    "max_cves_total",
    "max_logiciels_par_machine",
  ]);
  assert.deepEqual(BORNES_REGLAGES_EDR.seuil_obsolescence_jours, { defaut: 7, min: 1, max: 90 });
  assert.deepEqual(BORNES_REGLAGES_EDR.seuil_alerte_heures, { defaut: 48, min: 6, max: 168 });
  assert.deepEqual(BORNES_REGLAGES_EDR.conservation_jours, { defaut: 30, min: 7, max: 365 });
  assert.deepEqual(BORNES_REGLAGES_EDR.max_cves_par_machine, { defaut: 10000, min: 2000, max: 50000 });
  assert.deepEqual(BORNES_REGLAGES_EDR.max_cves_total, { defaut: 200000, min: 10000, max: 1000000 });
  assert.deepEqual(BORNES_REGLAGES_EDR.max_logiciels_par_machine, { defaut: 10000, min: 2000, max: 50000 });
});

test("sansReglagesEdrInchanges : detecte actif, types_materiel_suivis_ids et seuils numeriques sans envoyer les inchanges", () => {
  const base = {
    actif: false,
    seuil_obsolescence_jours: 7,
    seuil_alerte_heures: 48,
    conservation_jours: 30,
    types_materiel_suivis_ids: [1, 2],
  };
  assert.deepEqual(
    sansReglagesEdrInchanges(base, { ...base, types_materiel_suivis_ids: [2, 1] }),
    {},
  );
  assert.deepEqual(
    sansReglagesEdrInchanges(base, { ...base, actif: true, types_materiel_suivis_ids: [1, 3] }),
    { actif: true, types_materiel_suivis_ids: [1, 3] },
  );
  assert.deepEqual(normaliserIdsTypesEdr([5, "2", -1, 0, 5]), [2, 5]);
});

test("typesMaterielAffichablesEdr : garde les actifs et les desactives deja coches", () => {
  const types = [
    { id: 1, nom: "Serveur", actif: true },
    { id: 2, nom: "Ancien type", actif: false },
    { id: 3, nom: "Ecran", actif: false },
    { id: 4, nom: "Ordinateur portable", actif: true },
  ];
  const visibles = typesMaterielAffichablesEdr(types, [2]);
  assert.deepEqual(visibles.map((x) => x.id), [2, 4, 1]);
});

test("champsImportEdr : source existante, nouvelle source, confirmation et empreinte", () => {
  assert.deepEqual(
    champsImportEdr({ source: "42", nom: "ignore", confirmer: false }),
    { source_id: "42", confirmer_disparitions: "false" },
  );
  assert.deepEqual(
    champsImportEdr({ source: NOUVELLE_SOURCE, nom: "  ZZ-TEST-SRC  ", confirmer: true }, "abc123"),
    { source_nom: "ZZ-TEST-SRC", confirmer_disparitions: "true", attendu: "abc123" },
  );
  assert.deepEqual(
    champsImportEdr({ source: NOUVELLE_SOURCE, nom: "   ", confirmer: false }),
    { confirmer_disparitions: "false" },
  );
});

test("peutValiderImportEdr : exige empreinte, source valide et confirmation si reduction", () => {
  const base = { empreinte: "sha256hex", confirmation_requise: false, source: { id: 1, nom: "ZZ-TEST-SRC" } };
  assert.equal(peutValiderImportEdr(null, { source: "1", nom: "", confirmer: false }), false);
  assert.equal(peutValiderImportEdr({ ...base, empreinte: null }, { source: "1", nom: "", confirmer: false }), false);
  assert.equal(peutValiderImportEdr(base, { source: "1", nom: "", confirmer: false }), true);
  assert.equal(
    peutValiderImportEdr({ ...base, source: { id: null, nom: "" } }, { source: NOUVELLE_SOURCE, nom: "", confirmer: false }),
    false,
  );
  assert.equal(
    peutValiderImportEdr({ ...base, source: { id: null, nom: "ZZ-TEST-NEW" } }, { source: NOUVELLE_SOURCE, nom: "ZZ-TEST-NEW", confirmer: false }),
    true,
  );
  assert.equal(
    peutValiderImportEdr({ ...base, confirmation_requise: true }, { source: "1", nom: "", confirmer: false }),
    false,
  );
  assert.equal(
    peutValiderImportEdr({ ...base, confirmation_requise: true }, { source: "1", nom: "", confirmer: true }),
    true,
  );
  assert.equal(
    peutValiderImportEdr(base, { source: "1", nom: "", confirmer: false }, { listeDesynchronisee: true }),
    false,
  );
  assert.equal(
    peutValiderImportEdr(base, { source: "1", nom: "", confirmer: false }, { listeDesynchronisee: false }),
    true,
  );
});

test("peutLancerApercuEdr : bloque l'apercu si fichier absent, occupe ou liste des sources non actualisee", () => {
  const fichier = { name: "modele.csv" };
  assert.equal(peutLancerApercuEdr(fichier), true);
  assert.equal(peutLancerApercuEdr(fichier, { occupe: false, listeDesynchronisee: false }), true);
  assert.equal(peutLancerApercuEdr(null, { occupe: false, listeDesynchronisee: false }), false);
  assert.equal(peutLancerApercuEdr(fichier, { occupe: true, listeDesynchronisee: false }), false);
  assert.equal(peutLancerApercuEdr(fichier, { occupe: false, listeDesynchronisee: true }), false);
});

test("conservationEdrReduite : compare a la valeur du serveur (pas au defaut) pour baisse, hausse ou egalite", () => {
  // Baisse par rapport au serveur (meme si > defaut 30)
  assert.equal(conservationEdrReduite({ conservation_jours: 60 }, { conservation_jours: 45 }), true);
  assert.equal(conservationEdrReduite({ conservation_jours: 30 }, { conservation_jours: 15 }), true);
  // Valeur identique
  assert.equal(conservationEdrReduite({ conservation_jours: 30 }, { conservation_jours: 30 }), false);
  // Hausse (meme si < defaut 30)
  assert.equal(conservationEdrReduite({ conservation_jours: 15 }, { conservation_jours: 20 }), false);
  assert.equal(conservationEdrReduite({ conservation_jours: 30 }, { conservation_jours: 60 }), false);
  // Valeurs absentes ou non numeriques
  assert.equal(conservationEdrReduite(null, { conservation_jours: 15 }), false);
  assert.equal(conservationEdrReduite({ conservation_jours: 30 }, null), false);
});

test("derniereLectureSources et estImportAncien : detection de fraicheur selon le seuil", () => {
  const sources = [
    { id: 1, derniere_lecture_le: "2026-12-20T06:00:00Z", nb_machines: 5, nb_disparues: 1, nb_cves: 10, nb_logiciels: 20 },
    { id: 2, derniere_lecture_le: "2026-12-25T10:00:00Z", nb_machines: 3, nb_disparues: 0, nb_cves: 4, nb_logiciels: 8 },
    { id: 3, derniere_lecture_le: null, nb_machines: 0, nb_disparues: 0, nb_cves: 0, nb_logiciels: 0 },
  ];
  assert.equal(derniereLectureSources(sources), "2026-12-25T10:00:00Z");
  assert.equal(derniereLectureSources([]), null);

  const maintenant = Date.parse("2026-12-26T12:00:00Z"); // 26h apres 2026-12-25T10:00:00Z
  assert.equal(estImportAncien("2026-12-25T10:00:00Z", 48, maintenant), false);
  assert.equal(estImportAncien("2026-12-25T10:00:00Z", 24, maintenant), true);
  assert.equal(estImportAncien(null, 48, maintenant), false);
  assert.equal(estImportAncien("date-invalide", 48, maintenant), false);

  assert.deepEqual(totauxSources(sources), { nb_machines: 8, nb_disparues: 1, nb_cves: 14, nb_logiciels: 28 });
});

test("sourcesAnciennes : signale toute source ancienne parmi plusieurs et ignore sans planter celles sans import", () => {
  const maintenant = Date.parse("2026-12-26T12:00:00Z");
  const sources = [
    { id: 1, nom: "ZZ-TEST-ANCIENNE-1", derniere_lecture_le: "2026-12-20T06:00:00Z" },
    { id: 2, nom: "ZZ-TEST-RECENTE", derniere_lecture_le: "2026-12-25T18:00:00Z" },
    { id: 3, nom: "ZZ-TEST-SANS-IMPORT", derniere_lecture_le: null },
    { id: 4, nom: "ZZ-TEST-ABSENT" },
    { id: 5, nom: "ZZ-TEST-ANCIENNE-2", derniere_lecture_le: "2026-12-22T00:00:00Z" },
    { id: 6, nom: "ZZ-TEST-INVALIDE", derniere_lecture_le: "date-invalide" },
    null,
  ];
  const anciennes = sourcesAnciennes(sources, 48, maintenant);
  assert.deepEqual(
    anciennes.map((s) => s.nom),
    ["ZZ-TEST-ANCIENNE-1", "ZZ-TEST-ANCIENNE-2"],
  );
  assert.deepEqual(sourcesAnciennes([], 48, maintenant), []);
  assert.deepEqual(sourcesAnciennes(null, 48, maintenant), []);
  assert.deepEqual(sourcesAnciennes(sources, 0, maintenant), []);
});

test("executerAvecRechargementSources : conserve le succes de l'import ou de la suppression si le rechargement echoue", async () => {
  const errListe = new Error("reseau indisponible");
  const resImport = await executerAvecRechargementSources(
    async () => ({ source: { id: 1, nom: "ZZ-TEST-SRC" }, compte: { lues: 2 } }),
    async () => { throw errListe; },
  );
  assert.equal(resImport.resultat.source.nom, "ZZ-TEST-SRC");
  assert.equal(resImport.erreurRechargement, errListe);

  const resSupp = await executerAvecRechargementSources(
    async () => ({ supprime: true }),
    async () => { throw errListe; },
  );
  assert.deepEqual(resSupp.resultat, { supprime: true });
  assert.equal(resSupp.erreurRechargement, errListe);

  let rechargeAppele = false;
  await assert.rejects(
    () => executerAvecRechargementSources(
      async () => { throw new Error("echec import"); },
      async () => { rechargeAppele = true; },
    ),
    /echec import/,
  );
  assert.equal(rechargeAppele, false);
});

test("sansReglagesEdrInchanges : n'envoie que les champs reellement modifies par rapport au chargement", () => {
  // Seul le seuil d'alerte modifie -> conservation_jours absent du corps du PUT.
  assert.deepEqual(
    sansReglagesEdrInchanges(
      { seuil_alerte_heures: 48, conservation_jours: 30 },
      { seuil_alerte_heures: 72, conservation_jours: 30 },
    ),
    { seuil_alerte_heures: 72 },
  );
  assert.deepEqual(
    sansReglagesEdrInchanges(
      { seuil_alerte_heures: 48, conservation_jours: 30 },
      { seuil_alerte_heures: 48, conservation_jours: 45 },
    ),
    { conservation_jours: 45 },
  );
  assert.deepEqual(
    sansReglagesEdrInchanges(
      { seuil_alerte_heures: 48, conservation_jours: 30 },
      { seuil_alerte_heures: 48, conservation_jours: 30 },
    ),
    {},
  );
});

test("enregistrerReglagesEdr : baisse concurrente (30 -> 90 serveur, saisie 45) demande confirmation avec valeur serveur", async () => {
  const confirmations = [];
  const appelsPut = [];
  const resAnnule = await enregistrerReglagesEdr({
    enregistre: { seuil_alerte_heures: 48, conservation_jours: 30 },
    saisie: { seuil_alerte_heures: 48, conservation_jours: 45 },
    lireServeur: async () => ({ seuil_alerte_heures: 48, conservation_jours: 90 }),
    confirmerBaisse: async (info) => {
      confirmations.push(info);
      return false;
    },
    envoyer: async (corps) => {
      appelsPut.push(corps);
      return corps;
    },
  });
  assert.equal(resAnnule.enregistre, false);
  assert.equal(resAnnule.annule, true);
  assert.equal(appelsPut.length, 0);
  assert.equal(confirmations.length, 1);
  assert.equal(confirmations[0].avant, 90);
  assert.equal(confirmations[0].apres, 45);
  assert.equal(confirmations[0].changeEntreTemps, true);
  assert.ok(confirmations[0].message.includes("45"));
  assert.ok(confirmations[0].message.includes("La durée actuelle est de 90 jours."));

  // Equivalent EN et confirmation acceptee -> PUT avec conservation_jours seul.
  definirLangue("en");
  const confirmationsEn = [];
  const resOk = await enregistrerReglagesEdr({
    enregistre: { seuil_alerte_heures: 48, conservation_jours: 30 },
    saisie: { seuil_alerte_heures: 48, conservation_jours: 45 },
    lireServeur: async () => ({ seuil_alerte_heures: 48, conservation_jours: 90 }),
    confirmerBaisse: async (info) => {
      confirmationsEn.push(info);
      return true;
    },
    envoyer: async (corps) => {
      appelsPut.push(corps);
      return { seuil_alerte_heures: 48, ...corps };
    },
  });
  assert.equal(resOk.enregistre, true);
  assert.equal(confirmationsEn.length, 1);
  assert.ok(confirmationsEn[0].message.includes("The current duration is 90 days."));
  assert.deepEqual(appelsPut, [{ conservation_jours: 45, conservation_jours_actuelle: 90 }]);
});

test("enregistrerReglagesEdr : baisse sans changement concurrent ne repete pas la valeur serveur", async () => {
  const confirmations = [];
  await enregistrerReglagesEdr({
    enregistre: { seuil_alerte_heures: 48, conservation_jours: 60 },
    saisie: { seuil_alerte_heures: 48, conservation_jours: 45 },
    lireServeur: async () => ({ seuil_alerte_heures: 48, conservation_jours: 60 }),
    confirmerBaisse: async (info) => {
      confirmations.push(info);
      return false;
    },
    envoyer: async () => { throw new Error("ne doit pas envoyer"); },
  });
  assert.equal(confirmations.length, 1);
  assert.equal(confirmations[0].changeEntreTemps, false);
  assert.equal(confirmations[0].message.includes("durée actuelle"), false);
});

test("enregistrerReglagesEdr C1+C3 : 409 sous verrou (30->90 puis 90->120 avant clic) reprend avec conservation_jours_actuelle et annulation renvoie maj", async () => {
  const err409 = () => {
    const e = new Error(JSON.stringify({
      detail: "La durée de conservation a changé ou nécessite une confirmation : rechargez et confirmez la baisse",
      code: "baisse_conservation_confirmation_requise",
    }));
    e.status = 409;
    return e;
  };
  let valeurServeur = 90;
  const messages = [];
  const envoyes = [];
  const res = await enregistrerReglagesEdr({
    enregistre: { seuil_alerte_heures: 48, conservation_jours: 30 },
    saisie: { seuil_alerte_heures: 48, conservation_jours: 45 },
    lireServeur: async () => ({ seuil_alerte_heures: 72, conservation_jours: valeurServeur }),
    confirmerBaisse: async ({ avant, message }) => {
      messages.push({ avant, message });
      if (avant === 90) valeurServeur = 120;
      return true;
    },
    envoyer: async (corps) => {
      envoyes.push(corps);
      if (corps.conservation_jours < valeurServeur && corps.conservation_jours_actuelle !== valeurServeur) {
        throw err409();
      }
      valeurServeur = corps.conservation_jours;
      return { seuil_alerte_heures: 72, conservation_jours: valeurServeur };
    },
  });
  assert.equal(res.enregistre, true);
  assert.deepEqual(messages.map((m) => m.avant), [90, 120]);
  assert.match(messages[0].message, /90/);
  assert.match(messages[1].message, /120/);
  assert.deepEqual(envoyes, [
    { conservation_jours: 45, conservation_jours_actuelle: 90 },
    { conservation_jours: 45, conservation_jours_actuelle: 120 },
  ]);

  // Annuler renvoie maj frais pour rafraichir les champs non saisis.
  const resAnnule = await enregistrerReglagesEdr({
    enregistre: { seuil_alerte_heures: 48, conservation_jours: 30 },
    saisie: { seuil_alerte_heures: 48, conservation_jours: 45 },
    lireServeur: async () => ({ seuil_alerte_heures: 72, conservation_jours: 90 }),
    confirmerBaisse: async () => false,
    envoyer: async () => { throw err409(); },
  });
  assert.equal(resAnnule.annule, true);
  assert.equal(resAnnule.maj.seuil_alerte_heures, 72);
});

test("enregistrerReglagesEdr : seul seuil_alerte_heures modifie -> pas de relecture et conservation_jours absent du PUT", async () => {
  let relectures = 0;
  let confirmations = 0;
  const appelsPut = [];
  const res = await enregistrerReglagesEdr({
    enregistre: { seuil_alerte_heures: 48, conservation_jours: 30 },
    saisie: { seuil_alerte_heures: 72, conservation_jours: 30 },
    lireServeur: async () => {
      relectures += 1;
      return { seuil_alerte_heures: 48, conservation_jours: 90 };
    },
    confirmerBaisse: async () => {
      confirmations += 1;
      return true;
    },
    envoyer: async (corps) => {
      appelsPut.push(corps);
      return { seuil_alerte_heures: 72, conservation_jours: 90 };
    },
  });
  assert.equal(res.enregistre, true);
  assert.equal(relectures, 0);
  assert.equal(confirmations, 0);
  assert.deepEqual(appelsPut, [{ seuil_alerte_heures: 72 }]);
  assert.equal("conservation_jours" in appelsPut[0], false);
});

test("enregistrerReglagesEdr : echec de relecture GET /edr/reglages -> aucun PUT, erreur propagee", async () => {
  let appelsPut = 0;
  await assert.rejects(
    () => enregistrerReglagesEdr({
      enregistre: { seuil_alerte_heures: 48, conservation_jours: 30 },
      saisie: { seuil_alerte_heures: 48, conservation_jours: 45 },
      lireServeur: async () => { throw new Error("reseau indisponible"); },
      confirmerBaisse: async () => true,
      envoyer: async () => {
        appelsPut += 1;
        return {};
      },
    }),
    /reseau indisponible/,
  );
  assert.equal(appelsPut, 0);
});

test("avecVerrouSynchrone : deux appels immediats ne declenchent qu'un seul envoi puis le verrou se libere", async () => {
  const verrou = { current: false };
  let appels = 0;
  let liberer;
  const attente = new Promise((resolve) => { liberer = resolve; });

  const p1 = avecVerrouSynchrone(verrou, async () => {
    appels += 1;
    await attente;
    return "ok-1";
  });
  const p2 = avecVerrouSynchrone(verrou, async () => {
    appels += 1;
    return "ok-2";
  });

  const r2 = await p2;
  assert.equal(r2.execute, false);
  assert.equal(appels, 1);

  liberer();
  const r1 = await p1;
  assert.equal(r1.execute, true);
  assert.equal(r1.resultat, "ok-1");
  assert.equal(verrou.current, false);

  // En cas d'erreur, le verrou est aussi libere.
  await assert.rejects(
    () => avecVerrouSynchrone(verrou, async () => { throw new Error("boom"); }),
    /boom/,
  );
  assert.equal(verrou.current, false);

  const r3 = await avecVerrouSynchrone(verrou, async () => {
    appels += 1;
    return "ok-3";
  });
  assert.equal(r3.execute, true);
  assert.equal(r3.resultat, "ok-3");
  assert.equal(appels, 2);
});

test("SourceEdr.jsx et ImportEdr.jsx : separation Parametrage/Import, chargement protege, saisie preservee et garde informatique", () => {
  const source = readFileSync(join(ici, "pages/SourceEdr.jsx"), "utf-8");
  const importEdr = readFileSync(join(ici, "components/edr/ImportEdr.jsx"), "utf-8");
  const importPage = readFileSync(join(ici, "pages/Import.jsx"), "utf-8");
  const changementsEdr = readFileSync(join(ici, "pages/ChangementsEdr.jsx"), "utf-8");
  const synchro = readFileSync(join(ici, "components/edr/SynchroApiEdr.jsx"), "utf-8");
  const importCsv = readFileSync(join(ici, "components/edr/ImportCsvEdr.jsx"), "utf-8");
  const tableSources = readFileSync(join(ici, "components/edr/TableSourcesEdr.jsx"), "utf-8");

  assert.match(source, /user\?\.role === "informatique"/);
  assert.match(source, /if \(!autorise\) return null;/);
  assert.match(source, /<Loading/);
  assert.match(source, /<MessageErreur/);
  assert.match(source, /if \(!charge\) return;/);
  assert.match(source, /executerAvecRechargementSources/);
  assert.match(source, /errRechargementSources/);
  assert.match(source, /enregistrerReglagesEdr/);
  assert.match(source, /avecVerrouSynchrone/);
  assert.match(source, /verrouReglagesRef/);
  assert.match(source, /option value="api"/);
  assert.match(source, /<TableSourcesEdr\b/);
  assert.match(source, /useSuivreLienParametrage/);
  assert.match(source, /\/import\?source=edr/);
  assert.match(source, /\/edr\/api\/tester/);
  assert.doesNotMatch(source, /<SynchroApiEdr\b/, "la synchronisation part sur Import");
  assert.doesNotMatch(source, /<ImportCsvEdr\b/, "l'import CSV part sur Import");
  assert.doesNotMatch(source, /\/edr\/api\/synchroniser/, "aucun lancement de synchro depuis le Parametrage");

  // ImportEdr.jsx : garde informatique, chargement protege + reessayer, mode enregistre via etatImportEdr, lecture seule sur les sources.
  // Pleine largeur (k-pile, pas la grille 2 colonnes k-cartes-parametres).
  assert.match(importEdr, /user\?\.role === "informatique"/);
  assert.match(importEdr, /if \(!autorise\) return null;/);
  assert.match(importEdr, /<Loading/);
  assert.match(importEdr, /<MessageErreur/);
  assert.match(importEdr, /reessayer/);
  assert.match(importEdr, /etatImportEdr/);
  assert.match(importEdr, /<SynchroApiEdr\b/);
  assert.match(importEdr, /<ImportCsvEdr\b/);
  assert.match(importEdr, /<TableSourcesEdr\b/);
  assert.match(importEdr, /className="k-pile"/);
  assert.doesNotMatch(importEdr, /k-cartes-parametres/, "cartes synchro et CSV en pleine largeur sur Import > EDR");
  assert.doesNotMatch(importEdr, /onSupprimerSource/, "lecture seule sur Import");

  // Import.jsx : onglets Reprise de donnees et EDR (?source=edr), espacement k-panneau-corps sous les onglets.
  assert.match(importPage, /<Onglets\b/);
  assert.match(importPage, /<ImportEdr\b/);
  assert.match(importPage, /source/);
  assert.match(importPage, /className="k-panneau-corps"/);

  // SourceEdr.jsx (Parametrage) : sondage /edr/api/etat quand en_cours, mention synchro en cours et badges serveur.
  assert.match(source, /sonderEtatApiEdr/);
  assert.match(source, /doitDemarrerSondageApi/);
  assert.match(source, /api_sync_en_cours/);
  assert.match(source, /k-edr-api-config-ligne/);
  assert.match(source, /carte_api_aide/);

  // ChangementsEdr.jsx : etat vide -> Import EDR ; desactivee et aucun type -> Parametrage.
  assert.match(changementsEdr, /\/import\?source=edr/);
  assert.match(changementsEdr, /\/parametres\?theme=jetons&onglet=integrations#source-edr/);

  // Controles deplaces dans les composants extraits (aucun retire ni affaibli).
  assert.match(importCsv, /avecVerrouSynchrone/);
  assert.match(importCsv, /verrouImportRef/);
  assert.match(importCsv, /peutLancerApercuEdr/);
  assert.match(importCsv, /peutValiderImportEdr/);
  assert.match(importCsv, /executerAvecRechargementSources/);

  assert.match(synchro, /avecVerrouSynchrone/);
  assert.match(synchro, /verrouApiRef/);
  assert.match(synchro, /sonderEtatApiEdr/);
  assert.match(synchro, /corpsSynchroApiEdr/);
  assert.match(synchro, /peutTesterOuSynchroniserApi/);
  assert.match(synchro, /doitDemarrerSondageApi/);
  assert.match(synchro, /edr-bilan-ou/);
  assert.match(synchro, /api_config_manquante/);
  assert.match(synchro, /api_config_inactif_ou_url/);
  assert.doesNotMatch(synchro, /k-edr-api-config/, "badges hote/identifiants uniquement sur Parametrage");
  assert.doesNotMatch(synchro, /carte_api_aide/, "phrase d'aide serveur uniquement sur Parametrage");

  assert.match(tableSources, /sourcesDuModeEdr/);
  assert.match(tableSources, /totauxSources/);
  assert.match(tableSources, /derniereLectureSources/);
  assert.match(tableSources, /errRechargementSources/);
  assert.match(tableSources, /onSupprimerSource/);

  for (const [nom, contenu] of [
    ["SourceEdr.jsx", source],
    ["ImportEdr.jsx", importEdr],
    ["SynchroApiEdr.jsx", synchro],
    ["ImportCsvEdr.jsx", importCsv],
    ["TableSourcesEdr.jsx", tableSources],
  ]) {
    assert.doesNotMatch(contenu, /type="password"/, `aucun champ de saisie de secret en mode API (${nom})`);
    assert.doesNotMatch(contenu, /mode_libelle|note_reglages_api/, `aucune cle retiree (${nom})`);
  }
});

test("E4b : validation reglages mode API (bornes, url_api HTTPS, lire_cves, lire_logiciels) et diff sans inchanges", () => {
  assert.deepEqual(CHAMPS_REGLAGES_API, ["frequence_heures", "delai_nouvel_essai_minutes", "duree_max_minutes"]);
  assert.deepEqual(BORNES_REGLAGES_API_EDR.frequence_heures, { defaut: 6, min: 1, max: 24 });
  assert.deepEqual(BORNES_REGLAGES_API_EDR.delai_nouvel_essai_minutes, { defaut: 60, min: 15, max: 360 });
  assert.deepEqual(BORNES_REGLAGES_API_EDR.duree_max_minutes, { defaut: 5, min: 1, max: 15 });

  const ok = validerReglagesEdr({
    actif: true,
    mode: "api",
    url_api: "https://api-edr.exemple.test",
    frequence_heures: "6",
    delai_nouvel_essai_minutes: "60",
    duree_max_minutes: "5",
    lire_cves: false,
    lire_logiciels: true,
    seuil_obsolescence_jours: "7",
    seuil_alerte_heures: "48",
    conservation_jours: "30",
    conservation_sans_lecture_jours: "30",
    max_cves_par_machine: "10000",
    max_cves_total: "200000",
    max_logiciels_par_machine: "10000",
    types_materiel_suivis_ids: [1],
  });
  assert.equal(ok.valide, true);
  assert.equal(ok.valeurs.mode, "api");
  assert.equal(ok.valeurs.url_api, "https://api-edr.exemple.test");
  assert.equal(ok.valeurs.frequence_heures, 6);
  assert.equal(ok.valeurs.delai_nouvel_essai_minutes, 60);
  assert.equal(ok.valeurs.duree_max_minutes, 5);
  assert.equal(ok.valeurs.lire_cves, false);
  assert.equal(ok.valeurs.lire_logiciels, true);
  assert.equal(ok.valeurs.max_cves_par_machine, 10000);
  assert.equal(ok.valeurs.max_cves_total, 200000);
  assert.equal(ok.valeurs.max_logiciels_par_machine, 10000);

  const ko = validerReglagesEdr({
    actif: true,
    mode: "api",
    url_api: "http://api-edr.exemple.test",
    frequence_heures: "0",
    delai_nouvel_essai_minutes: "5",
    duree_max_minutes: "20",
    lire_cves: true,
    lire_logiciels: true,
    seuil_obsolescence_jours: "7",
    seuil_alerte_heures: "48",
    conservation_jours: "30",
    max_cves_par_machine: "10000",
    max_cves_total: "200000",
    max_logiciels_par_machine: "10000",
    types_materiel_suivis_ids: [],
  });
  assert.equal(ko.valide, false);
  assert.ok(ko.erreurs.url_api);
  assert.ok(ko.erreurs.frequence_heures);
  assert.ok(ko.erreurs.delai_nouvel_essai_minutes);
  assert.ok(ko.erreurs.duree_max_minutes);

  assert.deepEqual(
    sansReglagesEdrInchanges(ok.valeurs, { ...ok.valeurs, lire_cves: true, frequence_heures: 12 }),
    { lire_cves: true, frequence_heures: 12 },
  );
});

test("E4b critere 1 : sans identifiants ou hote autorise, les variables manquantes sont nommees et tester/synchroniser est impossible", () => {
  const reglages = { actif: true, mode: "api", url_api: "https://api-edr.exemple.test" };
  const sansSecrets = {
    en_cours: false,
    url_configuree: true,
    hote_autorise_configure: true,
    secrets_configures: false,
  };
  assert.deepEqual(variablesEnvManquantesEdr(sansSecrets), [
    "KIKAN_EDR_CLIENT_ID",
    "KIKAN_EDR_CLIENT_SECRET",
    "KIKAN_EDR_ACCOUNT_ID",
  ]);
  assert.equal(peutTesterOuSynchroniserApi(reglages, sansSecrets), false);

  const sansHote = { ...sansSecrets, hote_autorise_configure: false, secrets_configures: true };
  assert.deepEqual(variablesEnvManquantesEdr(sansHote), ["KIKAN_EDR_HOTE_AUTORISE"]);
  assert.equal(peutTesterOuSynchroniserApi(reglages, sansHote), false);

  const complet = { ...sansSecrets, secrets_configures: true };
  assert.deepEqual(variablesEnvManquantesEdr(complet), []);
  assert.equal(peutTesterOuSynchroniserApi(reglages, complet), true);
  assert.equal(peutTesterOuSynchroniserApi(reglages, complet, { modifie: true }), false);
  assert.equal(peutTesterOuSynchroniserApi(reglages, { ...complet, en_cours: true }), false);
});

test("E4b critere 2 : sondage /api/etat jusqu'a en_cours=false et arret propre sur AbortSignal", async () => {
  const etats = [
    { en_cours: true, dernier_statut: null },
    { en_cours: true, dernier_statut: null },
    { en_cours: false, dernier_statut: "ok", compte: { lues: 4 } },
  ];
  const recus = [];
  let fini = null;
  const ctrl = new AbortController();
  await sonderEtatApiEdr({
    lireEtat: async () => etats.shift(),
    onEtat: (e) => recus.push(e),
    onTermine: (e) => { fini = e; },
    intervalleMs: 5,
    signal: ctrl.signal,
  });
  assert.equal(recus.length, 3);
  assert.equal(fini?.dernier_statut, "ok");

  // Arret propre si on quitte la page
  const ctrlStop = new AbortController();
  let appels = 0;
  let termineApresAbort = false;
  await sonderEtatApiEdr({
    lireEtat: async () => {
      appels += 1;
      if (appels === 1) ctrlStop.abort();
      return { en_cours: true };
    },
    onEtat: () => {},
    onTermine: () => { termineApresAbort = true; },
    intervalleMs: 5,
    signal: ctrlStop.signal,
  });
  assert.equal(appels, 1);
  assert.equal(termineApresAbort, false);
});

test("E4b critere 3 et erreurs HTTP : messages clairs 409/422/429/503 et alertes reduction (dont double chute)", () => {
  for (const status of [409, 422, 429, 503]) {
    const err = Object.assign(new Error(JSON.stringify({ detail: "detail" })), { status });
    const msg = messageErreurActionApiEdr(err, "synchroniser");
    assert.ok(msg && msg.length > 10, `status ${status}`);
  }
  const msgDouble = messageAlerteReductionApi({ code: "cves_et_logiciels_vides", disparues: 61, actives: 61 });
  assert.match(msgDouble, /CVE/i);
  assert.match(msgDouble, /logiciels/i);
  assert.match(msgDouble, /61/);
});

test("E4b point 1 : badges de compte API masques en erreur, CVE et logiciels avec Non lue si besoin", () => {
  const compte = { lues: 14, nouvelles: 0, mises_a_jour: 14, disparues: 0, cves: 0, logiciels: 0 };
  assert.equal(afficherBadgesCompteApi({ dernier_statut: "ok", compte }), true);
  assert.equal(afficherBadgesCompteApi({ dernier_statut: "a_confirmer", compte }), true);
  assert.equal(afficherBadgesCompteApi({ dernier_statut: "erreur", compte }), false);
  assert.equal(afficherBadgesCompteApi({ dernier_statut: "ok", compte: null }), false);
  assert.equal(afficherBadgesCompteApi(null), false);

  assert.equal(libelleBadgePartieEdr("cves", "lue", 0), "0 CVE");
  assert.equal(libelleBadgePartieEdr("logiciels", "lue", 0), "0 logiciel");
  assert.equal(libelleBadgePartieEdr("cves", "non_lue", 0), "CVE : Non lue");
  assert.equal(libelleBadgePartieEdr("logiciels", "non_lue", 0), "Logiciels : Non lue");

  definirLangue("en");
  assert.equal(libelleBadgePartieEdr("cves", "non_lue", 0), "CVEs: Not read");
  assert.equal(libelleBadgePartieEdr("logiciels", "non_lue", 0), "Software: Not read");
});

test("E4b point 2 : sourcesDuModeEdr isole le mode enregistre pour les totaux, derniere lecture et alerte ancien", () => {
  const maintenant = Date.parse("2026-12-30T12:00:00Z");
  const sources = [
    { id: 1, nom: "ZZ-TEST-CSV", mode: "csv", derniere_lecture_le: "2026-12-20T10:00:00Z", nb_machines: 10, nb_disparues: 1, nb_cves: 5, nb_logiciels: 8 },
    { id: 2, nom: "ZZ-TEST-API", mode: "api", derniere_lecture_le: "2026-12-30T10:00:00Z", nb_machines: 14, nb_disparues: 0, nb_cves: 19, nb_logiciels: 42 },
  ];
  const apiSeules = sourcesDuModeEdr(sources, "api");
  assert.deepEqual(apiSeules.map((s) => s.id), [2]);
  assert.deepEqual(totauxSources(apiSeules), { nb_machines: 14, nb_disparues: 0, nb_cves: 19, nb_logiciels: 42 });
  assert.equal(derniereLectureSources(apiSeules), "2026-12-30T10:00:00Z");
  assert.deepEqual(sourcesAnciennes(apiSeules, 48, maintenant), []);

  const csvSeules = sourcesDuModeEdr(sources, "csv");
  assert.deepEqual(csvSeules.map((s) => s.id), [1]);
  assert.deepEqual(sourcesAnciennes(csvSeules, 48, maintenant).map((s) => s.nom), ["ZZ-TEST-CSV"]);
});

test("E4b points 3 et 7 : messageFinSynchroApi detecte rien enregistre et evite les doublons erreur/a_confirmer", () => {
  // Meme dernier_essai_le (ou null -> null) : rien n'a ete enregistre, meme si ancien statut etait ok.
  const rien = messageFinSynchroApi(
    { dernier_statut: "ok", dernier_essai_le: "2026-12-30T10:00:00Z" },
    "2026-12-30T10:00:00Z",
  );
  assert.equal(rien?.type, "erreur");
  assert.equal(rien?.texte, "La synchronisation n'a rien enregistré : relancez-la.");

  const rienNull = messageFinSynchroApi({ dernier_statut: null, dernier_essai_le: null }, null);
  assert.equal(rienNull?.type, "erreur");

  // Nouvel essai ok : message de succes.
  const ok = messageFinSynchroApi(
    { dernier_statut: "ok", dernier_essai_le: "2026-12-30T10:05:00Z" },
    "2026-12-30T10:00:00Z",
  );
  assert.equal(ok?.type, "ok");
  assert.match(ok?.texte, /terminée/i);

  // Nouvel essai a_confirmer ou erreur : aucun message en double (l'encadre d'etat suffit).
  assert.equal(
    messageFinSynchroApi(
      { dernier_statut: "a_confirmer", dernier_essai_le: "2026-12-30T10:05:00Z" },
      "2026-12-30T10:00:00Z",
    ),
    null,
  );
  assert.equal(
    messageFinSynchroApi(
      { dernier_statut: "erreur", dernier_motif: "delai depasse", dernier_essai_le: "2026-12-30T10:05:00Z" },
      "2026-12-30T10:00:00Z",
    ),
    null,
  );
});

test("E4b point 4 : sonderEtatApiEdr tolere 5 erreurs consecutives puis echoue a la 6e", async () => {
  // 5 erreurs de suite puis succes -> pas d'echec
  let tentative = 0;
  let erreurRecue = null;
  let fini = null;
  await sonderEtatApiEdr({
    lireEtat: async () => {
      tentative += 1;
      if (tentative <= 5) throw new Error(`coupure ${tentative}`);
      return { en_cours: false, dernier_statut: "ok" };
    },
    onTermine: (e) => { fini = e; },
    onErreur: (e) => { erreurRecue = e; },
    intervalleMs: 1,
  });
  assert.equal(erreurRecue, null);
  assert.equal(fini?.dernier_statut, "ok");
  assert.equal(tentative, 6);

  // 6 erreurs de suite -> onErreur appele apres 5 erreurs tolerees
  let nbAppels = 0;
  let errFinale = null;
  let finiKo = false;
  await sonderEtatApiEdr({
    lireEtat: async () => {
      nbAppels += 1;
      throw new Error(`panne ${nbAppels}`);
    },
    onTermine: () => { finiKo = true; },
    onErreur: (e) => { errFinale = e; },
    intervalleMs: 1,
  });
  assert.equal(nbAppels, 6);
  assert.equal(finiKo, false);
  assert.match(errFinale?.message || "", /panne 6/);
});

test("E4b point 5 : doitDemarrerSondageApi demarre apres 409 ou si etatApi.en_cours est vrai", () => {
  assert.equal(doitDemarrerSondageApi({ erreur: { status: 409 } }), true);
  assert.equal(doitDemarrerSondageApi({ erreur: { status: 503 } }), false);
  assert.equal(doitDemarrerSondageApi({ etatApi: { en_cours: true } }), true);
  assert.equal(doitDemarrerSondageApi({ etatApi: { en_cours: false } }), false);
  assert.equal(doitDemarrerSondageApi({}), false);
});

test("Lot A point 1 : corpsSynchroApiEdr joint code, disparues et actives de l'alerte vue lors d'une confirmation", () => {
  assert.deepEqual(corpsSynchroApiEdr(false), { confirmer_disparitions: false });
  assert.deepEqual(
    corpsSynchroApiEdr(true, { code: "cves_vides", disparues: 6, actives: 6 }),
    {
      confirmer_disparitions: true,
      alerte_confirmee: { code: "cves_vides", disparues: 6, actives: 6 },
    },
  );
  assert.equal(corpsSynchroApiEdr(true, null), null);
  assert.equal(corpsSynchroApiEdr(true, { code: "cves_vides", disparues: -1, actives: 6 }), null);
});

test("Lot A point 1b : corpsSynchroApiEdr transmet parties_vides et messageAlerteReductionApi les nomme", () => {
  assert.deepEqual(
    corpsSynchroApiEdr(true, {
      code: "chute_importante",
      disparues: 4,
      actives: 6,
      parties_vides: ["cves"],
    }),
    {
      confirmer_disparitions: true,
      alerte_confirmee: { code: "chute_importante", disparues: 4, actives: 6, parties_vides: ["cves"] },
    },
  );
  assert.deepEqual(
    corpsSynchroApiEdr(true, {
      code: "chute_importante",
      disparues: 4,
      actives: 6,
      parties_vides: ["cves", "logiciels"],
    }),
    {
      confirmer_disparitions: true,
      alerte_confirmee: { code: "chute_importante", disparues: 4, actives: 6, parties_vides: ["cves", "logiciels"] },
    },
  );
  assert.deepEqual(
    corpsSynchroApiEdr(true, {
      code: "chute_importante",
      disparues: 4,
      actives: 6,
      parties_vides: [],
    }),
    {
      confirmer_disparitions: true,
      alerte_confirmee: { code: "chute_importante", disparues: 4, actives: 6 },
    },
  );

  const msgCves = messageAlerteReductionApi({
    code: "chute_importante",
    disparues: 4,
    actives: 6,
    parties_vides: ["cves"],
  });
  assert.match(msgCves, /4 sur 6/);
  assert.match(msgCves, /CVE/);

  const msgLogs = messageAlerteReductionApi({
    code: "chute_importante",
    disparues: 4,
    actives: 6,
    parties_vides: ["logiciels"],
  });
  assert.match(msgLogs, /4 sur 6/);
  assert.match(msgLogs, /logiciels/);

  const msgDeux = messageAlerteReductionApi({
    code: "chute_importante",
    disparues: 4,
    actives: 6,
    parties_vides: ["cves", "logiciels"],
  });
  assert.match(msgDeux, /4 sur 6/);
  assert.match(msgDeux, /CVE/);
  assert.match(msgDeux, /logiciels/);
});

test("Lot A point 3 : actives obligatoire dans corpsSynchroApiEdr et distinction des deux 409", () => {
  assert.deepEqual(
    corpsSynchroApiEdr(true, { code: "chute_importante", disparues: 4, actives: 6 }),
    {
      confirmer_disparitions: true,
      alerte_confirmee: { code: "chute_importante", disparues: 4, actives: 6 },
    },
  );
  assert.equal(corpsSynchroApiEdr(true, { code: "chute_importante", disparues: 4 }), null);
  assert.equal(corpsSynchroApiEdr(true, { code: "chute_importante", disparues: 4, actives: -1 }), null);

  const errEnCours = { status: 409, code: "edr_api_synchro_en_cours", message: "Une synchronisation API EDR est déjà en cours" };
  const errAlerte = { status: 409, code: "edr_api_alerte_changee", message: "L'alerte a changé. Relisez-la avant de confirmer." };
  assert.notEqual(
    messageErreurActionApiEdr(errEnCours, "synchroniser"),
    messageErreurActionApiEdr(errAlerte, "synchroniser"),
  );
  assert.match(messageErreurActionApiEdr(errAlerte, "synchroniser"), /alerte a changé/i);
  assert.equal(doitDemarrerSondageApi({ erreur: errEnCours }), true);
  assert.equal(doitDemarrerSondageApi({ erreur: errAlerte }), false);
});


test("Lot A point 2 : etatPartieCompteApi utilise l'etat de la lecture refusee en a_confirmer (Non lue, pas 0 CVE)", () => {
  const etatRefusee = {
    dernier_statut: "a_confirmer",
    etat_cves: "lue",
    etat_logiciels: "lue",
    etat_cves_recue: "non_lue",
    etat_logiciels_recue: "lue",
    compte: { lues: 6, nouvelles: 0, mises_a_jour: 6, disparues: 0, cves: 0, logiciels: 0 },
  };
  assert.equal(etatPartieCompteApi(etatRefusee, "cves"), "non_lue");
  assert.equal(etatPartieCompteApi(etatRefusee, "logiciels"), "lue");
  assert.equal(libelleBadgePartieEdr("cves", etatPartieCompteApi(etatRefusee, "cves"), etatRefusee.compte.cves), "CVE : Non lue");
  assert.equal(libelleBadgePartieEdr("logiciels", etatPartieCompteApi(etatRefusee, "logiciels"), etatRefusee.compte.logiciels), "0 logiciel");

  definirLangue("en");
  assert.equal(libelleBadgePartieEdr("cves", etatPartieCompteApi(etatRefusee, "cves"), etatRefusee.compte.cves), "CVEs: Not read");

  // Hors a_confirmer : etat de la copie conservee
  assert.equal(etatPartieCompteApi({ dernier_statut: "ok", etat_cves: "lue", etat_cves_recue: "non_lue" }, "cves"), "lue");
});

test("modele-source-edr.csv : BOM UTF-8, separateur point-virgule, donnees fictives ZZ-TEST uniquement", () => {
  const raw = readFileSync(join(ici, "../public/modele-source-edr.csv"));
  assert.equal(raw[0], 0xef);
  assert.equal(raw[1], 0xbb);
  assert.equal(raw[2], 0xbf);
  const texte = raw.subarray(3).toString("utf-8");
  const lignes = texte.trim().split(/\r?\n/);
  assert.ok(lignes.length >= 2);
  assert.ok(lignes[0].includes("id_edr;nom_hote;"));
  assert.ok(lignes[1].includes("ZZ-TEST-"));
});

test("conservation sans lecture : memes bornes que le serveur, hors bornes refusee", () => {
  assert.deepEqual(BORNES_REGLAGES_EDR.conservation_sans_lecture_jours, { defaut: 30, min: 7, max: 365 });
  assert.ok(validerReglagesEdr({ conservation_sans_lecture_jours: "6" }).erreurs.conservation_sans_lecture_jours);
  assert.equal(validerReglagesEdr({ conservation_sans_lecture_jours: "90" }).valeurs.conservation_sans_lecture_jours, 90);
});

test("enregistrerReglagesEdr : deux baisses confirmees ensemble et envoyees avec les valeurs actuelles", async () => {
  const serveur = { conservation_jours: 30, conservation_sans_lecture_jours: 90 };
  const confirmations = [];
  let envoye;
  const res = await enregistrerReglagesEdr({
    enregistre: serveur,
    saisie: { conservation_jours: 15, conservation_sans_lecture_jours: 45 },
    lireServeur: async () => serveur,
    confirmerBaisse: async (info) => {
      confirmations.push(info.message);
      return true;
    },
    envoyer: async (corps) => {
      envoye = corps;
      return corps;
    },
  });
  assert.equal(res.enregistre, true);
  assert.equal(confirmations.length, 1);
  assert.ok(confirmations[0].includes("15") && confirmations[0].includes("45"));
  assert.deepEqual(envoye, {
    conservation_jours: 15,
    conservation_jours_actuelle: 30,
    conservation_sans_lecture_jours: 45,
    conservation_sans_lecture_jours_actuelle: 90,
  });
});

test("Etape 6 (C28) : normalisation cle OU (DN, virgule echappee, chemin) et validation correspondance_ou", () => {
  assert.equal(
    normaliserCleOuEdr("OU=Portables, OU=Postes, DC=exemple, DC=test"),
    "dn:ou=portables,ou=postes,dc=exemple,dc=test",
  );
  assert.equal(
    normaliserCleOuEdr("CN=POSTE-1, OU=Postes, DC=exemple, DC=test"),
    "dn:cn=poste-1,ou=postes,dc=exemple,dc=test",
  );
  assert.equal(
    normaliserCleOuEdr("DC=exemple, DC=test"),
    "dn:dc=exemple,dc=test",
  );
  assert.equal(
    normaliserCleOuEdr("OU=Postes\\, atelier,DC=exemple,DC=test"),
    "dn:ou=postes\\, atelier,dc=exemple,dc=test",
  );
  assert.equal(normaliserCleOuEdr("Postes\\Portables"), "path:postes/portables");

  // Doublon detecte aussi sur CN= et DC= en tete
  const doublonCn = validerCorrespondanceOuEdr([
    { ou: "CN=POSTE-1,OU=Postes,DC=exemple,DC=test", type_id: 1 },
    { ou: "cn = poste-1 , ou = postes , dc = exemple , dc = test", type_id: 2 },
  ]);
  assert.equal(doublonCn.valide, false);
  assert.ok(doublonCn.erreurs[1]);

  const doublonDc = validerCorrespondanceOuEdr([
    { ou: "DC=exemple,DC=test", type_id: 1 },
    { ou: "dc = exemple , dc = test", type_id: 2 },
  ]);
  assert.equal(doublonDc.valide, false);
  assert.ok(doublonDc.erreurs[1]);

  const ok = validerCorrespondanceOuEdr([
    { ou: "OU=Postes\\, atelier,DC=exemple,DC=test", type_id: 2 },
    { ou: "OU=Portables,OU=Postes,DC=exemple,DC=test", type_id: 1 },
  ]);
  assert.equal(ok.valide, true);
  assert.equal(ok.valeurs.length, 2);

  // Doublon a casse differente
  const doublon = validerCorrespondanceOuEdr([
    { ou: "OU=Postes,DC=exemple,DC=test", type_id: 1 },
    { ou: "ou = postes , dc = exemple , dc = test", type_id: 2 },
  ]);
  assert.equal(doublon.valide, false);
  assert.ok(doublon.erreurs[1]);

  // Vide, invisible, type manquant
  const inv = validerCorrespondanceOuEdr([
    { ou: "   ", type_id: 1 },
    { ou: "OU=Test\u200b,DC=exemple,DC=test", type_id: null },
  ]);
  assert.equal(inv.valide, false);
  assert.ok(inv.erreurs[0]);
  assert.ok(inv.erreurs[1]);
  assert.ok(inv.erreurs.type_1);

  assert.equal(
    correspondanceOuModifiee(
      [{ ou: "OU=Postes,DC=exemple,DC=test", type_id: 1 }],
      [{ ou: "OU=Postes,DC=exemple,DC=test", type_id: 1 }],
    ),
    false,
  );
  assert.equal(
    correspondanceOuModifiee(
      [{ ou: "OU=Postes,DC=exemple,DC=test", type_id: 1 }],
      [{ ou: "OU=Postes,DC=exemple,DC=test", type_id: 2 }],
    ),
    true,
  );
});

test("Etape 7 (C29-C32) : validation suivi du dernier utilisateur EDR (bornes, comptes ignores, confirmation)", () => {
  assert.deepEqual(parserComptesIgnoresEdr("admin, adm-*\nsvc*, , administrateur"), [
    "admin",
    "adm-*",
    "svc*",
    "administrateur",
  ]);

  const sansConf = validerReglagesDernierUtilisateurEdr(
    {
      suivre_dernier_utilisateur: true,
      seuil_dernier_utilisateur_jours: "7",
      conservation_dernier_utilisateur_jours: "30",
      comptes_ignores_texte: "admin, svc*",
    },
    { actifServeur: false, infoConfirmee: false },
  );
  assert.equal(sansConf.valide, false);
  assert.equal(sansConf.erreurs.info_salaries, "confirmation_requise");

  const avecConf = validerReglagesDernierUtilisateurEdr(
    {
      suivre_dernier_utilisateur: true,
      seuil_dernier_utilisateur_jours: "7",
      conservation_dernier_utilisateur_jours: "30",
      comptes_ignores_texte: "admin, svc*",
    },
    { actifServeur: false, infoConfirmee: true },
  );
  assert.equal(avecConf.valide, true);

  const horsBornes = validerReglagesDernierUtilisateurEdr(
    {
      suivre_dernier_utilisateur: true,
      seuil_dernier_utilisateur_jours: "120",
      conservation_dernier_utilisateur_jours: "45",
      comptes_ignores_texte: "admin",
    },
    { actifServeur: true },
  );
  assert.equal(horsBornes.valide, false);
  assert.equal(horsBornes.erreurs.seuil_dernier_utilisateur_jours, "seuil");
  assert.equal(horsBornes.erreurs.conservation_dernier_utilisateur_jours, "conservation");

  for (const mauvais of ["*adm", "adm*1", "^svc.*$", "a".repeat(65)]) {
    const r = validerReglagesDernierUtilisateurEdr(
      {
        suivre_dernier_utilisateur: false,
        seuil_dernier_utilisateur_jours: "7",
        conservation_dernier_utilisateur_jours: "30",
        comptes_ignores_texte: mauvais,
      },
      { actifServeur: false },
    );
    assert.equal(r.valide, false);
    assert.equal(r.erreurs.comptes_ignores, "invalide");
  }
  const trop = Array.from({ length: 51 }, (_, i) => `cpt-${i}`).join(", ");
  const rTrop = validerReglagesDernierUtilisateurEdr(
    {
      suivre_dernier_utilisateur: false,
      seuil_dernier_utilisateur_jours: "7",
      conservation_dernier_utilisateur_jours: "30",
      comptes_ignores_texte: trop,
    },
    { actifServeur: false },
  );
  assert.equal(rTrop.valide, false);
  assert.equal(rTrop.erreurs.comptes_ignores, "trop_nombreux");
});

test("PR 2 : etatImportEdr suit le mode enregistre et distingue API complet, variables manquantes, URL manquante, CSV et source desactivee", () => {
  const apiComplet = etatImportEdr(
    { actif: true, mode: "api", url_api: "https://edr.exemple.test", conservation_jours: 45 },
    { hote_autorise_configure: true, secrets_configures: true, url_configuree: true, en_cours: false },
  );
  assert.equal(apiComplet.mode, "api");
  assert.equal(apiComplet.actif, true);
  assert.equal(apiComplet.peutSynchroniserApi, true);
  assert.equal(apiComplet.peutImporterCsv, false);
  assert.equal(apiComplet.avertissementDesactive, false);
  assert.equal(apiComplet.raisonBlocageApi, null);
  assert.deepEqual(apiComplet.varsManquantes, []);

  const apiSansVars = etatImportEdr(
    { actif: true, mode: "api", url_api: "https://edr.exemple.test", conservation_jours: 30 },
    { hote_autorise_configure: false, secrets_configures: false, url_configuree: true, en_cours: false },
  );
  assert.equal(apiSansVars.peutSynchroniserApi, false);
  assert.equal(apiSansVars.raisonBlocageApi, "vars_manquantes");
  assert.equal(apiSansVars.varsManquantes.length, 4);

  const apiDesactive = etatImportEdr(
    { actif: false, mode: "api", url_api: "https://edr.exemple.test", conservation_jours: 30 },
    { hote_autorise_configure: true, secrets_configures: true, en_cours: false },
  );
  assert.equal(apiDesactive.peutSynchroniserApi, false);
  assert.equal(apiDesactive.avertissementDesactive, true);
  assert.equal(apiDesactive.avertissementCsvDesactive, false);
  assert.equal(apiDesactive.raisonBlocageApi, "desactivee");

  const apiSansUrl = etatImportEdr(
    { actif: true, mode: "api", url_api: "", conservation_jours: 30 },
    { hote_autorise_configure: true, secrets_configures: true, en_cours: false },
  );
  assert.equal(apiSansUrl.peutSynchroniserApi, false);
  assert.equal(apiSansUrl.raisonBlocageApi, "url_manquante");

  const csvDesactive = etatImportEdr(
    { actif: false, mode: "csv", conservation_jours: 45 },
    null,
  );
  assert.equal(csvDesactive.mode, "csv");
  assert.equal(csvDesactive.peutImporterCsv, true);
  assert.equal(csvDesactive.avertissementDesactive, true);
  assert.equal(csvDesactive.avertissementCsvDesactive, true);
  assert.equal(csvDesactive.conservationJours, 45);
  assert.equal(csvDesactive.raisonBlocageApi, null);
});
