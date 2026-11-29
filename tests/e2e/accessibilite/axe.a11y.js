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

// Audit d'accessibilite automatique (axe-core, regles WCAG 2.2 niveaux A et AA) des ecrans principaux, en theme clair
// puis sombre. Lancer par : tests/e2e/run_e2e.sh --accessibilite
//
// Le test echoue seulement sur les impacts listes dans KIKAN_A11Y_BLOQUANT (ex. "critical" ou "critical,serious") ; par
// defaut "aucun" : l'audit rapporte sans bloquer tant que des violations critiques restent a corriger (voir README).
// Garde-fou : axe-core s'execute dans la page et ne doit rien envoyer hors de la pile de test (ni telemetrie ni CDN).
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { ouvrirEcran } from "../lib/page.js";
import { ECRANS } from "./ecrans.js";
import { IMPACTS, consoliderRapport, dossierRapport, ecrireResultatEcran, resumerResultat } from "./rapport.js";

const REGLES_WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
const THEMES = ["light", "dark"];
const dossier = dossierRapport(process.env.KIKAN_E2E_SORTIE || "sortie");
const bloquants = impactsBloquants(process.env.KIKAN_A11Y_BLOQUANT);
const avecCaptures = process.env.KIKAN_A11Y_CAPTURES === "1";

function impactsBloquants(valeur = "aucun") {
  if (["", "aucun"].includes(valeur.trim())) return [];
  const liste = valeur.split(",").map((v) => v.trim()).filter(Boolean);
  const inconnus = liste.filter((v) => !IMPACTS.includes(v));
  if (inconnus.length) throw new Error(`KIKAN_A11Y_BLOQUANT : impact inconnu ${inconnus.join(", ")} (attendu : ${IMPACTS.join(", ")} ou aucun)`);
  return liste;
}

// Toute requete http(s) vers une autre origine que la pile de test est relevee (le test echoue si la liste n'est pas vide).
function surveillerSorties(page, origine) {
  const sorties = [];
  page.on("request", (r) => {
    const url = new URL(r.url());
    if (url.protocol.startsWith("http") && url.origin !== origine) sorties.push(url.origin);
  });
  return sorties;
}

test.afterAll(() => {
  consoliderRapport(dossier, REGLES_WCAG);
});

for (const ecran of ECRANS) {
  for (const theme of THEMES) {
    test(`${ecran.nom} (${theme === "dark" ? "sombre" : "clair"})`, async ({ browser }) => {
      const { baseURL, storageState } = test.info().project.use;
      const contexte = await browser.newContext({
        baseURL,
        ignoreHTTPSErrors: true,
        locale: "fr-FR",
        timezoneId: "Europe/Paris",
        colorScheme: theme,
        viewport: { width: 1440, height: 900 },
        storageState: ecran.sansSession ? { cookies: [], origins: [] } : storageState,
      });
      try {
        const page = await contexte.newPage();
        const sorties = surveillerSorties(page, new URL(baseURL).origin);
        await ouvrirEcran(page, ecran);
        // Sans choix enregistre, Kikan suit le theme du systeme : on verifie que c'est bien celui demande.
        expect(await page.evaluate(() => document.documentElement.getAttribute("data-theme"))).toBeNull();
        expect(await page.evaluate(() => matchMedia("(prefers-color-scheme: dark)").matches)).toBe(theme === "dark");

        const resultats = await new AxeBuilder({ page }).withTags(REGLES_WCAG).analyze();
        const resume = resumerResultat({ ecran: ecran.nom, theme, chemin: page.url().replace(baseURL, ""), resultats });
        ecrireResultatEcran(dossier, resume);
        if (avecCaptures) await page.screenshot({ path: `${dossier}/captures/${ecran.nom}-${theme}.png`, fullPage: true });

        expect(sorties, "requetes hors de la pile de test").toEqual([]);
        const bloquantes = resume.violations.filter((v) => bloquants.includes(v.impact)).map((v) => `${v.id} (${v.impact}, ${v.noeuds})`);
        expect(bloquantes, `violations bloquantes (${bloquants.join(", ") || "aucune"})`).toEqual([]);
      } finally {
        await contexte.close();
      }
    });
  }
}
