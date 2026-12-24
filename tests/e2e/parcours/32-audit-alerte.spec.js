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
 */

// Ecran de l'alerte d'audit : bandeaux de la file d'attente sur le panneau Recus. L'etat de la file est simule dans le
// navigateur (donnees fictives) : le serveur est couvert par tests/audit_attente_check.py, dont les refus 401 et 403.
import { expect, test } from "@playwright/test";
import { PASSAGE, apiPost, seConnecter } from "../lib/session.js";

const DATE = "2027-01-12T09:12:00Z";
const CALME = { en_attente: 0, plus_ancienne: null, perdues: 0, derniere_perte: null, alterees: 0 };
const ETATS = {
  calme: {},
  attente: { en_attente: 9, plus_ancienne: DATE },
  perdues: { perdues: 2, derniere_perte: "2027-01-12T03:41:00Z" },
  alterees: { alterees: 3 },
  cumul: { en_attente: 4, plus_ancienne: DATE, perdues: 1, derniere_perte: DATE, alterees: 2 },
};
const RAPPORT = { statut: "ok", total: 1284, chainees: 1284, non_chainees_avant: 0, ancres_purge: 0 };

const panneau = (page) => page.locator('section[aria-labelledby="titre-recus-assistant"]');
const bandeaux = (page) => panneau(page).locator(".k-alerte-attente");
const verifier = (page) => panneau(page).getByRole("button", { name: "Vérifier la chaîne" });

async function simuler(page, attente) {
  await page.route("**/api/audit/integrite", (route) => route.fulfill({ json: { ...RAPPORT, attente: { ...CALME, ...attente } } }));
  await page.goto("/journal");
  await expect(panneau(page).getByText("Chaîne vérifiée")).toBeVisible();
}

test("C1 : rien a signaler, aucun bandeau", async ({ page }) => {
  await simuler(page, ETATS.calme);
  await expect(bandeaux(page)).toHaveCount(0);
});

test("C2 : entrees en attente annoncees avec leur date UTC", async ({ page }) => {
  await simuler(page, ETATS.attente);
  await expect(bandeaux(page)).toHaveCount(1);
  await expect(panneau(page).getByRole("status").filter({ hasText: "9 entrées en attente" })).toContainText("12/01/2027 à 09:12 UTC");
});

test("C3 : entrees perdues en alerte", async ({ page }) => {
  await simuler(page, ETATS.perdues);
  await expect(panneau(page).getByRole("alert")).toContainText("2 entrées du journal d'audit sont perdues");
  await expect(panneau(page).getByRole("alert")).toContainText("En attente d'écriture : 0.");
});

test("C4 : lignes modifiees en base en alerte", async ({ page }) => {
  await simuler(page, ETATS.alterees);
  await expect(panneau(page).getByRole("alert")).toContainText("3 lignes en attente ont été modifiées en base");
});

test("C5 : un bandeau par cause, dans l'ordre", async ({ page }) => {
  await simuler(page, ETATS.cumul);
  await expect(bandeaux(page).locator("strong")).toHaveText([/perdue/, /modifiées en base/, /en attente d'écriture/]);
  await expect(panneau(page).getByText("En attente d'écriture : 0.")).toHaveCount(0);
});

test("C6 : un compte sans role informatique ne voit rien et ne demande rien", async ({ page, browser }) => {
  const identifiants = { username: `e2e-alerte-rh-${PASSAGE.toLowerCase()}`, password: `E2e-${PASSAGE}-motdepasse-Aa1` };
  await apiPost(page.request, "/auth/accounts", { ...identifiants, role: "rh", portee_globale: true, nom_affiche: "RH essai" });
  const contexte = await browser.newContext({ storageState: { cookies: [], origins: [] }, ignoreHTTPSErrors: true,
    baseURL: test.info().project.use.baseURL, locale: "fr-FR" });
  const rh = await contexte.newPage();
  const appels = [];
  rh.on("request", (requete) => { if (new URL(requete.url()).pathname.startsWith("/api/audit")) appels.push(requete.url()); });
  await seConnecter(rh, identifiants);
  await expect(rh.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
  await rh.goto("/journal");
  await expect(rh.getByRole("heading", { name: "Page introuvable" })).toBeVisible();
  await rh.waitForLoadState("networkidle");
  await expect(rh.locator(".k-alerte-attente")).toHaveCount(0);
  expect(appels).toEqual([]);
  expect((await rh.request.get("/api/audit/integrite")).status()).toBe(403);
  await contexte.close();
});

test("C7 : base indisponible, l'ancien etat disparait au profit de l'erreur", async ({ page }) => {
  await simuler(page, ETATS.cumul);
  await page.unroute("**/api/audit/integrite");
  await page.route("**/api/audit/integrite", (route) => route.fulfill({ status: 500, body: "Internal Server Error" }));
  await verifier(page).click();
  await expect(bandeaux(page)).toHaveCount(0);
  await expect(panneau(page).getByRole("alert")).toHaveText("L'état du journal n'a pas pu être vérifié.");
  await expect(panneau(page).getByText("Chaîne vérifiée")).toHaveCount(0);
});

test("une date de perte absente n'empeche pas la page de s'afficher", async ({ page }) => {
  await simuler(page, { perdues: 2 });
  await expect(panneau(page).getByRole("alert")).toContainText("Dernière perte : écriture impossible");
  await expect(page.getByRole("heading", { name: "Journal d'audit", level: 1 })).toBeVisible();
});

test("le bouton est desactive pendant la verification", async ({ page }) => {
  await simuler(page, ETATS.calme);
  let repondre;
  const attente = new Promise((resoudre) => { repondre = resoudre; });
  await page.unroute("**/api/audit/integrite");
  await page.route("**/api/audit/integrite", async (route) => {
    await attente;
    await route.fulfill({ json: { ...RAPPORT, attente: CALME } });
  });
  await verifier(page).click();
  await expect(panneau(page).getByRole("button", { name: "Vérification en cours..." })).toBeDisabled();
  repondre();
  await expect(verifier(page)).toBeEnabled();
});

test("ton de chaque bandeau : pertes et lignes modifiees en danger, attente en information", async ({ page }) => {
  await simuler(page, ETATS.cumul);
  await expect(bandeaux(page)).toHaveClass([/\bdanger\b/, /\bdanger\b/, /\binfo\b/]);
});

// La barre du haut est collante : un point masque par elle ne rend pas l'element vise.
const visible = (element) => element.evaluate((noeud) => {
  const { x, y, width, height } = noeud.getBoundingClientRect();
  return noeud.contains(document.elementFromPoint(x + width / 2, y + height / 2));
});

// Captures seulement : la liste des recus depend des parcours joues avant, qui l'allongent au-dela de la fenetre.
const RECUS_FICTIFS = [
  { id: 2, ts: "2027-01-12T09:14:00", actor: "api:Assistant DEMO", action: "api_users_simulation", status: 200,
    chaine_empreinte: "b7c1d2e3f4a5", chaine_precedent: "a1f09c8e7d6b" },
  { id: 1, ts: "2027-01-12T09:12:00", actor: "api:Assistant DEMO", action: "api_entites_lues", status: 200,
    chaine_empreinte: "a1f09c8e7d6b", chaine_precedent: "90e8d7c6b5a4" },
];

const simulerRecus = (page) => page.route(
  (url) => url.pathname === "/api/audit" && url.searchParams.get("assistant") === "true",
  (route) => route.fulfill({ json: RECUS_FICTIFS, headers: { "X-Total-Count": String(RECUS_FICTIFS.length) } }),
);

for (const theme of ["light", "dark"]) {
  for (const largeur of [360, 1280]) {
    test(`captures des etats, ${theme}, ${largeur} px`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: theme });
      // Assez haute pour que le panneau tienne sans defiler : sinon la barre collante masque son titre et son bouton.
      await page.setViewportSize({ width: largeur, height: 2600 });
      for (const [nom, attente] of Object.entries(ETATS)) {
        await page.unrouteAll();
        await simulerRecus(page);
        await simuler(page, attente);
        await panneau(page).screenshot({ path: `${process.env.KIKAN_E2E_SORTIE || "sortie"}/alerte-audit/${nom}-${theme}-${largeur}.png` });
        expect(await visible(page.locator("#titre-recus-assistant")), `titre masque (${nom})`).toBe(true);
        expect(await visible(verifier(page)), `bouton masque (${nom})`).toBe(true);
        expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
      }
    });
  }
}
