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
  await page.getByRole("navigation", { name: "Sections du paramétrage" }).getByRole("link", { name: "Intégrations", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Jetons d'accès à l'API" })).toBeVisible();

  await page.getByLabel("Nom du jeton").fill(NOM_JETON);
  await page.getByLabel("Durée de validité").fill("7");
  await page.getByLabel("Toute l'organisation").check();
  await page.getByRole("button", { name: "Créer le jeton" }).click();

  const encart = page.getByRole("alert").filter({ hasText: NOM_JETON });
  await expect(encart).toContainText("plus jamais affiché");
  const secret = (await encart.locator("code").innerText()).trim();
  expect(secret.length, "longueur du secret").toBeGreaterThan(30);

  const externe = await playwright.request.newContext({ baseURL: test.info().project.use.baseURL, ignoreHTTPSErrors: true });
  const avecJeton = { headers: { Authorization: `Bearer ${secret}` } };
  try {
    const moi = await externe.get("/api/v1/me", avecJeton);
    expect(moi.status(), "jeton actif accepte").toBe(200);
    expect((await moi.json()).nom).toBe(NOM_JETON);
    expect((await externe.get("/api/v1/me")).status(), "sans jeton : refuse").toBe(401);

    await encart.getByRole("button", { name: "J'ai noté le jeton, fermer" }).click();
    await expect(page.getByRole("alert").filter({ hasText: NOM_JETON })).toHaveCount(0);  // le secret n'est plus jamais affiche

    const ligne = page.getByRole("row").filter({ hasText: NOM_JETON });
    await expect(ligne).toContainText("actif");
    await ligne.getByRole("button", { name: "Révoquer" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Confirmer la révocation" }).click();  // fenetre commune (charte, lot 5)
    await expect(ligne).toContainText("révoqué");

    expect((await externe.get("/api/v1/me", avecJeton)).status(), "jeton revoque : refuse").toBe(401);
  } finally {
    await externe.dispose();
  }
});

test("Jeton local : creation avec adresses, restriction, elargissement 422 et pas de defilement horizontal", async ({ page }) => {
  const nom = `Jeton local ${PASSAGE}`;
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/parametres?onglet=integrations");
  await expect(page.getByRole("heading", { name: "Jetons d'accès à l'API" })).toBeVisible();

  await page.getByLabel("Nom du jeton").fill(nom);
  await page.getByLabel("Système d'origine (identifiant court)").fill("ia-locale");
  await page.getByRole("radio", { name: /^Local/ }).check();
  const creer = page.getByRole("button", { name: "Créer le jeton" });
  await page.getByLabel("Toute l'organisation").check();
  await expect(creer).toBeDisabled();  // un jeton local exige au moins une adresse

  await page.getByLabel("Adresses autorisées (obligatoire)").fill("192.0.2.10, 192.0.2.20");
  await expect(creer).toBeEnabled();
  await creer.click();

  const encart = page.getByRole("alert").filter({ hasText: nom });
  await expect(encart).toContainText("plus jamais affiché");
  await encart.getByRole("button", { name: "J'ai noté le jeton, fermer" }).click();

  const ligne = page.getByRole("row").filter({ hasText: nom });
  await expect(ligne).toContainText("local : 192.0.2.10/32, 192.0.2.20/32");

  // Restriction : retirer une adresse reussit et laisse la trace dans le journal.
  await ligne.getByRole("button", { name: "Restreindre…" }).click();
  const dialogue = page.getByRole("dialog", { name: new RegExp(`Restreindre l'accès réseau du jeton « ${nom} »`) });
  await expect(dialogue.getByRole("radio", { name: /^Externe/ })).toBeDisabled();
  await dialogue.getByLabel("Adresses autorisées").fill("192.0.2.10");
  await dialogue.getByRole("button", { name: "Restreindre" }).click();

  await expect(page.getByRole("status").filter({ hasText: `Jeton « ${nom} » : accès réseau restreint.` })).toBeVisible();
  await expect(ligne).toContainText("local : 192.0.2.10/32");
  await expect(ligne).not.toContainText("192.0.2.20");

  // Tentative d'elargissement : refusee en 422 avec message explicite en clair.
  await ligne.getByRole("button", { name: "Restreindre…" }).click();
  await expect(dialogue).toBeVisible();
  await dialogue.getByLabel("Adresses autorisées").fill("192.0.2.10, 192.0.2.30");
  await dialogue.getByRole("button", { name: "Restreindre" }).click();

  await expect(page.getByRole("alert").filter({ hasText: "élargirait l'accès du jeton" }))
    .toContainText("créez un nouveau jeton");
  await expect(ligne).toContainText("local : 192.0.2.10/32");
  await expect(ligne).not.toContainText("192.0.2.30");

  // Pas de defilement horizontal a 1440 px ni a 320 px.
  const verificationLargeur = async (largeur) => {
    await page.setViewportSize({ width: largeur, height: 900 });
    const mesures = await page.evaluate(() => ({
      page: document.documentElement.scrollWidth > document.documentElement.clientWidth,
      zones: [...document.querySelectorAll("#contenu .k-defile")].filter((z) => z.scrollWidth > z.clientWidth).length,
    }));
    expect(mesures.page, `defilement horizontal de la page a ${largeur} px`).toBe(false);
    if (largeur === 320) expect(mesures.zones, `tableau empile a ${largeur} px`).toBe(0);
  };
  await verificationLargeur(1440);
  await verificationLargeur(320);

  // Trace visible dans le journal d'audit.
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/journal");
  await page.getByLabel("Action (début)").fill("jeton_api_reseau_restreint");
  await page.getByRole("button", { name: "Filtrer" }).click();
  const tableau = page.getByRole("table", { name: "Journal d'audit, page affichée" });
  const trace = tableau.locator("tbody tr", { hasText: nom }).first();
  await expect(trace).toContainText("jeton_api_reseau_restreint");
  await expect(trace).toContainText("local [192.0.2.10/32,192.0.2.20/32] -> local [192.0.2.10/32]");
});

