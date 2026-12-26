/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (DeepSeek).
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

// Parametrage > Support (Tickets et PDF) : les champs et Enregistrer attendent la fin du chargement ; une saisie
// apres un chargement lent reste en place, y compris apres un depot de logo, et un chargement en echec ne peut pas
// enregistrer les valeurs par defaut.
// Aucune ecriture n'atteint le serveur : les reglages de la pile de test restent intacts.
import { expect, test } from "@playwright/test";

const REGLAGES = "**/api/parametres/tickets";
const CLOTURE = /Clôture automatique après résolution/;
const PDF = "**/api/parametres/pdf";
const LOGO = "**/api/parametres/pdf/logo";
const LOGO_PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=";

async function retenirReglages(page, temoins) {
  let liberer;
  const attente = new Promise((resolve) => { liberer = resolve; });
  await page.route(REGLAGES, async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const reponse = await route.fetch();
    await attente;
    await route.fulfill({ response: reponse, json: { ...(await reponse.json()), ...temoins } });
  });
  return liberer;
}

async function retenirPdf(page, temoins) {
  let liberer;
  const attente = new Promise((resolve) => { liberer = resolve; });
  await page.route(PDF, async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const reponse = await route.fetch();
    await attente;
    await route.fulfill({ response: reponse, json: { ...(await reponse.json()), ...temoins } });
  });
  return liberer;
}

test("Support > Tickets : chargement retarde, champs indisponibles puis saisie conservee", async ({ page }) => {
  const liberer = await retenirReglages(page, { cloture_auto_jours: 12 });
  await page.goto("/parametres?onglet=tickets");

  const cloture = page.getByLabel(CLOTURE);
  const enregistrer = page.getByRole("button", { name: "Enregistrer" });
  await expect(page.locator('[role="status"].skeleton')).toBeVisible();
  await expect(cloture).toHaveCount(0);
  await expect(enregistrer).toHaveCount(0);

  // Le chargement dure : les champs restent indisponibles et rien ne peut partir.
  await page.waitForTimeout(500);
  await expect(cloture).toHaveCount(0);
  await expect(enregistrer).toHaveCount(0);

  liberer();
  await expect(cloture).toHaveValue("12");
  await expect(enregistrer.first()).toBeDisabled();
  await cloture.fill("42");
  await expect(cloture).toHaveValue("42");
  await expect(enregistrer.first()).toBeEnabled();

  await page.waitForTimeout(500);
  await expect(cloture).toHaveValue("42");
});

test("Support > Tickets : chargement en echec, erreur affichee et aucun enregistrement", async ({ page }) => {
  await page.route(REGLAGES, (route) => route.request().method() === "GET"
    ? route.fulfill({ status: 500, json: { detail: "Panne fictive" } })
    : route.abort());
  const ecritures = [];
  page.on("request", (r) => {
    if (["PUT", "POST", "PATCH"].includes(r.method()) && r.url().includes("/api/parametres/tickets")) ecritures.push(r.url());
  });

  await page.goto("/parametres?onglet=tickets");
  await expect(page.getByText("Panne fictive")).toBeVisible();
  await expect(page.getByLabel(CLOTURE)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Enregistrer" })).toHaveCount(0);
  await expect(page.locator('[role="status"].skeleton')).toBeVisible();

  await page.waitForTimeout(300);
  expect(ecritures).toEqual([]);
});

test("Support > PDF : chargement retarde, saisie conservee apres un depot de logo", async ({ page }) => {
  await page.route(LOGO, (route) => {
    if (route.request().method() === "GET") return route.fulfill({ status: 200, contentType: "image/png", body: Buffer.from(LOGO_PNG, "base64") });
    if (route.request().method() === "POST") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ detail: "ok" }) });
    return route.abort();
  });
  const liberer = await retenirPdf(page, { organisation: "ZZ-TEST Organisation" });
  await page.goto("/parametres?onglet=pdf");

  const organisation = page.getByLabel(/Nom de l'organisation/);
  const enregistrer = page.getByRole("button", { name: "Enregistrer" });
  await expect(page.locator('[role="status"].skeleton')).toBeVisible();
  await expect(organisation).toHaveCount(0);
  await expect(enregistrer).toHaveCount(0);

  await page.waitForTimeout(500);
  await expect(organisation).toHaveCount(0);
  liberer();
  await expect(organisation).toHaveValue("ZZ-TEST Organisation");
  await expect(enregistrer).toBeDisabled();

  await organisation.fill("ZZ-TEST Saisie");
  await expect(organisation).toHaveValue("ZZ-TEST Saisie");
  await expect(enregistrer).toBeEnabled();
  await page.locator('input[type="file"]').setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: Buffer.from(LOGO_PNG, "base64") });
  await expect(page.getByText("Logo enregistré.")).toBeVisible();
  await expect(organisation).toHaveValue("ZZ-TEST Saisie");
  await expect(enregistrer).toBeEnabled();

  await page.waitForTimeout(500);
  await expect(organisation).toHaveValue("ZZ-TEST Saisie");
});

test("Support > PDF : chargement en echec, erreur affichee et aucun enregistrement", async ({ page }) => {
  await page.route(PDF, (route) => route.request().method() === "GET"
    ? route.fulfill({ status: 500, json: { detail: "Panne fictive PDF" } })
    : route.abort());
  const ecritures = [];
  page.on("request", (r) => {
    if (["PUT", "POST", "PATCH"].includes(r.method()) && r.url().includes("/api/parametres/pdf")) ecritures.push(r.url());
  });

  await page.goto("/parametres?onglet=pdf");
  await expect(page.getByText("Panne fictive PDF")).toBeVisible();
  await expect(page.getByLabel(/Nom de l'organisation/)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Enregistrer" })).toHaveCount(0);
  await expect(page.locator('[role="status"].skeleton')).toBeVisible();

  await page.waitForTimeout(300);
  expect(ecritures).toEqual([]);
});

test("Support > PDF : logo enregistre illisible, textes modifiables et depot de logo disponible", async ({ page }) => {
  await page.route(PDF, async (route) => {
    if (route.request().method() !== "GET") return route.abort();
    const reponse = await route.fetch();
    await route.fulfill({ response: reponse, json: { ...(await reponse.json()), logo: true } });
  });
  await page.route(LOGO, (route) => route.request().method() === "GET"
    ? route.fulfill({ status: 500, contentType: "text/plain", body: "Logo illisible" })
    : route.abort());
  await page.goto("/parametres?onglet=pdf");

  await expect(page.getByText("Logo illisible")).toBeVisible();
  const organisation = page.getByLabel(/Nom de l'organisation/);
  await expect(organisation).toBeEditable();
  await organisation.fill("ZZ-TEST Texte modifiable");
  await expect(organisation).toHaveValue("ZZ-TEST Texte modifiable");
  await expect(page.getByText("Déposer un logo (PNG ou JPEG)…")).toBeVisible();
  await expect(page.locator('input[type="file"]')).toHaveCount(1);
  await expect(page.locator('[role="status"].skeleton')).toHaveCount(0);
});
