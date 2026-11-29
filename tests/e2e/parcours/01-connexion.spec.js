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

// Connexion et deconnexion par l'interface. Navigateur vierge (sans la session partagee) : la deconnexion revoque le
// jeton de session, elle ne doit pas toucher a celui des autres parcours.
import { expect, test } from "@playwright/test";
import { identifiantsAdmin, seConnecter } from "../lib/session.js";

test.use({ storageState: { cookies: [], origins: [] } });

test("sans session, une page protegee affiche le formulaire de connexion", async ({ page }) => {
  await page.goto("/parametres");
  await expect(page.getByRole("button", { name: "Se connecter" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Paramétrage" })).toHaveCount(0);
});

test("un mauvais mot de passe est refuse sans ouvrir de session, avec un message annonce et juste", async ({ page }) => {
  const { username } = identifiantsAdmin();
  await seConnecter(page, { username, password: "pas-le-bon-mot-de-passe" });
  await expect(page.getByRole("alert")).toHaveText("Identifiant ou mot de passe incorrect.");
  await expect(page.getByText(/session expirée/i)).toHaveCount(0);
  await expect(page.getByLabel("Mot de passe")).toBeFocused();
  await expect(page.getByLabel("Mot de passe")).toHaveValue("");
  await expect(page.getByRole("heading", { name: "Tableau de bord" })).toHaveCount(0);
  await expect(page).toHaveTitle("Connexion - Kikan");
  const me = await page.request.get("/api/auth/me");
  expect(me.status()).toBe(401);
});

test("un compte inconnu recoit exactement le meme message (pas d'enumeration)", async ({ page }) => {
  await seConnecter(page, { username: "inconnu.e2e@exemple.test", password: "pas-le-bon-mot-de-passe" });
  await expect(page.getByRole("alert")).toHaveText("Identifiant ou mot de passe incorrect.");
});

test("connexion puis deconnexion : la session est fermee cote serveur", async ({ page }) => {
  await seConnecter(page, identifiantsAdmin());
  await expect(page.getByRole("heading", { name: "Tableau de bord" })).toBeVisible();
  expect((await page.request.get("/api/auth/me")).status()).toBe(200);

  await page.getByRole("button", { name: "Se déconnecter" }).first().click();
  await expect(page.getByRole("button", { name: "Se connecter" })).toBeVisible();
  expect((await page.request.get("/api/auth/me")).status()).toBe(401);
});
