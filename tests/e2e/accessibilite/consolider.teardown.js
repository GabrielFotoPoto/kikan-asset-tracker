/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 * Licence GPLv3 (voir LICENSE).
 */

// Cloture de l'audit d'accessibilite (projet accessibilite-rapport, declare en teardown du projet accessibilite) :
// consolide les resultats par ecran en resume.md et rapport.json une fois TOUS les ecrans audites. Un test.afterAll
// dans axe.a11y.js tournait une fois par worker : avec plusieurs workers, le rapport aurait ete incomplet.
import { expect, test } from "@playwright/test";
import { REGLES_WCAG, consoliderRapport, dossierRapport } from "./rapport.js";

test("consolider le rapport d'accessibilite", () => {
  const rapport = consoliderRapport(dossierRapport(process.env.KIKAN_E2E_SORTIE || "sortie"), REGLES_WCAG);
  expect(rapport, "resultats par ecran presents").toBeTruthy();
});
