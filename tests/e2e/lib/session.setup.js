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

// Une seule connexion par l'interface pour toute la suite : le cookie de session est reutilise par les parcours, ce qui
// reste loin du limiteur de tentatives de connexion.
import { expect, test } from "@playwright/test";
import { SESSION_ADMIN, identifiantsAdmin, seConnecter } from "./session.js";

test("ouvrir la session du compte informatique", async ({ page }) => {
  await seConnecter(page, identifiantsAdmin());
  await expect(page.getByRole("heading", { name: "Tableau de bord" })).toBeVisible();
  await page.context().storageState({ path: SESSION_ADMIN });
});
