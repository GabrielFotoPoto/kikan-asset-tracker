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
import { test } from "@playwright/test";
import { ouvrirEcran } from "../lib/page.js";
import { SESSION_DEMANDEUR } from "../lib/session.js";
import { CAPTURES } from "./catalogue.js";

const sortie = process.env.KIKAN_E2E_SORTIE || "sortie";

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
      storageState: c.sansSession ? { cookies: [], origins: [] } : c.session === "demandeur" ? SESSION_DEMANDEUR : storageState,
    });
    try {
      const page = await contexte.newPage();
      await ouvrirEcran(page, c);  // preparation comprise (c.preparer)
      // Capture d'une zone plus haute que la fenetre : la barre d'outils collante (charte Clarte) masquerait le haut de la
      // zone une fois defilee ; elle est remise dans le flux le temps de la capture (feuille de style de Playwright).
      const style = [c.cadre && ".k-outils { position: static !important; }", c.style].filter(Boolean).join("\n") || undefined;
      await cible(page, c.cadre).screenshot({ path: `${sortie}/captures/${c.nom}.png`, animations: "disabled", caret: "hide", style });
      await page.unrouteAll({ behavior: "wait" });  // une simulation peut encore lire le serveur
    } finally {
      await contexte.close();
    }
  });
}
