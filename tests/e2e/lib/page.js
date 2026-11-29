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

// Ouverture d'un ecran dans un etat stable, commune aux captures et a l'audit d'accessibilite.
import { expect } from "@playwright/test";

// Page stable : requetes terminees, plus d'indicateur de chargement, polices pretes.
export async function stabiliser(page) {
  await page.waitForLoadState("networkidle");
  await expect(page.getByText(/^Chargement/)).toHaveCount(0);
  await page.evaluate(() => document.fonts.ready);
}

// Ouvre un ecran du catalogue : reponses simulees eventuelles (posees avant le chargement), adresse (ou fonction qui la
// calcule), onglet eventuel de la zone principale, puis preparation eventuelle (ouvrir une fenetre, le menu mobile...).
export async function ouvrirEcran(page, { chemin, onglet, preparer, simuler }) {
  if (simuler) await simuler(page);
  await page.goto(typeof chemin === "function" ? await chemin(page) : chemin);
  await stabiliser(page);
  if (onglet) {
    await page.locator("main.main").getByRole("button", { name: onglet, exact: true }).click();
    await stabiliser(page);
  }
  if (preparer) {
    await preparer(page);
    await stabiliser(page);
  }
}
