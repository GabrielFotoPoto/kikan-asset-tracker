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

// Parcours des etats vides illustres (charte Nuit, lot A2) : illustration SVG en ligne cachee des lecteurs d'ecran,
// titre, phrase explicative, au plus une action de sortie, aucun style en ligne, pas de debordement a 320 px.
import { expect, test } from "@playwright/test";
import { PASSAGE, apiPost } from "../lib/session.js";

test("utilisateurs : etat vide illustre apres recherche sans resultat, action unique et reinitialisation", async ({ page }) => {
  await apiPost(page.request, "/users", {
    nom: "Vide",
    prenom: `Test${PASSAGE}`,
    matricule: `VIDE-${PASSAGE}`,
    email: `vide.${PASSAGE.toLowerCase()}@exemple.test`,
  });

  await page.goto("/utilisateurs");
  await expect(page.getByRole("table", { name: /Salariés, page affichée/ })).toBeVisible();

  await page.getByLabel("Rechercher un salarié").fill("zzz-aucun-salarie-a2");

  const vide = page.locator(".state-empty.k-vide");
  await expect(vide).toBeVisible();
  const illu = vide.locator("svg.k-vide-illu");
  await expect(illu).toBeVisible();
  await expect(illu).toHaveAttribute("aria-hidden", "true");
  await expect(illu).toHaveAttribute("focusable", "false");
  await expect(vide.locator(".k-vide-titre")).toHaveText("Aucun salarié ne correspond");
  await expect(vide.locator(".k-vide-texte")).toHaveText("Vérifiez l'orthographe ou effacez la recherche.");

  const actions = vide.locator(".k-vide-actions button, .k-vide-actions a");
  await expect(actions).toHaveCount(1);
  await expect(page.getByRole("button", { name: "Effacer la recherche" })).toBeVisible();
  await expect(page.locator("[style]")).toHaveCount(0);

  await page.setViewportSize({ width: 320, height: 844 });
  const depasse = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(depasse, "defilement horizontal a 320 px sur un etat vide").toBe(false);

  await page.getByRole("button", { name: "Effacer la recherche" }).click();
  await expect(vide).toHaveCount(0);
  await expect(page.getByRole("table", { name: /Salariés, page affichée/ })).toBeVisible();
});

test("materiel : etat vide sans action quand la liste est vide, prefers-reduced-motion et largeur 320 px", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.route(/\/api\/assets(?:\?.*)?$/, (route) => (
    route.request().method() === "GET"
      ? route.fulfill({ status: 200, contentType: "application/json", body: "[]" })
      : route.continue()
  ));

  await page.setViewportSize({ width: 320, height: 844 });
  await page.goto("/materiel");

  const vide = page.locator(".state-empty.k-vide");
  await expect(vide).toBeVisible();
  const illu = vide.locator("svg.k-vide-illu");
  await expect(illu).toBeVisible();
  await expect(illu).toHaveAttribute("aria-hidden", "true");
  await expect(illu).toHaveAttribute("focusable", "false");
  await expect(vide.locator(".k-vide-titre")).toHaveText("Aucun matériel enregistré");
  await expect(vide.locator(".k-vide-actions")).toHaveCount(0);
  await expect(page.locator("[style]")).toHaveCount(0);

  const duree = await illu.evaluate((el) => Number.parseFloat(getComputedStyle(el).transitionDuration));
  expect(duree).toBeLessThanOrEqual(0.001);

  const depasse = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(depasse, "defilement horizontal a 320 px sur materiel vide").toBe(false);
  await page.unroute(/\/api\/assets(?:\?.*)?$/);
});
