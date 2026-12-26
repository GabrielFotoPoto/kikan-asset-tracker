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
  await apiPost(req, "/assets", {
    identifiant_interne: `${pfx}-PC01`,
    numero_serie: `${pfx}-SN01`,
    type: tPc.nom,
    statut: "stock",
  });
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

test("chargement a la demande et couverture non configuree (lien Source EDR)", async ({ page }) => {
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

  // Ouvrir l'encadre declenche la lecture
  await encadre.locator("summary").click();
  await expect(encadre.getByText("Aucune correspondance ne veut pas dire que la machine est à l'abri.")).toBeVisible();
  expect(appelsPropositions).toBe(1);

  // Couverture non configuree : aucun chiffre faux, lien vers Source EDR
  const lien = encadre.getByRole("link", { name: "Choisissez les types de matériel suivis" }).first();
  await expect(lien).toBeVisible();
  await expect(lien).toHaveAttribute("href", "/parametres?theme=jetons&onglet=integrations#source-edr");

  await capturer(page, "couverture-non-configuree", 1280, encadre);
  await capturer(page, "couverture-non-configuree", 390, encadre);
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

test("propositions EDR : selection visibles, ambiguite, hors inventaire, erreur 503, ajout et accessibilite", async ({ page }) => {
  const pfx = `ZZ-TEST-E3B-${PASSAGE}`;
  await page.goto(`/tickets/${ticketId}`);
  const encadre = page.getByRole("region", { name: "Propositions de la source EDR (à valider)" });
  await encadre.locator("summary").click();
  await expect(encadre.getByText(`${pfx}-PC01`)).toBeVisible();

  // Mention de securite + texte ambiguite + badge hors inventaire
  await expect(encadre.getByText("Aucune correspondance ne veut pas dire que la machine est à l'abri.")).toBeVisible();
  await expect(encadre.getByText("Plusieurs appareils possibles : ajoutez-la à la main.")).toBeVisible();
  await expect(encadre.getByText("Hors inventaire Kikan")).toBeVisible();

  // Machine ambigue non cochable
  const caseAmb = encadre.getByRole("checkbox", { name: `Sélectionner ${pfx}-AMB` });
  await expect(caseAmb).toBeDisabled();

  // Captures encadre ouvert avant ajout
  await capturer(page, "propositions-ouvert", 1280, encadre, 1050);
  await capturer(page, "propositions-ouvert", 390, encadre);

  // Tout selectionner (visibles) coche uniquement les 2 cochables (PC01 + HORS-01)
  await encadre.getByLabel("Tout sélectionner (visibles)").check();
  const btnAjouter = encadre.getByRole("button", { name: "Ajouter la sélection (2)" });
  await expect(btnAjouter).toBeEnabled();

  // Erreur 503 simulee : message clair, selection gardee intacte
  await page.route(`**/tickets/${ticketId}/correctif/propositions-edr/ajouter`, (route) =>
    route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "Journal occupe" }) }),
  );
  await btnAjouter.click();
  await expect(encadre.getByRole("alert")).toContainText("Votre sélection est conservée");
  await expect(encadre.getByRole("button", { name: "Ajouter la sélection (2)" })).toBeEnabled();
  await page.unroute(`**/tickets/${ticketId}/correctif/propositions-edr/ajouter`);

  // Ajout reel : 2 appareils ajoutes, liste appareils actualisee, marques "Deja sur le ticket"
  await btnAjouter.click();
  await expect(encadre.getByText("2 appareils ajoutés au ticket.")).toBeVisible();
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
});
