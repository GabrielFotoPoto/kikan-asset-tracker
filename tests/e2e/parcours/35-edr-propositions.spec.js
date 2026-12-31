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

// Propositions EDR sur ticket de correctif + reglages Source EDR (lot E3b) :
// chargement a la demande, couverture non configuree vs filtree par AssetType, selection/ajout,
// erreur 503 selection gardee, axe-core + sondes clair/sombre/320 px, captures 1280/390 px.
// Donnees fictives ZZ-TEST-* uniquement.
import AxeBuilder from "@axe-core/playwright";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { PASSAGE, SESSION_ADMIN, apiGet, apiPost } from "../lib/session.js";

test.describe.configure({ mode: "serial" });

const SORTIE_CAPTURES = process.env.KIKAN_E2E_SORTIE
  ? join(process.env.KIKAN_E2E_SORTIE, "captures-edr-propositions")
  : null;

const REGLES_WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

async function capturer(page, nom, largeur, element = null, hauteur = null) {
  if (!SORTIE_CAPTURES) return;
  mkdirSync(SORTIE_CAPTURES, { recursive: true });
  await page.setViewportSize({ width: largeur, height: hauteur || (largeur <= 400 ? 844 : 950) });
  if (element) {
    await element.evaluate((el) => el.scrollIntoView({ block: "start", behavior: "instant" }));
  }
  await page.screenshot({ path: join(SORTIE_CAPTURES, `${nom}-${largeur}.png`), animations: "disabled" });
}

async function verifierSansDebordement(page, largeur) {
  await page.setViewportSize({ width: largeur, height: largeur <= 400 ? 844 : 900 });
  const delta = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(delta, `debordement horizontal a ${largeur}px`).toBeLessThanOrEqual(1);
}

async function verifierAxeEtThemes(page, cibleNom) {
  for (const theme of ["light", "dark"]) {
    await page.emulateMedia({ colorScheme: theme });
    await page.setViewportSize({ width: 1280, height: 900 });
    const res = await new AxeBuilder({ page }).withTags(REGLES_WCAG).analyze();
    expect(res.violations, `axe-core ${cibleNom} (${theme})`).toEqual([]);
    for (const largeur of [1280, 390, 320]) {
      await verifierSansDebordement(page, largeur);
    }
  }
  await page.emulateMedia({ colorScheme: "light" });
  await page.setViewportSize({ width: 1280, height: 900 });
}

let ticketId = null;
let sourceId = null;
let typePcId = null;
let typeEcranId = null;
let reglagesInit = null;
let pc01Id = null;

function construireReponsePropositions(pfx, {
  couvertureConfiguree = true,
  dejaAjoute = false,
  niveauFiltre = "",
  page = 1,
  parPage = 50,
} = {}) {
  const maintenant = new Date().toISOString();
  const toutes = [
    {
      machine_edr_id: 9001,
      source_id: sourceId || 1,
      id_edr: `${pfx}-M3`,
      nom: `${pfx}-AMB`,
      nom_hote: `${pfx}-AMB`,
      niveau: "concerne_cve",
      cves_trouvees: ["CVE-2026-98001"],
      logiciels_trouves: [],
      statut_kikan: "ambiguite",
      type_objet: null,
      objet_id: null,
      cle_rapprochement: null,
      derniere_vue_le: maintenant,
      deja_sur_ticket: false,
    },
    {
      machine_edr_id: 9002,
      source_id: sourceId || 1,
      id_edr: `${pfx}-M2`,
      nom: `${pfx}-HORS-01`,
      nom_hote: `${pfx}-HORS-01`,
      niveau: "concerne_cve",
      cves_trouvees: ["CVE-2026-98001"],
      logiciels_trouves: ["Navigateur Demo 12.0"],
      statut_kikan: "hors_inventaire",
      type_objet: null,
      objet_id: null,
      cle_rapprochement: null,
      derniere_vue_le: maintenant,
      deja_sur_ticket: dejaAjoute,
    },
    {
      machine_edr_id: 9003,
      source_id: sourceId || 1,
      id_edr: `${pfx}-M1`,
      nom: `${pfx}-PC01`,
      nom_hote: `${pfx}-PC01`,
      niveau: "concerne_cve",
      cves_trouvees: ["CVE-2026-98001"],
      logiciels_trouves: ["Navigateur Demo 12.0"],
      statut_kikan: "rapprochee",
      type_objet: "asset",
      objet_id: pc01Id,
      cle_rapprochement: "numero_serie",
      derniere_vue_le: maintenant,
      deja_sur_ticket: dejaAjoute,
    },
  ];
  const filtrees = niveauFiltre ? toutes.filter((p) => p.niveau === niveauFiltre) : toutes;
  const totalPages = filtrees.length ? Math.ceil(filtrees.length / parPage) : 0;
  const pageBornee = totalPages ? Math.min(Math.max(1, page), totalPages) : 1;
  const debut = (pageBornee - 1) * parPage;
  const propositions = filtrees.slice(debut, debut + parPage);
  return {
    ticket_reference: `TK-E3B-${PASSAGE}`,
    source_active: true,
    avis_importe: true,
    couverture_configuree: couvertureConfiguree,
    derniere_lecture_le: maintenant,
    donnees_anciennes: false,
    sources_anciennes: [],
    seuil_alerte_heures: 48,
    seuil_obsolescence_jours: 7,
    machines_kikan_total: couvertureConfiguree ? 4 : null,
    machines_kikan_couvertes: couvertureConfiguree ? 1 : null,
    nb_concerne_cve: 3,
    nb_a_verifier_produit: 0,
    total_propositions: 3,
    nb_sans_correspondance: 0,
    nb_hors_couverture: couvertureConfiguree ? 3 : null,
    tronque: false,
    comptes_exacts: true,
    motif_troncature: null,
    motifs_troncature: [],
    page: pageBornee,
    par_page: parPage,
    total_pages: totalPages,
    propositions,
  };
}

const BASE_URL = process.env.KIKAN_E2E_BASE_URL || "https://web";

test.beforeAll(async ({ browser }) => {
  const ctx = await browser.newContext({ baseURL: BASE_URL, ignoreHTTPSErrors: true, storageState: SESSION_ADMIN });
  const req = ctx.request;

  // Memoriser reglages EDR initiaux
  reglagesInit = await apiGet(req, "/edr/reglages");

  // S'assurer d'avoir les AssetTypes "Ordinateur portable" et "Ecran"
  const types = await apiGet(req, "/parametres/types");
  let tPc = types.find((x) => x.nom.toLowerCase() === "ordinateur portable");
  if (!tPc) {
    tPc = await apiPost(req, "/parametres/types", { nom: "Ordinateur portable", actif: true });
  }
  let tEcr = types.find((x) => x.nom.toLowerCase() === "ecran" || x.nom.toLowerCase() === "écran");
  if (!tEcr) {
    tEcr = await apiPost(req, "/parametres/types", { nom: "Écran", actif: true });
  }
  typePcId = tPc.id;
  typeEcranId = tEcr.id;

  // Creer 3 actifs fictifs (2 portables + 1 ecran) et 2 actifs homonymes pour l'ambiguite
  const pfx = `ZZ-TEST-E3B-${PASSAGE}`;
  const pc01 = await apiPost(req, "/assets", {
    identifiant_interne: `${pfx}-PC01`,
    numero_serie: `${pfx}-SN01`,
    type: tPc.nom,
    statut: "stock",
  });
  pc01Id = pc01.id;
  await apiPost(req, "/assets", {
    identifiant_interne: `${pfx}-PC02`,
    numero_serie: `${pfx}-SN02`,
    type: tPc.nom,
    statut: "stock",
  });
  await apiPost(req, "/assets", {
    identifiant_interne: `${pfx}-ECR01`,
    numero_serie: `${pfx}-SNE1`,
    type: tEcr.nom,
    statut: "stock",
  });
  await apiPost(req, "/assets", {
    identifiant_interne: `${pfx}-AMB.site1.exemple.test`,
    type: tPc.nom,
    statut: "stock",
  });
  await apiPost(req, "/assets", {
    identifiant_interne: `${pfx}-AMB.site2.exemple.test`,
    type: tPc.nom,
    statut: "stock",
  });

  // Importer un CSV EDR avec : 1 PC01 (CVE), 1 hors inventaire (CVE), 1 ambigue (CVE)
  const maintenant = new Date().toISOString();
  const csv = Buffer.from(
    "\ufeffid_edr;nom_hote;numero_serie;derniere_vue_le;cves;logiciels\r\n"
    + `${pfx}-M1;${pfx}-PC01;${pfx}-SN01;${maintenant};CVE-2026-98001;Navigateur Demo|12.0\r\n`
    + `${pfx}-M2;${pfx}-HORS-01;${pfx}-SN99;${maintenant};CVE-2026-98001;Navigateur Demo|12.0\r\n`
    + `${pfx}-M3;${pfx}-AMB;;${maintenant};CVE-2026-98001;\r\n`,
    "utf-8",
  );
  const nomSrc = `${pfx}-SRC`;
  const rAp = await req.post("/api/edr/import/apercu", {
    headers: { "X-Kikan-Request": "1" },
    multipart: {
      source_nom: nomSrc,
      confirmer_disparitions: "false",
      file: { name: "edr.csv", mimeType: "text/csv", buffer: csv },
    },
  });
  expect(rAp.status(), await rAp.text()).toBe(200);
  const ap = await rAp.json();
  const rImp = await req.post("/api/edr/import", {
    headers: { "X-Kikan-Request": "1" },
    multipart: {
      source_nom: nomSrc,
      confirmer_disparitions: "false",
      attendu: ap.empreinte,
      file: { name: "edr.csv", mimeType: "text/csv", buffer: csv },
    },
  });
  expect(rImp.status(), await rImp.text()).toBe(200);
  sourceId = (await rImp.json()).source.id;

  // Activer la source EDR avec types_materiel_suivis_ids vide d'abord
  const rReg = await req.put("/api/edr/reglages", {
    headers: { "X-Kikan-Request": "1" },
    data: { actif: true, types_materiel_suivis_ids: [] },
  });
  expect(rReg.status()).toBe(200);

  // Creer un ticket de correctif avec CVE-2026-98001
  const natures = await apiGet(req, "/tickets/natures");
  const natCor = natures.find((n) => n.suivi_correctif && n.actif);
  expect(natCor).toBeTruthy();
  const tk = await apiPost(req, "/tickets", {
    nature_code: natCor.code,
    titre: `${pfx} Correctif Navigateur Demo`,
    description: "Correctif fictif E3b",
    criticite: "haute",
  });
  ticketId = tk.id;
  const rAvis = await req.put(`/api/tickets/${ticketId}/correctif`, {
    headers: { "X-Kikan-Request": "1" },
    data: {
      titre: "Correctif Navigateur Demo (CVE-2026-98001)",
      analyse: "Analyse manuelle mentionnant CVE-2026-98001",
    },
  });
  expect(rAvis.status(), await rAvis.text()).toBe(200);

  await ctx.close();
});

test.afterAll(async ({ browser }) => {
  const ctx = await browser.newContext({ baseURL: BASE_URL, ignoreHTTPSErrors: true, storageState: SESSION_ADMIN });
  const req = ctx.request;
  if (sourceId) {
    await req.delete(`/api/edr/sources/${sourceId}`, { headers: { "X-Kikan-Request": "1" } }).catch(() => {});
  }
  if (reglagesInit) {
    await req.put("/api/edr/reglages", {
      headers: { "X-Kikan-Request": "1" },
      data: {
        actif: reglagesInit.actif,
        seuil_obsolescence_jours: reglagesInit.seuil_obsolescence_jours,
        types_materiel_suivis_ids: reglagesInit.types_materiel_suivis_ids || [],
      },
    }).catch(() => {});
  }
  await ctx.close();
});

test("ticket sans avis CERT-FR importe : 0 proposition et message explicite (vrai backend + captures)", async ({ page }) => {
  let appelsPropositions = 0;
  page.on("request", (req) => {
    if (req.url().includes("/correctif/propositions-edr") && req.method() === "GET") {
      appelsPropositions += 1;
    }
  });

  await page.goto(`/tickets/${ticketId}`);
  const encadre = page.getByRole("region", { name: "Propositions de la source EDR (à valider)" });
  await expect(encadre).toBeVisible();
  // Jamais charge automatiquement a l'ouverture du ticket
  expect(appelsPropositions).toBe(0);

  // Ouvrir l'encadre declenche la lecture reelle : pas d'avis CERT-FR importe -> message clair
  await encadre.locator("summary").click();
  await expect(encadre.getByText("Ce ticket n'a pas d'avis CERT-FR importé : il n'y a rien à comparer.")).toBeVisible();
  expect(appelsPropositions).toBe(1);

  await capturer(page, "ticket-sans-avis", 1280, encadre);
  await capturer(page, "ticket-sans-avis", 390, encadre);
});

test("couverture non configuree (1 seul lien), source desactivee et 503 a la lecture", async ({ page }) => {
  const pfx = `ZZ-TEST-E3B-${PASSAGE}`;

  // 1. 503 a la lecture : message dedie sans parler de selection ni d'enregistrement
  await page.route(`**/tickets/${ticketId}/correctif/propositions-edr*`, (route) =>
    route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "Journal occupe" }) }),
  );
  await page.goto(`/tickets/${ticketId}`);
  let encadre = page.getByRole("region", { name: "Propositions de la source EDR (à valider)" });
  await encadre.locator("summary").click();
  await expect(encadre.getByRole("alert")).toContainText("Le journal d'audit est occupé, la liste n'a pas pu être affichée. Réessayez.");
  await expect(encadre.getByRole("alert")).not.toContainText("sélection");
  await page.unroute(`**/tickets/${ticketId}/correctif/propositions-edr*`);

  // 2. Source desactivee entre-temps : affiche uniquement "La source EDR est désactivée."
  await page.route(`**/tickets/${ticketId}/correctif/propositions-edr*`, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ...construireReponsePropositions(pfx), source_active: false, propositions: [] }),
    }),
  );
  await encadre.getByRole("button", { name: "Réessayer" }).click();
  await expect(encadre.getByText("La source EDR est désactivée.")).toBeVisible();
  await expect(encadre.getByText("machines Kikan couvertes")).toHaveCount(0);
  await page.unroute(`**/tickets/${ticketId}/correctif/propositions-edr*`);

  // 3. Couverture non configuree : un seul lien vers Source EDR dans le bandeau, pas de lien en bas
  await page.route(`**/tickets/${ticketId}/correctif/propositions-edr*`, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(construireReponsePropositions(pfx, { couvertureConfiguree: false })),
    }),
  );
  await page.goto(`/tickets/${ticketId}`);
  encadre = page.getByRole("region", { name: "Propositions de la source EDR (à valider)" });
  await encadre.locator("summary").click();
  await expect(encadre.getByText("L'absence de correspondance ne veut pas dire que la machine est à l'abri.")).toBeVisible();
  const liens = encadre.getByRole("link", { name: "Choisissez les types de matériel suivis" });
  await expect(liens).toHaveCount(1);
  await expect(liens.first()).toHaveAttribute("href", "/parametres?theme=jetons&onglet=integrations#source-edr");

  await capturer(page, "couverture-non-configuree", 1280, encadre);
  await capturer(page, "couverture-non-configuree", 390, encadre);
  await page.unroute(`**/tickets/${ticketId}/correctif/propositions-edr*`);
});

test("reglage types suivis sur Source EDR + accessibilite et captures Integrations", async ({ page }) => {
  await page.goto("/parametres?theme=jetons&onglet=integrations#source-edr");
  const carte = page.getByRole("region", { name: "Source d'inventaire et de vulnérabilités (EDR)" });
  await expect(carte).toBeVisible();

  await expect(carte.getByLabel("Activer la source EDR")).toBeChecked();
  await expect(carte.getByLabel("Seuil machine ancienne / hors couverture (jours)")).toHaveValue("7");

  // Cocher "Ordinateur portable" uniquement (pas Ecran)
  const casePc = carte.getByLabel("Ordinateur portable", { exact: true });
  await casePc.check();
  await carte.getByRole("button", { name: "Enregistrer" }).click();
  await expect(page.getByText("Réglages de la source EDR enregistrés.")).toBeVisible();

  await page.locator(".toasts button").first().click().catch(() => {});
  await capturer(page, "source-edr", 1280, page.locator("#source-edr"), 1100);
  await capturer(page, "source-edr", 390, page.locator("#source-edr"));

  await verifierAxeEtThemes(page, "source-edr");
});

test("propositions EDR : selection visibles, ambiguite, hors inventaire, erreur 409/503, filtre sans perte, ajout + echec rechargement et accessibilite", async ({ page }) => {
  const pfx = `ZZ-TEST-E3B-${PASSAGE}`;
  let dejaAjoute = false;
  let echouerProchainGet = false;

  await page.route(`**/tickets/${ticketId}/correctif/propositions-edr?*`, (route) => {
    if (echouerProchainGet) {
      echouerProchainGet = false;
      return route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "Journal occupe" }) });
    }
    const url = new URL(route.request().url());
    const niveauFiltre = url.searchParams.get("niveau") || "";
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(construireReponsePropositions(pfx, { couvertureConfiguree: true, dejaAjoute, niveauFiltre })),
    });
  });

  await page.goto(`/tickets/${ticketId}`);
  const encadre = page.getByRole("region", { name: "Propositions de la source EDR (à valider)" });
  await encadre.locator("summary").click();
  await expect(encadre.getByText(`${pfx}-PC01`)).toBeVisible();

  // Mention de securite + texte ambiguite + badge hors inventaire + pas de repetition "hors couverture" en bas
  await expect(encadre.getByText("L'absence de correspondance ne veut pas dire que la machine est à l'abri.")).toBeVisible();
  await expect(encadre.getByText("Plusieurs appareils possibles : ajoutez-la à la main.")).toBeVisible();
  await expect(encadre.getByText("Hors inventaire Kikan")).toBeVisible();
  await expect(encadre.locator(".k-edr-prop-resume")).not.toContainText("hors couverture");

  // Machine ambigue non cochable
  const caseAmb = encadre.getByRole("checkbox", { name: `Sélectionner ${pfx}-AMB` });
  await expect(caseAmb).toBeDisabled();

  // Captures encadre ouvert avant ajout
  await capturer(page, "propositions-ouvert", 1280, encadre, 1050);
  await capturer(page, "propositions-ouvert", 390, encadre);

  // Changement de filtre : la liste reste rendue dans le DOM (pas de disparition de l'encadre)
  const btnFiltreCve = encadre.getByRole("button", { name: "CVE trouvée (3)" });
  await btnFiltreCve.click();
  await expect(encadre.getByText(`${pfx}-PC01`)).toBeVisible();
  await encadre.getByRole("button", { name: "Toutes (3)" }).click();

  // Tout selectionner (visibles) coche uniquement les 2 cochables (PC01 + HORS-01)
  await encadre.getByLabel("Tout sélectionner (visibles)").check();
  const btnAjouter = encadre.getByRole("button", { name: "Ajouter la sélection (2)" });
  await expect(btnAjouter).toBeEnabled();

  // Erreur 409 puis 503 simulees : message clair, selection gardee intacte,
  // et clic sur "Recharger la liste" efface le message d'erreur au succes du rechargement.
  for (const [statut, detail, texteAttendu] of [
    [409, "La liste des appareils vient de changer : rechargez le ticket", "La liste des appareils vient de changer"],
    [503, "Journal occupe", "Votre sélection est conservée"],
  ]) {
    await page.route(`**/tickets/${ticketId}/correctif/propositions-edr/ajouter`, (route) =>
      route.fulfill({ status: statut, contentType: "application/json", body: JSON.stringify({ detail }) }),
    );
    await btnAjouter.click();
    await expect(encadre.getByRole("alert")).toContainText(texteAttendu);
    await expect(encadre.getByRole("button", { name: "Ajouter la sélection (2)" })).toBeEnabled();
    await page.unroute(`**/tickets/${ticketId}/correctif/propositions-edr/ajouter`);

    await encadre.getByRole("button", { name: "Recharger la liste" }).click();
    await expect(encadre.getByText(`${pfx}-PC01`)).toBeVisible();
    await expect(encadre.getByRole("alert")).toHaveCount(0);
    await expect(encadre.getByRole("button", { name: "Ajouter la sélection (2)" })).toBeEnabled();
  }

  // Ajout reussi suivi d'un rechargement 503 en echec :
  // "2 appareils ajoutés au ticket." reste visible AU-DESSUS de l'erreur 503 de lecture.
  await page.route(`**/tickets/${ticketId}/correctif/propositions-edr/ajouter`, async (route) => {
    await apiPost(page.request, `/tickets/${ticketId}/correctif/appareils`, { asset_ids: [pc01Id] });
    await apiPost(page.request, `/tickets/${ticketId}/correctif/appareils`, { libelle: `${pfx}-HORS-01` });
    dejaAjoute = true;
    echouerProchainGet = true;
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ajoutes: 2, deja_presents: 0, lignes: [1, 2], ignores: [] }),
    });
  });
  await btnAjouter.click();
  await expect(encadre.getByText("2 appareils ajoutés au ticket.")).toBeVisible();
  await expect(encadre.getByRole("alert")).toContainText("Le journal d'audit est occupé, la liste n'a pas pu être affichée. Réessayez.");

  // Reessayer reussit : lignes marquees "Deja sur le ticket" et erreur effacee
  await encadre.getByRole("button", { name: "Réessayer" }).click();
  await expect(encadre.getByRole("alert")).toHaveCount(0);
  await expect(encadre.getByText("Déjà sur le ticket")).toHaveCount(2);
  await expect(encadre.getByRole("checkbox", { name: `Sélectionner ${pfx}-PC01` })).toBeDisabled();

  // AppareilsCorrectif a bien ete rafraichi avec PC01 et HORS-01
  const blocAppareils = page.getByRole("region", { name: "Appareils concernés" });
  await expect(blocAppareils.getByText(`${pfx}-PC01`)).toBeVisible();
  await expect(blocAppareils.getByText(`${pfx}-HORS-01`)).toBeVisible();

  await capturer(page, "propositions-ajout", 1280, encadre, 1050);
  await capturer(page, "propositions-ajout", 390, encadre);

  // Accessibilite axe-core + clair/sombre + 1280/390/320 px sur le ticket correctif ouvert
  await verifierAxeEtThemes(page, "ticket-correctif-propositions-edr");
  await page.unroute(`**/tickets/${ticketId}/correctif/propositions-edr*`);
});

test("focus clavier conserve pendant et apres chargement des filtres et de la pagination (aria-disabled)", async ({ page }) => {
  const pfx = `ZZ-TEST-E3B-${PASSAGE}`;
  let appels = 0;
  let bloquerProchain = false;
  let signalerRequeteRecue = null;
  let debloquerReponse = null;

  await page.route(`**/tickets/${ticketId}/correctif/propositions-edr?*`, async (route) => {
    appels += 1;
    const url = new URL(route.request().url());
    const niveauFiltre = url.searchParams.get("niveau") || "";
    const pageDemandee = Number(url.searchParams.get("page") || "1");
    if (bloquerProchain) {
      bloquerProchain = false;
      const attente = new Promise((resolve) => {
        debloquerReponse = resolve;
      });
      if (signalerRequeteRecue) {
        const fn = signalerRequeteRecue;
        signalerRequeteRecue = null;
        fn();
      }
      await attente;
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(construireReponsePropositions(pfx, {
        couvertureConfiguree: true,
        niveauFiltre,
        page: pageDemandee,
        parPage: 2,
      })),
    });
  });

  await page.goto(`/tickets/${ticketId}`);
  const encadre = page.getByRole("region", { name: "Propositions de la source EDR (à valider)" });
  await encadre.locator("summary").click();
  await expect(encadre.getByText("Page 1 / 2")).toBeVisible();
  expect(appels).toBe(1);

  // 1. Filtre "CVE trouvée" au clavier : focus conserve pendant et apres le chargement,
  // et une nouvelle activation clavier pendant le chargement ne declenche pas de 2e requete.
  const btnFiltreCve = encadre.getByRole("button", { name: "CVE trouvée (3)" });
  const requeteFiltreRecue = new Promise((resolve) => { signalerRequeteRecue = resolve; });
  bloquerProchain = true;

  await btnFiltreCve.focus();
  await expect(btnFiltreCve).toBeFocused();
  await page.keyboard.press("Enter");
  await requeteFiltreRecue;
  await expect(encadre.getByText("Actualisation…")).toBeVisible();

  // Pendant le chargement : aria-disabled="true", pas disabled natif, focus toujours sur le bouton
  await expect(btnFiltreCve).toHaveAttribute("aria-disabled", "true");
  await expect(btnFiltreCve).toBeFocused();

  // Activation clavier pendant le chargement : aucune 2e requete
  await page.keyboard.press("Enter");
  await page.keyboard.press("Space");
  expect(appels).toBe(2);

  // Fin du chargement : focus toujours sur le bouton filtre
  debloquerReponse();
  await expect(encadre.getByText("Actualisation…")).toHaveCount(0);
  await expect(btnFiltreCve).toHaveAttribute("aria-pressed", "true");
  await expect(btnFiltreCve).not.toHaveAttribute("aria-disabled", "true");
  await expect(btnFiltreCve).toBeFocused();

  // 2. Pagination "Page suivante" au clavier (page 1 -> page 2 derniere) :
  // focus conserve pendant le chargement, pas de 2e requete pendant le chargement,
  // puis deplace sur l'indicateur de page quand "Page suivante" devient indisponible.
  const btnSuivante = encadre.getByRole("button", { name: "Page suivante" });
  const indicateurPage = encadre.locator(".k-edr-prop-pagination span");
  const requetePageRecue = new Promise((resolve) => { signalerRequeteRecue = resolve; });
  bloquerProchain = true;

  await btnSuivante.focus();
  await expect(btnSuivante).toBeFocused();
  await page.keyboard.press("Enter");
  await requetePageRecue;
  await expect(encadre.getByText("Actualisation…")).toBeVisible();

  await expect(btnSuivante).toHaveAttribute("aria-disabled", "true");
  await expect(btnSuivante).toBeFocused();

  // Activation clavier pendant le chargement : aucune 2e requete
  await page.keyboard.press("Enter");
  await page.keyboard.press("Space");
  expect(appels).toBe(3);

  // Fin du chargement : page 2/2, "Page suivante" devient disabled, focus deplace sur l'indicateur
  debloquerReponse();
  await expect(encadre.getByText("Page 2 / 2")).toBeVisible();
  await expect(btnSuivante).toBeDisabled();
  await expect(indicateurPage).toBeFocused();

  await page.unroute(`**/tickets/${ticketId}/correctif/propositions-edr*`);
});

test("E4b critere 4 : PropositionsEdr affiche non lue quand etat_cves vaut non_lue (pas 0)", async ({ page }) => {
  const pfx = `ZZ-TEST-E4B-${PASSAGE}`;
  await page.route(`**/tickets/${ticketId}/correctif/propositions-edr*`, (route) => {
    const corps = construireReponsePropositions(pfx);
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ...corps,
        etat_cves: "non_lue",
        etat_logiciels: "lue",
        nb_concerne_cve: 0,
        nb_a_verifier_produit: 0,
        total_propositions: 0,
        propositions: [],
      }),
    });
  });

  try {
    await page.goto(`/tickets/${ticketId}`);
    const encadre = page.locator(".k-edr-prop-carte");
    await encadre.locator("summary").click();
    const btnCveNonLue = encadre.getByRole("button", { name: "CVE trouvée (non lue)" });
    await expect(btnCveNonLue).toBeVisible();
    await expect(encadre.getByText("CVE : non lues")).toBeVisible();
    await expect(encadre.getByRole("button", { name: "CVE trouvée (0)" })).toHaveCount(0);
    await btnCveNonLue.click();
    await expect(encadre.getByText("Les CVE n'ont pas été lues lors de la dernière synchronisation.")).toBeVisible();
    await expect(encadre.getByText("Aucune proposition EDR pour ce filtre.")).toHaveCount(0);
  } finally {
    await page.unroute(`**/tickets/${ticketId}/correctif/propositions-edr*`);
  }
});
