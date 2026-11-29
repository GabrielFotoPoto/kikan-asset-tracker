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

// Produit les captures du catalogue dans <sortie>/captures, a RELIRE avant toute copie dans docs/captures.
// Lancer par : tests/e2e/run_e2e.sh --captures   (filtrer : tests/e2e/run_e2e.sh --captures -- --grep guide-)
import { expect, test } from "@playwright/test";
import { CAPTURES } from "./catalogue.js";

const sortie = process.env.KIKAN_E2E_SORTIE || "sortie";

// Page stable : requetes terminees, plus d'indicateur de chargement, polices pretes. Les animations sont figees par la capture.
async function stabiliser(page) {
  await page.waitForLoadState("networkidle");
  await expect(page.getByText(/^Chargement/)).toHaveCount(0);
  await page.evaluate(() => document.fonts.ready);
}

function cible(page, cadre) {
  if (!cadre || cadre === "page") return page;
  return page.locator(cadre === "contenu" ? "main.main" : cadre).first();
}

for (const c of CAPTURES) {
  test(c.nom, async ({ browser }) => {
    const { baseURL, storageState } = test.info().project.use;
    const contexte = await browser.newContext({
      baseURL,
      ignoreHTTPSErrors: true,
      locale: "fr-FR",
      timezoneId: "Europe/Paris",
      colorScheme: c.theme || "light",
      viewport: { width: c.largeur || 1440, height: c.hauteur || 900 },
      storageState: c.sansSession ? { cookies: [], origins: [] } : storageState,
    });
    try {
      const page = await contexte.newPage();
      const chemin = typeof c.chemin === "function" ? await c.chemin(page) : c.chemin;
      await page.goto(chemin);
      await stabiliser(page);
      if (c.onglet) {
        await page.locator("main.main").getByRole("button", { name: c.onglet, exact: true }).click();
        await stabiliser(page);
      }
      if (c.preparer) await c.preparer(page);
      await cible(page, c.cadre).screenshot({ path: `${sortie}/captures/${c.nom}.png`, animations: "disabled", caret: "hide" });
    } finally {
      await contexte.close();
    }
  });
}
