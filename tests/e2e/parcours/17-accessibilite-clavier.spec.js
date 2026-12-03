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

// Parcours d'accessibilite clavier, titres de document, reperes <main>, menu 5 espaces (3 roles + axe-core),
// menu mobile et modales imbriquees (lot E8 #166, lot B1).
import { randomBytes } from "node:crypto";
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { REGLES_WCAG } from "../accessibilite/rapport.js";
import { PASSAGE, apiPost, seConnecter } from "../lib/session.js";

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
  const lienAccueil = page.getByRole("navigation", { name: "Navigation principale" }).getByRole("link", { name: "Aujourd'hui" });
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

test("menu en 5 espaces : droits par role, pastille agregee sur espace replie et audit axe-core (3 roles, clair et sombre)", async ({ page, browser }) => {
  // Donnees fictives : un salarie prevu et un en depart pour garantir des compteurs arrivees/departs non nuls.
  await apiPost(page.request, "/users", {
    nom: "MenuPrevu", prenom: `E2e${PASSAGE}`, matricule: `MENUP-${PASSAGE}`, statut: "prevu",
  });
  const partant = await apiPost(page.request, "/users", {
    nom: "MenuDepart", prenom: `E2e${PASSAGE}`, matricule: `MENUD-${PASSAGE}`, statut: "actif",
  });
  await apiPost(page.request, `/lifecycle/depart/${partant.id}`, { date_sortie: "2099-12-31" });

  const rh = { username: `rh.menu.${PASSAGE.toLowerCase()}`, password: `Rh-${randomBytes(12).toString("hex")}-Aa1` };
  const lecture = { username: `lec.menu.${PASSAGE.toLowerCase()}`, password: `Le-${randomBytes(12).toString("hex")}-Aa1` };
  await apiPost(page.request, "/auth/accounts", { ...rh, role: "rh", portee_globale: true, nom_affiche: "RH menu" });
  await apiPost(page.request, "/auth/accounts", { ...lecture, role: "lecture", portee_globale: true, nom_affiche: "Lecture menu" });

  const { baseURL, storageState } = test.info().project.use;

  async function auditerMenu(vue, role, theme) {
    const nav = vue.getByRole("navigation", { name: "Navigation principale" });
    await expect(nav.getByRole("link", { name: "Aujourd'hui" })).toBeVisible();
    const btnParc = nav.getByRole("button", { name: /^Parc/ });
    const btnPersonnes = nav.getByRole("button", { name: /^Personnes/ });
    await expect(btnParc).toHaveAttribute("aria-expanded", "true");
    await expect(btnPersonnes).toHaveAttribute("aria-expanded", "true");
    await expect(nav.locator('a[href="/utilisateurs"] .k-libelle-menu')).toHaveText("Salariés");
    await expect(nav.locator('a[href="/sorties"] .k-libelle-menu')).toHaveText("Arrivées et départs");

    if (role === "informatique") {
      await expect(nav.locator('a[href="/tickets"] .k-libelle-menu')).toHaveText("Support");
      const btnAdmin = nav.getByRole("button", { name: /^Administration/ });
      await expect(btnAdmin).toHaveAttribute("aria-expanded", "false");
      await expect(nav.locator('a[href="/utilisateurs"] .k-nb-menu')).toBeVisible();
      await expect(nav.locator('a[href="/sorties"] .k-nb-menu')).toBeVisible();
    } else {
      await expect(nav.locator('a[href="/tickets"]')).toHaveCount(0);
      await expect(nav.getByRole("button", { name: /^Administration/ })).toHaveCount(0);
    }

    if (role === "rh") {
      await expect(nav.locator('a[href="/utilisateurs"] .k-nb-menu')).toBeVisible();
      await expect(nav.locator('a[href="/sorties"] .k-nb-menu')).toBeVisible();
    }
    if (role === "lecture") {
      // Minimisation : aucun compteur arrivees ni departs cote client pour lecture.
      await expect(nav.locator('a[href="/utilisateurs"] .k-nb-menu')).toHaveCount(0);
      await expect(nav.locator('a[href="/sorties"] .k-nb-menu')).toHaveCount(0);
    }

    // Replier Personnes : les compteurs s'agregent dans le bouton de l'espace (pour IT et RH).
    await btnPersonnes.click();
    await expect(btnPersonnes).toHaveAttribute("aria-expanded", "false");
    if (role === "informatique" || role === "rh") {
      await expect(btnPersonnes.locator(".k-nb-menu")).toBeVisible();
    }

    const resAxe = await new AxeBuilder({ page: vue }).include("aside.k-laterale").withTags(REGLES_WCAG).analyze();
    const bloquantes = resAxe.violations
      .filter((v) => v.impact === "critical" || v.impact === "serious")
      .map((v) => `${v.id} (${v.impact})`);
    expect(bloquantes, `axe-core menu ${role} (${theme})`).toEqual([]);

    // Rouvrir pour verifier aussi l'etat deplie dans le meme passage.
    await btnPersonnes.click();
    await expect(btnPersonnes).toHaveAttribute("aria-expanded", "true");
  }

  for (const theme of ["light", "dark"]) {
    // 1. Informatique (session partagee)
    const ctxIt = await browser.newContext({
      baseURL, ignoreHTTPSErrors: true, storageState, colorScheme: theme, viewport: { width: 1440, height: 900 },
    });
    try {
      const vue = await ctxIt.newPage();
      await vue.goto("/");
      await expect(vue.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
      await auditerMenu(vue, "informatique", theme);
    } finally {
      await ctxIt.close();
    }

    // 2. RH et Lecture
    for (const [role, compte] of [["rh", rh], ["lecture", lecture]]) {
      const ctx = await browser.newContext({
        baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] },
        colorScheme: theme, viewport: { width: 1440, height: 900 },
      });
      try {
        const vue = await ctx.newPage();
        await seConnecter(vue, compte);
        await expect(vue.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
        await auditerMenu(vue, role, theme);
      } finally {
        await ctx.close();
      }
    }
  }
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
