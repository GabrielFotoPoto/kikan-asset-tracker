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

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  MAX_LIGNES_ACCEPTATION,
  MAX_LIGNES_MARQUE_MODELE,
  appliquerPropositionsActuelles,
  calculerVusParKikanSeulement,
  cibleActionUtilisateurDifferent,
  cleProposition,
  cleResumeBilan,
  cocherAbsentesAffichees,
  construirePaquetsAcceptation,
  doitChargerKikanSeulement,
  droitsChangementsEdr,
  estConflitChangement,
  estGenreAcceptable,
  estGenreChoixFiche,
  estGenreGroupable,
  estPreselectionnable,
  extraireBilanConflit409,
  fichesKikanPourProposition,
  filtrerEvolutions,
  filtrerNouvelles,
  fusionnerBilansAcceptation,
  identifiantInterneFiche,
  libelleMachineDecision,
  preRemplirTypesProposes,
  retirerLignesTraiteesSelection,
  validerAcceptation,
  validerAcceptationEvolution,
  validerAcceptationNoms,
  aCodeErreurKikan,
} from "./edrChangements.js";
import { routeVisible } from "./nav.js";
import fr from "./i18n/fr.js";
import en from "./i18n/en.js";

const EMPREINTE_A = "a".repeat(64);
const EMPREINTE_B = "b".repeat(64);
const EMPREINTE_ACC_A = "1".repeat(64);

const prop = (over = {}) => ({
  source_id: 1,
  machine_edr_id: 10,
  id_edr: "edr-001",
  genre: "nouvelle_machine",
  empreinte: EMPREINTE_A,
  empreinte_acceptation: EMPREINTE_ACC_A,
  nom_hote: "ZZ-TEST-PC-001",
  numero_serie: "DEMO-SN-0001",
  os_nom: "Windows 11",
  os_type: "desktop",
  os_version: "24H2",
  categorie: "poste",
  etat: "absente",
  a_part: false,
  groupable: true,
  preselectionnable: true,
  asset_id: null,
  candidats_asset_ids: [],
  avant: null,
  apres: "ZZ-TEST-PC-001",
  derniere_vue_le: "2026-12-31T06:00:00Z",
  jours_absence: null,
  masquee: false,
  decision: null,
  jusqu_au: null,
  ...over,
});

test("droits : changements EDR et route /changements-edr reserves au role informatique", () => {
  assert.equal(droitsChangementsEdr("informatique"), true);
  assert.equal(droitsChangementsEdr("rh"), false);
  assert.equal(droitsChangementsEdr("lecture"), false);
  assert.equal(droitsChangementsEdr("demandeur"), false);
  assert.equal(droitsChangementsEdr(undefined), false);

  assert.equal(routeVisible("/changements-edr", "informatique"), true);
  assert.equal(routeVisible("/changements-edr", "rh"), false);
  assert.equal(routeVisible("/changements-edr", "lecture"), false);
  assert.equal(routeVisible("/changements-edr", "demandeur"), false);
});

test("genres acceptables et groupables PR 4 : nouvelles, noms, series, rattachements, conflits", () => {
  for (const g of ["nouvelle_machine", "nom_change", "serie_changee", "rattachement", "serie_double"]) {
    assert.equal(estGenreAcceptable(g), true, `${g} doit etre acceptable en PR 4`);
  }
  assert.equal(estGenreAcceptable("plus_vue"), false, "plus_vue ne doit jamais etre acceptable");
  assert.equal(estGenreGroupable("nouvelle_machine"), true);
  assert.equal(estGenreGroupable("nom_change"), true);
  for (const g of ["serie_changee", "rattachement", "serie_double", "plus_vue"]) {
    assert.equal(estGenreGroupable(g), false, `${g} ne doit jamais etre groupable`);
  }
});

test("PR 4 : validerAcceptationEvolution (unitaire, choix obligatoire sans defaut sur conflit) et validerAcceptationNoms", () => {
  const pNom = prop({ id_edr: "e-nom", genre: "nom_change", asset_id: 1, avant: "ZZ-A", apres: "ZZ-B" });
  const pSer = prop({ id_edr: "e-ser", genre: "serie_changee", asset_id: 1, avant: "SN-1", apres: "SN-2" });
  const pRat1 = prop({ id_edr: "e-r1", genre: "rattachement", asset_id: 1, candidats_asset_ids: [1] });
  const pRat2 = prop({ id_edr: "e-r2", genre: "rattachement", asset_id: null, candidats_asset_ids: [1, 2] });
  const pDbl = prop({ id_edr: "e-dbl", genre: "serie_double", asset_id: null, candidats_asset_ids: [3, 4] });
  const pVue = prop({ id_edr: "e-vue", genre: "plus_vue", asset_id: 1 });

  assert.equal(estGenreChoixFiche(pDbl), true);
  assert.equal(estGenreChoixFiche(pRat2), true);
  assert.equal(estGenreChoixFiche(pRat1), false);
  assert.equal(estGenreChoixFiche(pNom), false);

  assert.equal(validerAcceptationEvolution(pVue).ok, false);
  assert.equal(validerAcceptationEvolution(pDbl, { assetIdChoisi: "" }).code, "fiche");
  assert.equal(validerAcceptationEvolution(pDbl, { assetIdChoisi: 999 }).code, "fiche");
  const okDbl = validerAcceptationEvolution(pDbl, { assetIdChoisi: "3" });
  assert.equal(okDbl.ok, true);
  assert.deepEqual(okDbl.payload, {
    lignes: [{ source_id: 1, id_edr: "e-dbl", genre: "serie_double", empreinte: EMPREINTE_ACC_A, asset_id: 3 }],
  });

  const okSer = validerAcceptationEvolution(pSer);
  assert.equal(okSer.ok, true);
  assert.deepEqual(okSer.payload, {
    lignes: [{ source_id: 1, id_edr: "e-ser", genre: "serie_changee", empreinte: EMPREINTE_ACC_A }],
  });

  assert.equal(validerAcceptationNoms([pNom, pSer]).code, "genre");
  const okNoms = validerAcceptationNoms([pNom]);
  assert.equal(okNoms.ok, true);
  assert.deepEqual(okNoms.payload, {
    lignes: [{ source_id: 1, id_edr: "e-nom", genre: "nom_change", empreinte: EMPREINTE_ACC_A }],
  });
});

test("identifiantInterneFiche privilegie identifiant_interne_actuel et retombe sur /assets sinon", () => {
  const assetsParId = new Map([
    [7, { id: 7, identifiant_interne: "DEMO-ETIQ-ANCIEN" }],
    [8, { id: 8, identifiant_interne: null }],
  ]);
  const pFrais = prop({
    genre: "nom_change",
    asset_id: 7,
    identifiant_interne_actuel: "DEMO-ETIQ-FRAIS",
    avant: "DEMO-PC-1",
    apres: "DEMO-PC-NEW",
  });
  assert.equal(identifiantInterneFiche(pFrais, assetsParId), "DEMO-ETIQ-FRAIS");
  const pSansActuel = prop({ genre: "nom_change", asset_id: 7, avant: "DEMO-PC-1", apres: "DEMO-PC-NEW" });
  assert.equal(identifiantInterneFiche(pSansActuel, assetsParId), "DEMO-ETIQ-ANCIEN");
  assert.equal(identifiantInterneFiche(prop({ genre: "nom_change", asset_id: 8, identifiant_interne_actuel: "DEMO-FALLBACK" }), assetsParId), "DEMO-FALLBACK");
  assert.equal(identifiantInterneFiche(prop({ genre: "nom_change", asset_id: 8 }), assetsParId), null);
});

test("cleResumeBilan choisit le resume selon le geste demande, pas selon le nombre applique", () => {
  assert.equal(cleResumeBilan("evolutions"), "materiel.edr.bilan_resume_appliquees");
  assert.equal(cleResumeBilan("nouvelles"), "materiel.edr.bilan_resume");
});

test("preselection : jamais pour serveur, VM, mobile sans serie ou a_classer", () => {
  assert.equal(estPreselectionnable(prop()), true);
  assert.equal(estPreselectionnable(prop({ categorie: "serveur", etat: "serveur", preselectionnable: true })), false);
  assert.equal(estPreselectionnable(prop({ etat: "vm", preselectionnable: true })), false);
  assert.equal(estPreselectionnable(prop({ categorie: "mobile", numero_serie: null, etat: "sans_serie", preselectionnable: true })), false);
  assert.equal(estPreselectionnable(prop({ categorie: "a_classer", etat: "a_classer", preselectionnable: true })), false);
  assert.equal(estPreselectionnable(prop({ preselectionnable: false })), false);
  assert.equal(estPreselectionnable(prop({ genre: "nom_change", preselectionnable: true })), false);
});

test("cocherAbsentesAffichees ne coche que les preselectionnables et respecte le plafond de 200", () => {
  const p1 = prop({ id_edr: "edr-1", nom_hote: "ZZ-TEST-PC-001" });
  const pSrv = prop({ id_edr: "edr-2", categorie: "serveur", etat: "serveur", preselectionnable: false });
  const pVm = prop({ id_edr: "edr-3", etat: "vm", preselectionnable: false });
  const pMob = prop({ id_edr: "edr-4", categorie: "mobile", numero_serie: null, etat: "sans_serie", preselectionnable: false });
  const pClasser = prop({ id_edr: "edr-5", categorie: "a_classer", etat: "a_classer", preselectionnable: false });

  const sel = cocherAbsentesAffichees(new Set(), [p1, pSrv, pVm, pMob, pClasser]);
  assert.deepEqual([...sel], [cleProposition(p1)]);

  const lot = Array.from({ length: 205 }, (_, i) => prop({ id_edr: `edr-${i}`, nom_hote: `ZZ-TEST-PC-${i}` }));
  const selPlafond = cocherAbsentesAffichees(new Set(), lot);
  assert.equal(selPlafond.size, MAX_LIGNES_ACCEPTATION);
});

test("filtres nouvelles machines et evolutions", () => {
  const liste = [
    prop({ id_edr: "e1", nom_hote: "ZZ-TEST-PC-001", numero_serie: "DEMO-SN-001", categorie: "poste" }),
    prop({ id_edr: "e2", nom_hote: "ZZ-TEST-MOB-001", numero_serie: null, categorie: "mobile", etat: "sans_serie" }),
    prop({ id_edr: "e3", genre: "nom_change", nom_hote: "ZZ-TEST-PC-020" }),
    prop({ id_edr: "e4", genre: "plus_vue", nom_hote: "ZZ-TEST-PC-050" }),
  ];

  assert.equal(filtrerNouvelles(liste, { categorie: "sans_serie" }).length, 1);
  assert.equal(filtrerNouvelles(liste, { categorie: "poste" }).length, 1);
  assert.equal(filtrerNouvelles(liste, { recherche: "demo-sn-001" }).length, 1);
  assert.equal(filtrerEvolutions(liste, "").length, 2);
  assert.equal(filtrerEvolutions(liste, "nom_change").length, 1);
});

test("validerAcceptation : entite, type, plafond 200 et payload", () => {
  const p1 = prop({ id_edr: "e1", nom_hote: "ZZ-TEST-PC-001" });
  const k1 = cleProposition(p1);

  assert.equal(validerAcceptation([], { typesParCle: {}, typeDefaut: "", entiteIdDefaut: 1 }).ok, false);
  assert.equal(validerAcceptation([p1], { typesParCle: { [k1]: "PC portable" }, typeDefaut: "", entiteIdDefaut: null }).ok, false);

  const sansType = validerAcceptation([p1], { typesParCle: {}, typeDefaut: "", entiteIdDefaut: 1 });
  assert.equal(sansType.ok, false);
  assert.deepEqual(sansType.manquants, ["ZZ-TEST-PC-001"]);

  const trop = Array.from({ length: 201 }, (_, i) => prop({ id_edr: `e-${i}` }));
  assert.equal(validerAcceptation(trop, { typesParCle: {}, typeDefaut: "PC portable", entiteIdDefaut: 1 }).ok, false);

  const ok = validerAcceptation([p1], { typesParCle: { [k1]: "PC fixe" }, typeDefaut: "PC portable", entiteIdDefaut: 2 });
  assert.equal(ok.ok, true);
  assert.deepEqual(ok.payload, {
    lignes: [
      {
        source_id: 1,
        id_edr: "e1",
        genre: "nouvelle_machine",
        empreinte: EMPREINTE_ACC_A,
        type: "PC fixe",
        entite_id: 2,
      },
    ],
    type_defaut: "PC portable",
    entite_id_defaut: 2,
  });
});

test("conflit 409 : extraction du bilan et mise a jour de la ligne avec proposition_actuelle", () => {
  const pAvant = prop({ id_edr: "e1", empreinte: EMPREINTE_A, nom_hote: "ZZ-TEST-PC-001" });
  const pApres = prop({ id_edr: "e1", empreinte: EMPREINTE_B, nom_hote: "ZZ-TEST-PC-001-BIS" });
  const err409 = Object.assign(
    new Error(JSON.stringify({
      nb_crees: 0,
      nb_conflits: 1,
      resultats: [
        {
          source_id: 1,
          id_edr: "e1",
          genre: "nouvelle_machine",
          statut: "conflit",
          message: "La proposition a change.",
          proposition_actuelle: pApres,
        },
      ],
    })),
    { status: 409 },
  );

  const bilan = extraireBilanConflit409(err409);
  assert.equal(bilan.nb_conflits, 1);
  assert.equal(extraireBilanConflit409(Object.assign(new Error("boom"), { status: 500 })), null);
  assert.equal(extraireBilanConflit409(Object.assign(new Error("not json"), { status: 409 })), null);

  const maj = appliquerPropositionsActuelles([pAvant], bilan.resultats);
  assert.equal(maj.length, 1);
  assert.equal(maj[0].empreinte, EMPREINTE_B);
  assert.equal(maj[0].nom_hote, "ZZ-TEST-PC-001-BIS");
});

test("calculerVusParKikanSeulement : absente de la source, plus_vue masquee et rattachement a confirmer", () => {
  const assets = [
    { id: 1, identifiant_interne: "ZZ-TEST-PC-090", numero_serie: "DEMO-SN-0900", type: "PC portable", statut: "affecte" },
    { id: 2, identifiant_interne: "ZZ-TEST-PC-091", numero_serie: "DEMO-SN-0901", type: "PC fixe", statut: "stock" },
    { id: 3, identifiant_interne: "ZZ-TEST-PC-092", numero_serie: "DEMO-SN-0902", type: "PC portable", statut: "affecte" },
    { id: 4, identifiant_interne: "ZZ-TEST-PC-093", numero_serie: "DEMO-SN-0903", type: "PC portable", statut: "reforme" },
    { id: 5, identifiant_interne: "ZZ-TEST-IMP-001", numero_serie: "DEMO-SN-0904", type: "Imprimante", statut: "stock" },
    { id: 6, identifiant_interne: "ZZ-TEST-PC-094", numero_serie: "DEMO-SN-0905", type: "PC portable", statut: "stock" },
    { id: 7, identifiant_interne: "ZZ-TEST-PC-095", numero_serie: "DEMO-SN-0906", type: "PC fixe", statut: "stock" },
  ];
  const rattachees = [{ source_id: 1, machine_edr_id: 20, id_edr: "edr-20", asset_id: 3, mode_rattachement: "suivi" }];
  const propositions = [
    prop({
      id_edr: "edr-091",
      genre: "plus_vue",
      asset_id: 2,
      avant: "2026-11-02T06:00:00Z",
      apres: null,
      derniere_vue_le: "2026-11-02T06:00:00Z",
      jours_absence: 59,
      masquee: true,
      decision: "ignore",
    }),
    prop({
      id_edr: "edr-094",
      genre: "rattachement",
      asset_id: 6,
      candidats_asset_ids: [6],
      avant: null,
      apres: "ZZ-TEST-PC-094",
    }),
    prop({
      id_edr: "edr-095",
      genre: "serie_double",
      asset_id: null,
      candidats_asset_ids: [7],
      avant: null,
      apres: "DEMO-SN-0906",
    }),
  ];

  const ecarts = calculerVusParKikanSeulement(assets, rattachees, propositions, ["PC portable", "PC fixe"]);
  assert.equal(ecarts.length, 4);
  assert.equal(ecarts[0].asset.id, 1);
  assert.equal(ecarts[0].etat_vue, "absente_source");
  assert.equal(ecarts[1].asset.id, 2);
  assert.equal(ecarts[1].etat_vue, "plus_vue");
  assert.equal(ecarts[1].derniere_vue_le, "2026-11-02T06:00:00Z");
  assert.equal(ecarts[2].asset.id, 6);
  assert.equal(ecarts[2].etat_vue, "rattachement_a_confirmer");
  assert.equal(ecarts[3].asset.id, 7);
  assert.equal(ecarts[3].etat_vue, "rattachement_a_confirmer");
});

test("correction 1 : doitChargerKikanSeulement ne relance pas en boucle apres une erreur", () => {
  assert.equal(
    doitChargerKikanSeulement({ vue: "ecarts", sourceActive: true, kikanData: null, chargementKikan: false, erreurKikan: null }),
    true,
  );
  assert.equal(
    doitChargerKikanSeulement({ vue: "ecarts", sourceActive: true, kikanData: null, chargementKikan: false, erreurKikan: "Erreur 500" }),
    false,
  );
  assert.equal(
    doitChargerKikanSeulement({ vue: "ecarts", sourceActive: true, kikanData: { assets: [] }, chargementKikan: false, erreurKikan: null }),
    false,
  );
  assert.equal(
    doitChargerKikanSeulement({ vue: "valider", sourceActive: true, kikanData: null, chargementKikan: false, erreurKikan: null }),
    false,
  );
});

test("correction 2 : 409 sans proposition_actuelle retire la ligne perimee, decoche conflits et distingue les motifs", () => {
  const p1 = prop({ id_edr: "e1", empreinte: EMPREINTE_A, nom_hote: "ZZ-TEST-PC-001" });
  const p2 = prop({ id_edr: "e2", empreinte: EMPREINTE_A, nom_hote: "ZZ-TEST-PC-002" });
  const p3 = prop({ id_edr: "e3", empreinte: EMPREINTE_A, nom_hote: "ZZ-TEST-PC-003" });

  const resultats = [
    { source_id: 1, id_edr: "e1", genre: "nouvelle_machine", statut: "cree", asset_id: 10, identifiant_interne: "ZZ-TEST-PC-001" },
    { source_id: 1, id_edr: "e2", genre: "nouvelle_machine", statut: "conflit", message: "Machine EDR introuvable ou disparue.", proposition_actuelle: null },
  ];

  const maj = appliquerPropositionsActuelles([p1, p2, p3], resultats);
  assert.deepEqual(maj.map((p) => p.id_edr), ["e3"]);

  const sel = new Set([cleProposition(p1), cleProposition(p2), cleProposition(p3)]);
  const selApres = retirerLignesTraiteesSelection(sel, resultats);
  assert.deepEqual([...selApres], [cleProposition(p3)]);

  assert.equal(estConflitChangement({
    resultats: [{ statut: "conflit", message: "La proposition ou la fiche a changé depuis l'affichage." }],
  }), true);
  assert.equal(estConflitChangement({
    resultats: [{ statut: "conflit", message: "Numéro de série déjà utilisé par une fiche existante." }],
  }), false);
  assert.equal(estConflitChangement({
    resultats: [{ statut: "conflit", message: "Numéro de série trop long (100 caractères maximum)." }],
  }), false);
});

test("correction 6 : fichesKikanPourProposition renvoie le nom de la fiche ou des candidats, pas nom_hote EDR", () => {
  const assetsParId = new Map([
    [1, { id: 1, identifiant_interne: "ZZ-TEST-PC-020", numero_serie: "DEMO-SN-0020" }],
    [5, { id: 5, identifiant_interne: "ZZ-TEST-PC-030", numero_serie: "DEMO-SN-0030" }],
    [6, { id: 6, identifiant_interne: "ZZ-TEST-PC-031", numero_serie: "DEMO-SN-0030" }],
  ]);

  const pNom = prop({ genre: "nom_change", nom_hote: "ZZ-TEST-PC-120", asset_id: 1, candidats_asset_ids: [], preselectionnable: true });
  assert.deepEqual(fichesKikanPourProposition(pNom, assetsParId), [
    { id: 1, nom: "ZZ-TEST-PC-020" },
  ]);

  const pDouble = prop({ genre: "serie_double", nom_hote: "ZZ-TEST-PC-999", asset_id: null, candidats_asset_ids: [5, 6] });
  assert.deepEqual(fichesKikanPourProposition(pDouble, assetsParId), [
    { id: 5, nom: "ZZ-TEST-PC-030" },
    { id: 6, nom: "ZZ-TEST-PC-031" },
  ]);
});

test("correction 7 : libelleMachineDecision affiche nom_hote depuis inclure_masquees=true, sinon id_edr", () => {
  const propositions = [
    prop({ source_id: 1, id_edr: "edr-pc-001", genre: "nouvelle_machine", nom_hote: "ZZ-TEST-PC-001", masquee: true }),
    prop({ source_id: 1, id_edr: "edr-pc-050", genre: "plus_vue", nom_hote: "ZZ-TEST-PC-050", masquee: true }),
  ];

  assert.equal(
    libelleMachineDecision({ source_id: 1, id_edr: "EDR-PC-001", genre: "nouvelle_machine" }, propositions),
    "ZZ-TEST-PC-001",
  );
  assert.equal(
    libelleMachineDecision({ source_id: 1, id_edr: "edr-inconnue-999", genre: "nouvelle_machine" }, propositions),
    "edr-inconnue-999",
  );
});

test("correction 8 : compteurs.jsx ne telecharge pas /edr/changements globalement dans recharger()", () => {
  const srcCompteurs = readFileSync(new URL("./compteurs.jsx", import.meta.url), "utf8");
  const blocRecharger = srcCompteurs.slice(
    srcCompteurs.indexOf("const recharger ="),
    srcCompteurs.indexOf("useEffect("),
  );
  assert.equal(blocRecharger.includes("/edr/changements"), false, "recharger() global ne doit pas appeler /edr/changements");
});

test("i18n changements EDR : cles presentes en FR et EN sans tiret long", () => {
  const cles = Object.keys(fr).filter((k) => k.startsWith("materiel.edr.") || k === "materiel.vues.changements_edr");
  assert.ok(cles.length >= 25, `attendu au moins 25 cles materiel.edr.*, obtenu ${cles.length}`);
  for (const cle of cles) {
    assert.ok(Object.hasOwn(en, cle), `cle manquante en EN : ${cle}`);
    assert.equal(/[\u2013\u2014]/.test(fr[cle]), false, `tiret long en FR : ${cle}`);
    assert.equal(/[\u2013\u2014]/.test(en[cle]), false, `tiret long en EN : ${cle}`);
  }
});

test("Assets.jsx n'affiche VuParEdr que pour le role informatique", () => {
  const src = readFileSync(new URL("./pages/Assets.jsx", import.meta.url), "utf8");
  assert.ok(src.includes("VuParEdr"), "Assets.jsx doit integrer VuParEdr");
  assert.ok(src.includes('role === "informatique"') || src.includes("estInformatique"), "VuParEdr doit etre garde par le role informatique");
});

test("PR 5 : paquets de 25 au plus avec option marque et modele, 1 seul paquet sans option", () => {
  assert.equal(MAX_LIGNES_MARQUE_MODELE, 25);
  const choisies = Array.from({ length: 60 }, (_, i) =>
    prop({
      id_edr: `00000000-0000-4000-8000-${String(i + 1).padStart(12, "0")}`,
      nom_hote: `ZZ-TEST-PC-${i + 1}`,
    }),
  );
  const verif = validerAcceptation(choisies, { typeDefaut: "PC portable", entiteIdDefaut: 1 });
  assert.equal(verif.ok, true);

  const sansOpt = construirePaquetsAcceptation(verif.payload, { completerMarqueModele: false });
  assert.equal(sansOpt.length, 1);
  assert.equal(sansOpt[0].lignes.length, 60);
  assert.equal(sansOpt[0].completer_marque_modele, undefined);

  const avecOpt = construirePaquetsAcceptation(verif.payload, { completerMarqueModele: true });
  assert.equal(avecOpt.length, 3);
  assert.deepEqual(avecOpt.map((p) => p.lignes.length), [25, 25, 10]);
  for (const p of avecOpt) {
    assert.equal(p.completer_marque_modele, true);
    assert.equal(p.entite_id_defaut, 1);
  }
});

test("PR 5 : fusionnerBilansAcceptation agrege les paquets dans l'ordre", () => {
  const f = fusionnerBilansAcceptation([
    { nb_crees: 2, nb_appliques: 0, nb_conflits: 0, resultats: [{ id_edr: "a", statut: "cree" }, { id_edr: "b", statut: "cree" }] },
    { nb_crees: 1, nb_appliques: 0, nb_conflits: 1, resultats: [{ id_edr: "c", statut: "cree" }, { id_edr: "d", statut: "conflit" }] },
  ]);
  assert.equal(f.nb_crees, 3);
  assert.equal(f.nb_appliques, 0);
  assert.equal(f.nb_conflits, 1);
  assert.deepEqual(f.resultats.map((r) => r.id_edr), ["a", "b", "c", "d"]);
});

test("PR 5 : cles i18n option marque/modele, progression et echec paquet presentes en FR et EN", () => {
  for (const cle of [
    "materiel.edr.opt_marque_modele",
    "materiel.edr.progression_paquet",
    "materiel.edr.echec_paquet_partiel",
    "materiel.edr.echec_paquet_incertain",
    "materiel.edr.echec_paquet_incertain_partiel",
  ]) {
    assert.ok(Object.hasOwn(fr, cle), `cle manquante en FR : ${cle}`);
    assert.ok(Object.hasOwn(en, cle), `cle manquante en EN : ${cle}`);
  }
});

test("PR 5 : aCodeErreurKikan distingue une erreur Kikan d'une coupure ou d'un 502/504 nginx", () => {
  const errKikan = Object.assign(
    new Error(JSON.stringify({ code: "edr_changement_marque_edr_429", detail: "Limite" })),
    { status: 429 },
  );
  assert.equal(aCodeErreurKikan(errKikan), true);

  const err504Html = Object.assign(new Error("<html>504 Gateway Time-out</html>"), { status: 504 });
  assert.equal(aCodeErreurKikan(err504Html), false);

  const err502Vide = Object.assign(new Error(""), { status: 502 });
  assert.equal(aCodeErreurKikan(err502Vide), false);

  const errReseau = new TypeError("Failed to fetch");
  assert.equal(aCodeErreurKikan(errReseau), false);

  const errSansCode = Object.assign(new Error(JSON.stringify({ detail: "Erreur" })), { status: 500 });
  assert.equal(aCodeErreurKikan(errSansCode), false);
});

test("Etape 6 (C28) : preRemplirTypesProposes preremplit sans ecraser un choix manuel et ignore les types inactifs", () => {
  const p1 = prop({ id_edr: "edr-1", nom_hote: "POSTE-01", type_propose: "Ordinateur portable" });
  const p2 = prop({ id_edr: "edr-2", nom_hote: "POSTE-02", type_propose: "Ordinateur fixe" });
  const p3 = prop({ id_edr: "edr-3", nom_hote: "TAB-03", type_propose: "Tablette" });
  const p4 = prop({ id_edr: "edr-4", nom_hote: "POSTE-04", type_propose: null });
  const actifs = ["Ordinateur portable", "Ordinateur fixe"];

  const init = preRemplirTypesProposes([p1, p2, p3, p4], {}, actifs);
  assert.equal(init[cleProposition(p1)], "Ordinateur portable");
  assert.equal(init[cleProposition(p2)], "Ordinateur fixe");
  assert.equal(init[cleProposition(p3)], undefined);
  assert.equal(init[cleProposition(p4)], undefined);

  // Un choix manuel sur p1 est conserve au rechargement
  const maj = preRemplirTypesProposes([p1, p2], { [cleProposition(p1)]: "Ordinateur fixe" }, actifs);
  assert.equal(maj[cleProposition(p1)], "Ordinateur fixe");
  assert.equal(maj[cleProposition(p2)], "Ordinateur fixe");
});

test("etape 7 point 5 : ChangementsEdr affiche le vrai statut materiel via statut('materiel', ...) et jamais En stock par defaut", () => {
  const src = readFileSync(new URL("./pages/ChangementsEdr.jsx", import.meta.url), "utf8");
  assert.equal(
    src.includes('p.asset_statut === "affecte"') && src.includes("materiel.edr.statut_stock"),
    false,
    "ChangementsEdr ne doit plus rabattre tout statut non affecte sur En stock",
  );
  assert.ok(
    src.includes('statut("materiel", p.asset_statut)'),
    "ChangementsEdr doit resoudre le libelle via statut('materiel', p.asset_statut)",
  );
});

test("etape 7 rendu : cibleActionUtilisateurDifferent ouvre la fiche pour un materiel rendu au lieu de Preparer la remise", () => {
  const base = {
    genre: "utilisateur_different",
    asset_id: 42,
    utilisateur_reconnu_id: 9,
    attributaire_actuel_id: null,
  };

  assert.deepEqual(cibleActionUtilisateurDifferent({ ...base, asset_statut: "stock" }), {
    to: "/remises",
    state: { prefillRemise: { userId: 9, assetId: 42 } },
    cleLibelle: "materiel.edr.preparer_remise",
  });

  assert.deepEqual(cibleActionUtilisateurDifferent({ ...base, asset_statut: "rendu" }), {
    to: "/materiel?asset=42",
    state: undefined,
    cleLibelle: "materiel.edr.voir_fiche",
  });

  assert.deepEqual(cibleActionUtilisateurDifferent({ ...base, asset_statut: "affecte", attributaire_actuel_id: 7 }), {
    to: "/renouveler",
    state: { prefillEchange: { userId: 7, assetId: 42 } },
    cleLibelle: "materiel.edr.preparer_echange",
  });

  assert.equal(cibleActionUtilisateurDifferent({ ...base, genre: "nom_change" }), null);
  assert.equal(cibleActionUtilisateurDifferent({ ...base, asset_id: null }), null);
  assert.equal(cibleActionUtilisateurDifferent({ ...base, utilisateur_reconnu_id: null }), null);

  assert.ok(Object.hasOwn(fr, "materiel.edr.voir_fiche"));
  assert.ok(Object.hasOwn(en, "materiel.edr.voir_fiche"));

  const src = readFileSync(new URL("./pages/ChangementsEdr.jsx", import.meta.url), "utf8");
  assert.ok(
    src.includes("cibleActionUtilisateurDifferent("),
    "ChangementsEdr doit deleguer le geste utilisateur_different a cibleActionUtilisateurDifferent",
  );
});
