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

// Configuration des tests navigateur. Lancer par tests/e2e/run_e2e.sh (pile jetable et image Playwright figee), pas directement.
import { defineConfig } from "@playwright/test";
import { SESSION_ADMIN } from "./lib/session.js";

const sortie = process.env.KIKAN_E2E_SORTIE || "sortie";

export default defineConfig({
  testDir: ".",
  outputDir: `${sortie}/resultats`,
  // Une seule base partagee par tous les tests : execution en serie, ordre stable, pas de course entre deux parcours.
  workers: 1,
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [["list"], ["html", { outputFolder: `${sortie}/rapport`, open: "never" }]],
  use: {
    baseURL: process.env.KIKAN_E2E_BASE_URL || "https://localhost:3543",
    ignoreHTTPSErrors: true, // certificat auto-signe de la pile de test
    locale: "fr-FR",
    timezoneId: "Europe/Paris",
    colorScheme: "light",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    launchOptions: { args: ["--lang=fr-FR"] },  // format des champs date (jj/mm/aaaa) comme sur un poste francais
  },
  projects: [
    { name: "session", testMatch: /lib\/session\.setup\.js/ },
    { name: "parcours", testMatch: /parcours\/.*\.spec\.js/, dependencies: ["session"], use: { storageState: SESSION_ADMIN } },
    { name: "captures", testMatch: /captures\/.*\.capture\.js/, dependencies: ["session", "session-demandeur"],
      use: { storageState: SESSION_ADMIN } },
    { name: "session-demandeur", testMatch: /lib\/session-demandeur\.setup\.js/, dependencies: ["session"] },
    { name: "accessibilite", testMatch: /accessibilite\/.*\.a11y\.js/, dependencies: ["session", "session-demandeur"],
      teardown: "accessibilite-rapport", use: { storageState: SESSION_ADMIN } },
    { name: "accessibilite-rapport", testMatch: /accessibilite\/consolider\.teardown\.js/ },
  ],
});
