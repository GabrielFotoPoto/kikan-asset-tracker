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

// Jetons d'integration (Parametrage > Integrations) : creation, affichage unique du secret, usage sur /api/v1 puis
// revocation effective. Le secret n'est jamais ecrit dans les messages du test.
import { expect, test } from "@playwright/test";
import { PASSAGE } from "../lib/session.js";

const NOM_JETON = `Inventaire essai ${PASSAGE}`;

test("Jeton d'API : cree, utilisable une fois copie, puis refuse apres revocation", async ({ page, playwright }) => {
  await page.goto("/parametres");
  await page.getByRole("button", { name: "Integrations", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Jetons d'acces a l'API" })).toBeVisible();

  await page.getByLabel("Nom du jeton").fill(NOM_JETON);
  await page.getByLabel("Duree de validite").fill("7");
  await page.getByLabel("Toute l'organisation").check();
  await page.getByRole("button", { name: "Creer le jeton" }).click();

  const encart = page.getByRole("alert").filter({ hasText: NOM_JETON });
  await expect(encart).toContainText("plus jamais affiche");
  const secret = (await encart.locator("code").innerText()).trim();
  expect(secret.length, "longueur du secret").toBeGreaterThan(30);

  const externe = await playwright.request.newContext({ baseURL: test.info().project.use.baseURL, ignoreHTTPSErrors: true });
  const avecJeton = { headers: { Authorization: `Bearer ${secret}` } };
  try {
    const moi = await externe.get("/api/v1/me", avecJeton);
    expect(moi.status(), "jeton actif accepte").toBe(200);
    expect((await moi.json()).nom).toBe(NOM_JETON);
    expect((await externe.get("/api/v1/me")).status(), "sans jeton : refuse").toBe(401);

    await encart.getByRole("button", { name: "J'ai note le jeton, fermer" }).click();
    await expect(page.getByRole("alert").filter({ hasText: NOM_JETON })).toHaveCount(0);  // le secret n'est plus jamais affiche

    const ligne = page.getByRole("row").filter({ hasText: NOM_JETON });
    await expect(ligne).toContainText("actif");
    await ligne.getByRole("button", { name: "Revoquer" }).click();
    await ligne.getByRole("button", { name: "Confirmer la revocation" }).click();
    await expect(ligne).toContainText("revoque");

    expect((await externe.get("/api/v1/me", avecJeton)).status(), "jeton revoque : refuse").toBe(401);
  } finally {
    await externe.dispose();
  }
});
