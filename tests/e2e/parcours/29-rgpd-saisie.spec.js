/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

// Ecran RGPD : le chargement des reglages ne doit ni ecraser une saisie, ni laisser enregistrer des valeurs par defaut.
// Aucune ecriture n'atteint le serveur : les reglages de la pile de test restent intacts.
import { expect, test } from "@playwright/test";

const REGLAGES = "**/api/rgpd/retention";

function compterEcritures(page) {
  const ecritures = [];
  page.on("request", (r) => { if (r.method() === "PUT" && r.url().endsWith("/api/rgpd/retention")) ecritures.push(r.url()); });
  return ecritures;
}

// Retient la réponse des réglages jusqu'à l'appel de la fonction rendue ; les valeurs témoins prouvent qu'elle a bien été appliquée.
async function retenirReglages(page, temoins) {
  let liberer;
  const attente = new Promise((resolve) => { liberer = resolve; });
  await page.route(REGLAGES, async (route) => {
    const reponse = await route.fetch();
    await attente;
    await route.fulfill({ response: reponse, json: { ...(await reponse.json()), ...temoins } });
  });
  return liberer;
}

test("RGPD : une durée saisie pendant le chargement est conservée", async ({ page }) => {
  const liberer = await retenirReglages(page, { delai_grace_jours: 17 });
  await page.goto("/rgpd");

  const duree = page.getByLabel("Conservation après sortie (mois)");
  const enregistrer = duree.locator("xpath=ancestor::form").getByRole("button", { name: /^Enregistrer/ });
  await duree.fill("7");
  await expect(enregistrer).toBeDisabled();

  liberer();
  await expect(page.getByLabel(/Délai de grâce/)).toHaveValue("17");
  await expect(duree).toHaveValue("7");
  await expect(enregistrer).toBeEnabled();
});

test("RGPD : la trace d'une reprise saisie pendant le chargement est conservée, la durée appliquée reste affichée", async ({ page }) => {
  const liberer = await retenirReglages(page, { retention_reprise_audit_appliquee_mois: 33 });
  await page.goto("/rgpd");

  const trace = page.getByLabel(/Trace d'une reprise/);
  await trace.fill("24");
  liberer();
  await expect(page.getByText("Durée appliquée : 33 mois.")).toBeVisible();
  await expect(trace).toHaveValue("24");
});

test("RGPD : après un chargement en échec, rien ne peut être enregistré", async ({ page }) => {
  await page.route(REGLAGES, (route) => route.request().method() === "GET"
    ? route.fulfill({ status: 500, json: { detail: "Panne fictive" } })
    : route.abort());
  const ecritures = compterEcritures(page);
  await page.goto("/rgpd");
  await expect(page.getByText("Panne fictive")).toBeVisible();

  const duree = page.getByLabel("Conservation après sortie (mois)");
  await expect(duree.locator("xpath=ancestor::form").getByRole("button", { name: /^Enregistrer/ })).toBeDisabled();
  await duree.press("Enter");
  await duree.press("Control+Enter");
  // La soumission forcee contourne le bouton : la garde de l'ecran doit aussi l'arreter.
  await duree.evaluate((champ) => champ.form.requestSubmit());
  await page.waitForTimeout(500);
  expect(ecritures).toEqual([]);
});
