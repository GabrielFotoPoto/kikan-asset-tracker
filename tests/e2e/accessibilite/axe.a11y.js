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
// Le test echoue sur les impacts listes dans KIKAN_A11Y_BLOQUANT : par defaut "critical,serious" (#166). Passer
// KIKAN_A11Y_BLOQUANT=aucun pour obtenir le rapport sans bloquer lors d'une exploration locale.
// Garde-fou : axe-core s'execute dans la page et ne doit rien envoyer hors de la pile de test (ni telemetrie ni CDN).
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { ouvrirEcran } from "../lib/page.js";
import { SESSION_DEMANDEUR } from "../lib/session.js";
import { ECRANS } from "./ecrans.js";
import { ecransDeLaPartie } from "./partie.js";
import { IMPACTS, REGLES_WCAG, dossierRapport, ecrireResultatEcran, resumerResultat } from "./rapport.js";

const THEMES = ["light", "dark"];
const dossier = dossierRapport(process.env.KIKAN_E2E_SORTIE || "sortie");
const bloquants = impactsBloquants(process.env.KIKAN_A11Y_BLOQUANT);
const avecCaptures = process.env.KIKAN_A11Y_CAPTURES === "1";

function impactsBloquants(valeur) {
  const brut = (valeur ?? "").trim() || "critical,serious";
  if (brut === "aucun") return [];
  const liste = brut.split(",").map((v) => v.trim()).filter(Boolean);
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

// Le rapport consolide (resume.md, rapport.json) est ecrit par le projet de cloture accessibilite-rapport, une fois
// tous les ecrans audites, quel que soit le nombre de workers (consolider.teardown.js).

function sessionDe(ecran, sessionAdmin) {
  if (ecran.sansSession) return { cookies: [], origins: [] };
  return ecran.session === "demandeur" ? SESSION_DEMANDEUR : sessionAdmin;
}

const CHOIX_THEME = { light: "clair", dark: "sombre" };

// Garde-fou d'encodage : un caractere de remplacement (U+FFFD) ou un mojibake (UTF-8 relu en latin-1 : U+00C3 ou U+00C2
// suivi d'un caractere U+0080-U+00BF, ou U+00E2 U+20AC) dans le texte visible trahit un fichier ou une reponse mal encodes.
const MAL_ENCODE = /\uFFFD|\u00C3[\u0080-\u00BF]|\u00C2[\u0080-\u00BF]|\u00E2\u20AC/;

function extraitMalEncode(texte) {
  const trouve = MAL_ENCODE.exec(texte);
  if (!trouve) return null;
  return texte.slice(Math.max(0, trouve.index - 40), trouve.index + 40).replace(/\s+/g, " ");
}

for (const ecran of ecransDeLaPartie(ECRANS)) {
  for (const theme of THEMES) {
    test(`${ecran.nom} (${theme === "dark" ? "sombre" : "clair"})`, async ({ browser }) => {
      const { baseURL, storageState } = test.info().project.use;
      const contexte = await browser.newContext({
        baseURL,
        ignoreHTTPSErrors: true,
        locale: "fr-FR",
        timezoneId: "Europe/Paris",
        // Theme choisi dans le menu : le systeme annonce l'autre theme, le choix memorise doit l'emporter.
        colorScheme: ecran.themeChoisi ? (theme === "dark" ? "light" : "dark") : theme,
        viewport: ecran.largeur ? { width: ecran.largeur, height: 844 } : { width: 1440, height: 900 },
        storageState: sessionDe(ecran, storageState),
      });
      try {
        const page = await contexte.newPage();
        if (ecran.themeChoisi) await page.addInitScript((choix) => localStorage.setItem("kikan_theme", choix), CHOIX_THEME[theme]);
        const sorties = surveillerSorties(page, new URL(baseURL).origin);
        await ouvrirEcran(page, ecran);
        if (ecran.themeChoisi) {
          expect(await page.evaluate(() => document.documentElement.getAttribute("data-theme"))).toBe(theme);
        } else {
          // Sans choix enregistre, Kikan suit le theme du systeme : on verifie que c'est bien celui demande.
          expect(await page.evaluate(() => document.documentElement.getAttribute("data-theme"))).toBeNull();
          expect(await page.evaluate(() => matchMedia("(prefers-color-scheme: dark)").matches)).toBe(theme === "dark");
        }
        const texteVisible = await page.evaluate(() => document.body.innerText);
        expect(extraitMalEncode(texteVisible), `ecran ${ecran.nom} (${theme}) : texte visible mal encode (U+FFFD ou mojibake UTF-8 lu en latin-1)`).toBeNull();

        const resultats = await new AxeBuilder({ page }).withTags(REGLES_WCAG).analyze();
        const resume = resumerResultat({ ecran: ecran.nom, theme, chemin: page.url().replace(baseURL, ""), resultats });
        ecrireResultatEcran(dossier, resume);
        if (avecCaptures) await page.screenshot({ path: `${dossier}/captures/${ecran.nom}-${theme}.png`, fullPage: true });

        expect(sorties, "requetes hors de la pile de test").toEqual([]);
        const bloquantes = resume.violations.filter((v) => bloquants.includes(v.impact)).map((v) => `${v.id} (${v.impact}, ${v.noeuds})`);
        expect(bloquantes, `violations bloquantes (${bloquants.join(", ") || "aucune"})`).toEqual([]);
        await page.unrouteAll({ behavior: "wait" });  // une simulation peut encore lire le serveur
      } finally {
        await contexte.close();
      }
    });
  }
}
