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


// Sondes de non-regression (lot P5-17) : ce qui a ete corrige apres l'audit RGAA ne doit pas revenir. Elles s'ajoutent a
// axe.a11y.js sans en desactiver aucune regle. Une sonde par defaut corrige : titre qui n'en est pas un (p-as-heading, S31),
// attribut ARIA interdit sur l'element (aria-prohibited-attr, ex. aria-label sur span), titre de document de la page
// introuvable (S27) et en-tetes de colonnes exposes aux lecteurs d'ecran dans un tableau etroit (390 px et moins).
// Portail salarie : un seul repere banner (S33), qui porte le logo et le nom de l'espace, hors de main.
// Non couvert ici : validateur HTML sur le DOM rendu (image a tag mobile, a epingler avant de l'ajouter).
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { ouvrirEcran } from "../lib/page.js";
import { SESSION_DEMANDEUR } from "../lib/session.js";
import { ECRANS } from "./ecrans.js";
import { ecransDeLaPartie } from "./partie.js";

const REGLES_SONDEES = ["p-as-heading", "aria-prohibited-attr"];
const TITRE_INTROUVABLE = "Page introuvable - Kikan";
const ECRANS_INTROUVABLES = ["404", "confirmations-introuvable"];

const ECRANS_AUDITES = ecransDeLaPartie(ECRANS);

for (const ecran of ECRANS_AUDITES.filter((e) => !e.sansSession)) {
  test(`sondes : ${ecran.nom}`, async ({ browser }) => {
    const { baseURL, storageState } = test.info().project.use;
    const contexte = await browser.newContext({
      baseURL,
      ignoreHTTPSErrors: true,
      locale: "fr-FR",
      timezoneId: "Europe/Paris",
      viewport: ecran.largeur ? { width: ecran.largeur, height: 844 } : { width: 1440, height: 900 },
      storageState: ecran.session === "demandeur" ? SESSION_DEMANDEUR : storageState,
    });
    try {
      const page = await contexte.newPage();
      await ouvrirEcran(page, ecran);

      const resultats = await new AxeBuilder({ page }).withRules(REGLES_SONDEES).analyze();
      const fautives = resultats.violations.map((v) => `${v.id} : ${v.nodes.length} element(s)`);
      expect(fautives, `ecran ${ecran.nom} : regles sondees`).toEqual([]);

      const titre = await page.title();
      expect(titre.trim(), `ecran ${ecran.nom} : titre de document vide`).not.toBe("");
      if (ECRANS_INTROUVABLES.includes(ecran.nom)) expect(titre).toBe(TITRE_INTROUVABLE);

      if (ecran.largeur && ecran.largeur <= 390) {
        const tableaux = page.locator("table:visible");
        for (let i = 0; i < await tableaux.count(); i++) {
          const tableau = tableaux.nth(i);
          if (await tableau.locator("thead th").count() === 0) continue;
          expect(await tableau.ariaSnapshot(), `ecran ${ecran.nom} : en-tetes de colonnes absents de l'arbre d'accessibilite (tableau ${i + 1})`)
            .toContain("columnheader");
        }
      }
      await page.unrouteAll({ behavior: "wait" });  // une simulation peut encore lire le serveur
    } finally {
      await contexte.close();
    }
  });
}

for (const ecran of ECRANS_AUDITES.filter((e) => e.session === "demandeur" && !e.largeur && !e.preparer && !e.simuler)) {
  test(`sonde banner : ${ecran.nom}`, async ({ browser }) => {
    const { baseURL } = test.info().project.use;
    const contexte = await browser.newContext({
      baseURL, ignoreHTTPSErrors: true, locale: "fr-FR", timezoneId: "Europe/Paris",
      viewport: { width: 1440, height: 900 }, storageState: SESSION_DEMANDEUR,
    });
    try {
      const page = await contexte.newPage();
      await ouvrirEcran(page, ecran);
      const entete = page.getByRole("banner");
      await expect(entete, `ecran ${ecran.nom} : un seul repere banner attendu`).toHaveCount(1);
      await expect(entete.locator("img.brand-icon")).toHaveCount(1);
      await expect(entete).toContainText("Kikan");
      await expect(entete).toContainText("Mon espace salarié");
      await expect(page.locator("main").getByRole("banner"), `ecran ${ecran.nom} : banner imbrique dans main`).toHaveCount(0);
    } finally {
      await contexte.close();
    }
  });
}
