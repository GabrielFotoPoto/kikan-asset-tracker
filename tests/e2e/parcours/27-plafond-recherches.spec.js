/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

// Lot 3a (critere C8) : reponse 429 sur /api/palette dans le formulaire de ticket et la palette Ctrl K.
// Verifie le message FR/EN (avec Retry-After et repli sans en-tete), la saisie intacte et l'absence d'erreur non geree.
import { expect, test } from "@playwright/test";

test("plafond de recherches (C8) : 429 dans le formulaire de ticket et Ctrl K en FR, saisie intacte", async ({ page }) => {
  const erreursPage = [];
  page.on("pageerror", (e) => erreursPage.push(e.message));

  await page.goto("/tickets");
  await expect(page.getByRole("heading", { name: "Tickets", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Nouveau ticket…" }).click();

  const saisie = page.getByRole("dialog", { name: "Nouveau ticket" });
  const titre = saisie.getByLabel("Titre");
  const salarie = saisie.getByLabel("Salarié");
  await titre.fill("Ticket fictif DEMO-429");

  let retryAfter = "42";
  await page.route("**/api/palette", (route) => {
    const headers = { "content-type": "application/json" };
    if (retryAfter) headers["retry-after"] = retryAfter;
    return route.fulfill({
      status: 429,
      headers,
      body: JSON.stringify({ detail: "Trop de recherches" }),
    });
  });

  await salarie.fill("DEMO");
  await expect(saisie.locator("[role=status]").filter({ hasText: "Trop de recherches, réessayez dans 42 s" })).toBeVisible();
  await expect(salarie).toHaveValue("DEMO");
  await expect(titre).toHaveValue("Ticket fictif DEMO-429");

  // Repli sans en-tete Retry-After sur une nouvelle frappe.
  retryAfter = "";
  await salarie.fill("DEMO-2");
  await expect(saisie.locator("[role=status]").filter({ hasText: "Trop de recherches, réessayez dans un instant" })).toBeVisible();
  await expect(salarie).toHaveValue("DEMO-2");

  // Fermer la feuille de ticket puis verifier la palette Ctrl K.
  await page.keyboard.press("Escape");
  await expect(saisie).toHaveCount(0);

  retryAfter = "42";
  await page.keyboard.press("Control+k");
  const palette = page.locator("dialog.palette");
  await expect(palette).toBeVisible();
  const champPalette = palette.getByRole("combobox");
  await champPalette.fill("DEMO");
  await expect(palette.locator(".palette-vide")).toHaveText("Trop de recherches, réessayez dans 42 s");
  await expect(champPalette).toHaveValue("DEMO");

  retryAfter = "";
  await champPalette.fill("DEMO-2");
  await expect(palette.locator(".palette-vide")).toHaveText("Trop de recherches, réessayez dans un instant");
  await expect(champPalette).toHaveValue("DEMO-2");

  expect(erreursPage).toEqual([]);
});

test("plafond de recherches (C8) : 429 en anglais (en-GB) dans le formulaire de ticket et Ctrl K", async ({ page }) => {
  const erreursPage = [];
  page.on("pageerror", (e) => erreursPage.push(e.message));

  await page.route("**/api/branding", async (route) => {
    const rep = await route.fetch();
    const corps = await rep.json();
    await route.fulfill({ response: rep, json: { ...corps, langue: "en" } });
  });
  await page.route("**/api/palette", (route) => route.fulfill({
    status: 429,
    headers: { "content-type": "application/json", "retry-after": "15" },
    body: JSON.stringify({ detail: "Too many searches" }),
  }));

  await page.goto("/tickets");
  await expect(page.getByRole("heading", { name: "Tickets", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "New ticket..." }).click();

  const saisie = page.getByRole("dialog", { name: "New ticket" });
  const salarie = saisie.getByLabel("Employee");
  await salarie.fill("DEMO");
  await expect(saisie.locator("[role=status]").filter({ hasText: "Too many searches, try again in 15 s" })).toBeVisible();
  await expect(salarie).toHaveValue("DEMO");

  await page.keyboard.press("Escape");
  await expect(saisie).toHaveCount(0);

  await page.keyboard.press("Control+k");
  const palette = page.locator("dialog.palette");
  await expect(palette).toBeVisible();
  const champPalette = palette.getByRole("combobox");
  await champPalette.fill("DEMO");
  await expect(palette.locator(".palette-vide")).toHaveText("Too many searches, try again in 15 s");
  await expect(champPalette).toHaveValue("DEMO");

  expect(erreursPage).toEqual([]);
});
