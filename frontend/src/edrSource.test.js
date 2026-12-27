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
  BORNES_REGLAGES_EDR,
  CHAMPS_REGLAGES_CSV,
  NOUVELLE_SOURCE,
  avecVerrouSynchrone,
  champsImportEdr,
  conservationEdrReduite,
  derniereLectureSources,
  enregistrerReglagesEdr,
  estImportAncien,
  executerAvecRechargementSources,
  normaliserIdsTypesEdr,
  peutLancerApercuEdr,
  peutValiderImportEdr,
  sansReglagesEdrInchanges,
  sourcesAnciennes,
  totauxSources,
  typesMaterielAffichablesEdr,
  validerReglagesEdr,
} from "./edrSource.js";

const ici = dirname(fileURLToPath(import.meta.url));
afterEach(() => definirLangue(LANGUE_DEFAUT));

test("validation des reglages EDR : payload complet (actif, seuil_obsolescence_jours, seuil_alerte_heures, conservation_jours, types_materiel_suivis_ids)", () => {
  assert.deepEqual(CHAMPS_REGLAGES_CSV, ["seuil_obsolescence_jours", "seuil_alerte_heures", "conservation_jours"]);
  const res = validerReglagesEdr({
    actif: true,
    source_active: true,
    seuil_obsolescence_jours: "7",
    seuil_alerte_heures: "48",
    conservation_jours: "30",
    types_materiel_suivis_ids: [3, 1, 3],
  });
  assert.equal(res.valide, true);
  assert.deepEqual(res.erreurs, {});
  assert.deepEqual(res.valeurs, {
    actif: true,
    seuil_obsolescence_jours: 7,
    seuil_alerte_heures: 48,
    conservation_jours: 30,
    types_materiel_suivis_ids: [1, 3],
  });
  assert.equal("source_active" in res.valeurs, false);
});

test("validation des reglages EDR : hors bornes, vide ou non entier refuse avec erreur par champ (FR et EN)", () => {
  const resFr = validerReglagesEdr({
    seuil_obsolescence_jours: "0",
    seuil_alerte_heures: "500",
    conservation_jours: "12.5",
  });
  assert.equal(resFr.valide, false);
  assert.ok(resFr.erreurs.seuil_obsolescence_jours.includes("1"));
  assert.ok(resFr.erreurs.seuil_obsolescence_jours.includes("90"));
  assert.ok(resFr.erreurs.seuil_alerte_heures.includes("6"));
  assert.ok(resFr.erreurs.seuil_alerte_heures.includes("168"));
  assert.ok(resFr.erreurs.conservation_jours.length > 0);

  definirLangue("en");
  const resEn = validerReglagesEdr({
    seuil_obsolescence_jours: "7",
    seuil_alerte_heures: "48",
    conservation_jours: "3",
  });
  assert.equal(resEn.valide, false);
  assert.equal(resEn.erreurs.seuil_obsolescence_jours, undefined);
  assert.equal(resEn.erreurs.seuil_alerte_heures, undefined);
  assert.ok(resEn.erreurs.conservation_jours.includes("7"));
  assert.ok(resEn.erreurs.conservation_jours.includes("365"));
});

test("bornes EDR alignees sur edr_socle.py pour les champs affiches", () => {
  assert.deepEqual(Object.keys(BORNES_REGLAGES_EDR), ["seuil_obsolescence_jours", "seuil_alerte_heures", "conservation_jours"]);
  assert.deepEqual(BORNES_REGLAGES_EDR.seuil_obsolescence_jours, { defaut: 7, min: 1, max: 90 });
  assert.deepEqual(BORNES_REGLAGES_EDR.seuil_alerte_heures, { defaut: 48, min: 6, max: 168 });
  assert.deepEqual(BORNES_REGLAGES_EDR.conservation_jours, { defaut: 30, min: 7, max: 365 });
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

test("SourceEdr.jsx : chargement protege, saisie preservee, retrait reglages sans effet et garde informatique", () => {
  const source = readFileSync(join(ici, "pages/SourceEdr.jsx"), "utf-8");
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
  assert.match(source, /verrouImportRef/);
  assert.match(source, /peutLancerApercuEdr/);
  assert.doesNotMatch(source, /option value="api"/, "ne pas proposer le mode API tant qu'E4 n'existe pas");
  assert.doesNotMatch(source, /mode_libelle|note_reglages_api/);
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
