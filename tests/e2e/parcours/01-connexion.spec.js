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
  await expect(page.getByRole("heading", { name: "Aujourd'hui" })).toHaveCount(0);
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
  await expect(page.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
  expect((await page.request.get("/api/auth/me")).status()).toBe(200);

  const reponseLogout = page.waitForResponse((r) =>
    new URL(r.url()).pathname === "/api/auth/logout" && r.request().method() === "POST"
  );
  await page.getByRole("button", { name: "Se déconnecter" }).first().click();
  await expect(page.getByRole("button", { name: "Se connecter" })).toBeVisible();
  expect((await reponseLogout).status()).toBe(204);
  expect((await page.request.get("/api/auth/me")).status()).toBe(401);
});

test("deconnexion : l'ecran de connexion n'apparait qu'apres la fermeture de session cote serveur", async ({ page }) => {
  await seConnecter(page, identifiantsAdmin());
  await expect(page.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
  const cookiesAvant = await page.context().cookies();
  const cookieSession = cookiesAvant.find((c) => c.name === "kikan_session");
  expect(cookieSession?.value).toBeTruthy();

  // Retient volontairement POST /api/auth/logout : l'interface ne doit pas afficher l'ecran de connexion
  // tant que le serveur n'a pas revoque le jeton et efface le cookie de session.
  let debloquerLogout;
  let logoutRecu;
  const attenteLogoutRecu = new Promise((resolve) => { logoutRecu = resolve; });
  const attenteDeblocage = new Promise((resolve) => { debloquerLogout = resolve; });
  await page.route("**/api/auth/logout", async (route) => {
    logoutRecu();
    await attenteDeblocage;
    await route.continue();
  });

  const reponseLogout = page.waitForResponse((r) =>
    new URL(r.url()).pathname === "/api/auth/logout" && r.request().method() === "POST"
  );
  const boutonDeconnexion = page.getByRole("button", { name: "Se déconnecter" }).first();
  await boutonDeconnexion.click();
  await attenteLogoutRecu;

  try {
    await expect(boutonDeconnexion).toBeDisabled();
    await expect(page.getByRole("button", { name: "Se connecter" })).toHaveCount(0);
  } finally {
    debloquerLogout();
  }
  expect((await reponseLogout).status()).toBe(204);
  await expect(page.getByRole("button", { name: "Se connecter" })).toBeVisible();
  expect((await page.request.get("/api/auth/me")).status()).toBe(401);
  // Un jeton copie avant la deconnexion reste refuse cote serveur (revocation persistee en base).
  const rejeu = await page.request.get("/api/auth/me", {
    headers: { Cookie: `kikan_session=${cookieSession.value}` },
  });
  expect(rejeu.status()).toBe(401);
});


// Le temoin de session du navigateur ne tombe que sur un 401 : quitter ou recharger la page avant la reponse de /auth/me,
// ou une erreur passagere du serveur, ne doit pas renvoyer a l'ecran de connexion au chargement suivant.
for (const [cas, premiereReponse] of [
  ["la page quittee avant la reponse", () => {}],
  ["une erreur passagere du serveur", (route) => route.fulfill({ status: 503 })],
]) {
  test(`session conservee apres ${cas} de /auth/me`, async ({ page }) => {
    await seConnecter(page, identifiantsAdmin());
    await expect(page.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();

    let premiere = true;
    await page.route("**/api/auth/me", (route) => {
      if (!premiere) return route.continue();
      premiere = false;
      return premiereReponse(route);
    });
    const demande = page.waitForRequest("**/api/auth/me");
    await page.goto("/");
    await demande;
    if (cas.startsWith("une erreur")) await expect(page.getByRole("button", { name: "Se connecter" })).toBeVisible();

    await page.goto("/parametres?onglet=mail");
    await expect(page.getByRole("heading", { level: 2, name: "E-mails" })).toBeVisible();
  });
}

test("session refusee au chargement (401) : temoin efface, ecran de connexion, aucun nouvel appel ensuite", async ({ page, context }) => {
  await seConnecter(page, identifiantsAdmin());
  await expect(page.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
  await context.clearCookies();  // le serveur repond 401, le temoin du navigateur est encore pose

  await page.goto("/");
  await expect(page.getByRole("button", { name: "Se connecter" })).toBeVisible();
  expect(await page.evaluate(() => localStorage.getItem("kikan_session"))).toBeNull();

  const appels = [];
  page.on("request", (r) => new URL(r.url()).pathname === "/api/auth/me" && appels.push(r.url()));
  await page.reload();
  await expect(page.getByRole("button", { name: "Se connecter" })).toBeVisible();
  await page.waitForLoadState("networkidle");
  expect(appels, "sans temoin, la session n'est plus demandee").toEqual([]);
});
