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

// Parcours d'accessibilite clavier, titres de document, reperes <main>, menu mobile et modales imbriquees (lot E8, #166).
import { expect, test } from "@playwright/test";

test("lien d'evitement : premier arret Tab, visible au focus, deplace le focus sur le contenu principal", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();

  await page.keyboard.press("Tab");
  const evitement = page.getByRole("link", { name: "Aller au contenu" });
  await expect(evitement).toBeFocused();
  const boite = await evitement.boundingBox();
  expect(boite).not.toBeNull();
  expect(boite.width).toBeGreaterThanOrEqual(24);
  expect(boite.height).toBeGreaterThanOrEqual(24);

  await page.keyboard.press("Enter");
  const contenu = page.locator("main#contenu");
  await expect(contenu).toBeFocused();
});

test("titres de page distincts et reperes <main> sur les ecrans connectes et autonomes", async ({ page, browser }) => {
  await page.goto("/");
  await expect(page).toHaveTitle("Aujourd'hui - Kikan");
  await expect(page.locator("[style]")).toHaveCount(0);

  await page.goto("/materiel");
  await expect(page).toHaveTitle("Matériel - Kikan");

  await page.goto("/a-valider");
  await expect(page).toHaveTitle("À valider - Kikan");
  await expect(page.locator("[style]")).toHaveCount(0);

  await page.goto("/a-propos");
  await expect(page).toHaveTitle("À propos - Kikan");
  await expect(page.getByRole("heading", { name: /À propos de/ })).toBeVisible();
  await expect(page.locator("[style]")).toHaveCount(0);

  const { baseURL } = test.info().project.use;
  const horsConnexion = await browser.newContext({
    baseURL,
    ignoreHTTPSErrors: true,
    storageState: { cookies: [], origins: [] },
  });
  try {
    const vue = await horsConnexion.newPage();

    await vue.goto("/");
    await expect(vue).toHaveTitle("Connexion - Kikan");
    await expect(vue.getByRole("main")).toBeVisible();
    await expect(vue.locator("[style]")).toHaveCount(0);

    await vue.goto("/reinitialisation");
    await expect(vue).toHaveTitle("Réinitialisation du mot de passe - Kikan");
    await expect(vue.getByRole("main")).toBeVisible();
    await expect(vue.getByRole("alert")).toContainText("Lien incomplet");
    await expect(vue.locator("[style]")).toHaveCount(0);

    await vue.goto("/sso");
    await expect(vue).toHaveTitle("Connexion Microsoft 365 - Kikan");
    await expect(vue.getByRole("main")).toBeVisible();
  } finally {
    await horsConnexion.close();
  }

  await page.route(/\/api\/auth\/me$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        username: "provisoire.test",
        role: "informatique",
        must_change_password: true,
        portee: { globale: true, vide: false },
      }),
    }),
  );
  await page.goto("/");
  await expect(page).toHaveTitle("Changement de mot de passe - Kikan");
  await expect(page.getByRole("main")).toBeVisible();
  await expect(page.getByLabel("Mot de passe provisoire")).toBeFocused();
  await expect(page.locator("[style]")).toHaveCount(0);
});

test("menu mobile : ouverture, fermeture par Echap et retour du focus au bouton Menu", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();

  const boutonMenu = page.getByRole("button", { name: "Menu" });
  await expect(boutonMenu).toBeVisible();
  await expect(boutonMenu).toHaveAttribute("aria-expanded", "false");

  await boutonMenu.click();
  await expect(boutonMenu).toHaveAttribute("aria-expanded", "true");
  const lienAccueil = page.getByRole("navigation", { name: "Navigation principale" }).getByRole("link", { name: "Tableau de bord" });
  await lienAccueil.focus();
  await expect(lienAccueil).toBeFocused();

  await page.keyboard.press("Escape");
  await expect(boutonMenu).toHaveAttribute("aria-expanded", "false");
  await expect(boutonMenu).toBeFocused();
});

test("accueil : champ central au clavier (combobox, fleches, Echap, Entree a vide vers la palette)", async ({ page }) => {
  await page.goto("/");
  const champ = page.getByRole("combobox", { name: /Que voulez-vous faire/ });
  await expect(champ).toBeVisible();
  await expect(champ).toHaveAttribute("aria-expanded", "false");
  await expect(champ).toHaveAttribute("aria-controls", "accueil-pal-liste");

  await champ.focus();
  await champ.press("Enter");
  await expect(page.locator("dialog.palette")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator("dialog.palette")).toHaveCount(0);

  await champ.focus();
  await champ.fill("a");
  const liste = page.getByRole("listbox", { name: "Résultats de la recherche" });
  await expect(champ).toHaveAttribute("aria-expanded", "true");
  await expect(liste.getByRole("option").first()).toBeVisible();
  await expect(champ).toHaveAttribute("aria-activedescendant", "accueil-pal-opt-0");

  await champ.press("ArrowDown");
  if (await liste.getByRole("option").count() > 1) {
    await expect(champ).toHaveAttribute("aria-activedescendant", "accueil-pal-opt-1");
  }
  await champ.press("Escape");
  await expect(champ).toHaveAttribute("aria-expanded", "false");
  await expect(champ).toBeFocused();
  await expect(page.locator("[style]")).toHaveCount(0);
});

test("modale DemandePoste imbriquee : Echap ferme uniquement la sous-modale et rend le focus au declencheur", async ({ page }) => {
  await page.goto("/utilisateurs");
  await page.getByRole("button", { name: "Ajouter un salarié…" }).click();
  const feuille = page.getByRole("dialog", { name: "Ajouter un salarié" });
  await expect(feuille).toBeVisible();

  const declencheur = feuille.getByRole("button", { name: "Demander un nouveau poste" });
  await declencheur.click();

  const sousModale = page.getByRole("dialog", { name: "Demander un nouveau poste" });
  await expect(sousModale).toBeVisible();
  await expect(sousModale.getByLabel("Libellé proposé")).toBeFocused();

  await page.keyboard.press("Escape");
  await expect(sousModale).toHaveCount(0);
  await expect(feuille).toBeVisible();
  await expect(declencheur).toBeFocused();
});

test("ecrans etroits 320 px : les zones defilables en lecture seule sont atteignables au clavier", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 700 });

  await page.goto("/a-propos");
  const licences = page.getByRole("region", { name: "Composants et licences tierces" });
  await expect(licences).toHaveAttribute("tabindex", "0");
  await licences.focus();
  await expect(licences).toBeFocused();

  await page.goto("/parametres?onglet=postes");
  const exemple = page.getByRole("region", { name: "Exemple de fichier CSV" });
  await expect(exemple).toHaveAttribute("tabindex", "0");
  await exemple.focus();
  await expect(exemple).toBeFocused();
});
