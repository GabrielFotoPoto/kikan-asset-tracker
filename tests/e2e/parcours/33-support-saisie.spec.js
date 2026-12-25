/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (DeepSeek).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

// Parametrage > Support > Tickets : les champs et Enregistrer attendent la fin du chargement ; une saisie
// apres un chargement lent reste en place et un chargement en echec ne peut pas enregistrer les valeurs par defaut.
// Aucune ecriture n'atteint le serveur : les reglages de la pile de test restent intacts.
import { expect, test } from "@playwright/test";

const REGLAGES = "**/api/parametres/tickets";
const CLOTURE = /Clôture automatique après résolution/;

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
