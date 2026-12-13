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
import { CSS_ESPACEMENTS_1412, FENETRE_ZOOM_200, REGLES_WCAG, mesurerDebordementEtTroncature } from "../accessibilite/rapport.js";

import { ID_CONFIRMATION_SIMULEE, simulerAValider, simulerCarteConfirmation } from "../accessibilite/simulations.js";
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

test("menu principal : compteur lu avec son sens et menu expose en liste (ariaSnapshot)", async ({ page }) => {
  // Donnee fictive : un ticket ouvert pour garantir une pastille "a traiter" non nulle sur Support.
  await apiPost(page.request, "/tickets", {
    nature_code: "panne_materiel", criticite: "moyenne",
    titre: `Ticket aria ${PASSAGE}`, description: "Donnee fictive de test.",
  });

  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Navigation principale" });
  await expect(nav.getByRole("list").first()).toBeVisible();

  const itemSupport = nav.getByRole("listitem").filter({ has: page.getByRole("link", { name: /^Support/ }) });
  await expect(itemSupport).toMatchAriaSnapshot(`
    - listitem:
      - link /^Support \\d+ à traiter$/
  `);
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

// Lot P4a : zoom 200 % (WCAG 1.4.4) et espacements 1.4.12 (WCAG 1.4.12) mesures automatiquement sur les
// etats transitoires (feuille, carte de confirmation, erreur de connexion), en theme clair et sombre.
// Seules les mesures le sont (debordement, troncature, perte de fonction) : la lisibilite et la pertinence
// restent a verifier a la main (docs/AUDIT-RGAA-PROTOCOLE.md, section 5).

const ETATS_TRANSITOIRES = ["feuille", "carte-confirmation", "erreur-connexion"];

async function ouvrirEtatTransitoire(vue, etat) {
  if (etat === "feuille") {
    await vue.goto("/utilisateurs");
    await vue.getByRole("button", { name: "Ajouter un salarié…" }).click();
    await expect(vue.getByRole("dialog", { name: "Ajouter un salarié" })).toBeVisible();
  } else if (etat === "carte-confirmation") {
    await simulerCarteConfirmation(vue);
    await vue.goto(`/confirmations/${ID_CONFIRMATION_SIMULEE}`);
    await expect(vue.getByRole("heading", { name: "Confirmation CF-0001" })).toBeVisible();
    await expect(vue.locator("section.carte-kikan")).toBeVisible();
  } else {
    await seConnecter(vue, { username: "inconnu.e2e@exemple.test", password: "pas-le-bon-mot-de-passe" });
    await expect(vue.getByRole("alert")).toHaveText("Identifiant ou mot de passe incorrect.");
  }
}

async function verifierSansDebordementNiTroncature(vue, etat, theme, mode) {
  const { debordementHorizontal, tronques } = await mesurerDebordementEtTroncature(vue);
  expect(debordementHorizontal, `${mode} ${etat} (${theme}) : défilement horizontal de la page`).toBe(false);
  expect(tronques, `${mode} ${etat} (${theme}) : textes tronqués`).toEqual([]);
}

test("zoom 200 % (fenêtre 1280 px ramenée à 640 px CSS, WCAG 1.4.4) : les états transitoires refluent et restent utilisables", async ({ browser }) => {
  const { baseURL, storageState } = test.info().project.use;
  for (const theme of ["light", "dark"]) {
    for (const etat of ETATS_TRANSITOIRES) {
      const contexte = await browser.newContext({
        baseURL,
        ignoreHTTPSErrors: true,
        colorScheme: theme,
        viewport: FENETRE_ZOOM_200,
        storageState: etat === "erreur-connexion" ? { cookies: [], origins: [] } : storageState,
      });
      try {
        const vue = await contexte.newPage();
        await ouvrirEtatTransitoire(vue, etat);
        await verifierSansDebordementNiTroncature(vue, etat, theme, "zoom 200 %");
        if (etat === "feuille") {
          const feuille = vue.getByRole("dialog", { name: "Ajouter un salarié" });
          const boite = await feuille.boundingBox();
          expect(boite.x).toBeGreaterThanOrEqual(0);
          expect(boite.y).toBeGreaterThanOrEqual(0);
          expect(boite.x + boite.width).toBeLessThanOrEqual(FENETRE_ZOOM_200.width + 1);
          expect(boite.y + boite.height).toBeLessThanOrEqual(FENETRE_ZOOM_200.height + 1);
          await vue.keyboard.press("Escape");
          await expect(feuille).toHaveCount(0);
        }
        if (etat === "erreur-connexion") {
          await expect(vue.getByRole("alert")).toBeVisible();
        }
      } finally {
        await contexte.close();
      }
    }
  }
});

test("espacements 1.4.12 injectés (WCAG 1.4.12) : les états transitoires ne débordent pas et aucun texte n'est tronqué", async ({ browser }) => {
  const { baseURL, storageState } = test.info().project.use;
  for (const theme of ["light", "dark"]) {
    for (const etat of ETATS_TRANSITOIRES) {
      const contexte = await browser.newContext({
        baseURL,
        ignoreHTTPSErrors: true,
        colorScheme: theme,
        viewport: { width: 1440, height: 900 },
        storageState: etat === "erreur-connexion" ? { cookies: [], origins: [] } : storageState,
      });
      try {
        const vue = await contexte.newPage();
        await ouvrirEtatTransitoire(vue, etat);
        await vue.addStyleTag({ content: CSS_ESPACEMENTS_1412 });
        await verifierSansDebordementNiTroncature(vue, etat, theme, "espacements 1.4.12");
        if (etat === "carte-confirmation") {
          await expect(vue.locator("section.carte-kikan")).toContainText("Expire dans");
        }
        if (etat === "erreur-connexion") {
          await expect(vue.getByRole("alert")).toBeVisible();
        }
      } finally {
        await contexte.close();
      }
    }
  }
});

// Lot P5-g1 (S30, criteres 10.11 et 10.12) : a 320 px, sans puis avec les espacements 1.4.12, la page ne defile pas
// horizontalement. /a-valider : le texte masque des en-tetes (position absolue) restait hors du conteneur defilant ;
// les boutons .k-btn (white-space: nowrap) debordaient avec les espacements.
const ECRANS_320_ESPACES = ["/a-valider", "/materiel", "/utilisateurs", "/tickets", "/besoins", "/journal", "/compte"];

test("320 px : /a-valider et les ecrans de liste ne defilent pas horizontalement, avec et sans espacements 1.4.12", async ({ browser }) => {
  const { baseURL, storageState } = test.info().project.use;
  for (const theme of ["light", "dark"]) {
    const contexte = await browser.newContext({
      baseURL, ignoreHTTPSErrors: true, colorScheme: theme, viewport: { width: 320, height: 700 }, storageState,
    });
    try {
      const vue = await contexte.newPage();
      for (const chemin of ECRANS_320_ESPACES) {
        if (chemin === "/a-valider") await simulerAValider(vue);
        await vue.goto(chemin);
        await expect(vue.getByRole("heading", { level: 1 })).toBeVisible();
        for (const espaces of [false, true]) {
          if (espaces) await vue.addStyleTag({ content: CSS_ESPACEMENTS_1412 });
          const { debordementHorizontal } = await mesurerDebordementEtTroncature(vue);
          expect(debordementHorizontal, `${chemin} (${theme}${espaces ? ", espacements 1.4.12" : ""}) : defilement horizontal de la page`).toBe(false);
        }
      }
    } finally {
      await contexte.close();
    }
  }
});

// Lot P5-c (fiche P5-7, #166, RGAA 11.11) : un 422 affiche un message lisible nommant le champ
// (sans JSON brut ni « Value error »), et le focus va sur le champ en erreur, pas sur <body>.
test("erreur 422 « Nouveau compte » avec identifiant invalide : message lisible et focus sur le champ", async ({ page }) => {
  await page.goto("/comptes");
  await page.getByRole("button", { name: "Nouveau compte…" }).click();
  const feuille = page.getByRole("dialog", { name: "Nouveau compte" });
  await expect(feuille).toBeVisible();

  const identifiant = feuille.getByLabel("Identifiant");
  await identifiant.fill("INVALIDE avec espaces");
  await feuille.getByLabel("Nom de la personne").fill("Compte fictif 422");
  await feuille.getByLabel("Rôle").selectOption("lecture");
  await feuille.getByLabel("Toute l'organisation").check();
  await feuille.getByRole("button", { name: "Créer le compte" }).click();

  const alerte = feuille.getByRole("alert");
  await expect(alerte).toBeVisible();
  const texte = await alerte.innerText();
  expect(texte).toContain("Identifiant");
  expect(texte).not.toContain("{");
  expect(texte).not.toContain('"detail"');
  expect(texte).not.toMatch(/Value error/);
  await expect(identifiant).toBeFocused();
});

// Lot P5-g2 (#166) : retour du focus (12.8), pointeur annulable (13.11), changement de contexte (7.4), regroupements (11.8).
const MARQUE_G2 = `E2E-G2-${PASSAGE}`;

async function creerMaterielG2(page, suffixe, type) {
  return apiPost(page.request, "/assets", {
    identifiant_interne: `${MARQUE_G2}-${suffixe}`, type, marque: "Iiyama", modele: "ProLite", statut: "stock",
  });
}

test("lot de materiel : Echap sur la confirmation rend le focus au declencheur (supprimer et reformer)", async ({ page }) => {
  await creerMaterielG2(page, "L1", "Écran");
  await creerMaterielG2(page, "L2", "Écran");
  await page.goto(`/materiel?q=${MARQUE_G2}-L`);
  await page.getByRole("button", { name: "Tout cocher (2)" }).click();

  for (const nom of ["Supprimer la sélection…", "Réformer la sélection…"]) {
    const declencheur = page.getByRole("button", { name: nom });
    await declencheur.focus();
    await page.keyboard.press("Enter");
    const boite = page.getByRole("alertdialog");
    await expect(boite).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(boite).toHaveCount(0);
    await expect(declencheur).toBeFocused();
  }
});

test("lot de salaries : Echap sur la confirmation rend le focus au declencheur", async ({ page }) => {
  const nom = `Zzg2${PASSAGE}`;
  await apiPost(page.request, "/users", { nom, prenom: "Demo", matricule: `${MARQUE_G2}-S`, email: `g2.${PASSAGE.toLowerCase()}@exemple.test` });
  await page.goto("/utilisateurs");
  await page.getByRole("searchbox", { name: "Rechercher un salarié" }).fill(nom);
  await page.getByRole("button", { name: "Tout cocher (1)" }).click();
  const declencheur = page.getByRole("button", { name: "Supprimer la sélection…" });
  await declencheur.focus();
  await page.keyboard.press("Enter");
  const boite = page.getByRole("alertdialog");
  await expect(boite).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(boite).toHaveCount(0);
  await expect(declencheur).toBeFocused();
});

test("autocompletion : le choix attend le relachement de la souris, Entree choisit toujours", async ({ page }) => {
  await creerMaterielG2(page, "AC", "Écran");
  await page.goto("/materiel");
  await page.getByRole("button", { name: "Ajouter du matériel…" }).click();
  const champ = page.locator("#materiel-type");
  await champ.fill("Écr");
  const option = page.locator(".ac-list").getByRole("option", { name: "Écran", exact: true });
  await expect(option).toBeVisible();

  await option.hover();
  await page.mouse.down();
  await expect(champ).toHaveValue("Écr");
  await page.mouse.move(0, 0);
  await page.mouse.up();  // relache hors de l'option : choix annule
  await expect(champ).toHaveValue("Écr");

  await option.click();
  await expect(champ).toHaveValue("Écran");

  await champ.fill("Écr");
  await expect(option).toBeVisible();
  await champ.press("ArrowDown");
  await champ.press("Enter");
  await expect(champ).toHaveValue("Écran");
});

test("periode de revue : changer la liste n'ouvre rien, Appliquer ouvre la confirmation", async ({ page }) => {
  const nom = `Appli G2 ${PASSAGE}`;
  await apiPost(page.request, "/applications", { nom });
  await page.goto("/acces");
  const liste = page.getByLabel(`Période de revue de ${nom}`, { exact: true });
  const initiale = await liste.inputValue();
  await liste.selectOption("3");
  await expect(page.getByRole("dialog").or(page.getByRole("alertdialog"))).toHaveCount(0);

  const appliquer = page.getByRole("button", { name: `Appliquer la période de revue de ${nom}` });
  await appliquer.focus();
  await page.keyboard.press("Enter");
  const boite = page.getByRole("dialog").or(page.getByRole("alertdialog"));  // alertdialog si l'echeance devient en retard
  await expect(boite).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(boite).toHaveCount(0);
  await expect(appliquer).toBeFocused();
  await expect(liste).toHaveValue(initiale);

  // confirmation : la periode choisie est bien enregistree (relue apres rechargement)
  await liste.selectOption("3");
  await appliquer.click();
  await boite.getByRole("button", { name: "Confirmer le changement" }).click();
  await expect(page.getByText(`Période de revue de ${nom} enregistrée`)).toBeVisible();
  await page.reload();
  await expect(liste).toHaveValue("3");

  // regions de meme nom (O4) : la section et le tableau du catalogue ne portent plus le meme nom
  await expect(page.getByRole("region", { name: "Catalogue des applications", exact: true })).toHaveCount(1);
});

test("periode de revue : une double activation pendant l'apercu n'ouvre qu'une confirmation, la premiere", async ({ page }) => {
  const [premiere, seconde] = [`Appli G2 A ${PASSAGE}`, `Appli G2 B ${PASSAGE}`];
  await apiPost(page.request, "/applications", { nom: premiere });
  await apiPost(page.request, "/applications", { nom: seconde });

  let liberer;
  const barriere = new Promise((resolve) => { liberer = resolve; });
  let apercus = 0;
  await page.route("**/api/parametres/revue-acces/applications/*", async (route) => {
    apercus += 1;
    await barriere;
    await route.continue();
  });
  await page.goto("/acces");
  for (const nom of [premiere, seconde]) await page.getByLabel(`Période de revue de ${nom}`, { exact: true }).selectOption("3");
  const bouton = (nom) => page.getByRole("button", { name: `Appliquer la période de revue de ${nom}` });
  await bouton(premiere).click();
  await bouton(premiere).click();
  await bouton(seconde).click();
  liberer();

  const boite = page.getByRole("dialog").or(page.getByRole("alertdialog"));
  await expect(boite).toHaveAccessibleName(new RegExp(`^Période de revue de ${premiere}`));
  await page.waitForLoadState("networkidle");
  expect(apercus, "un seul apercu demande").toBe(1);
  await expect(boite).toHaveAccessibleName(new RegExp(`^Période de revue de ${premiere}`));
  await page.keyboard.press("Escape");
  await expect(boite).toHaveCount(0);
  await expect(bouton(premiere)).toBeFocused();

  // le verrou est libere : l'autre application reste utilisable
  await bouton(seconde).click();
  await expect(boite).toHaveAccessibleName(new RegExp(`^Période de revue de ${seconde}`));
  await page.keyboard.press("Escape");
});

test("nouveau ticket : le materiel concerne se cherche a la frappe et se choisit au clavier", async ({ page }) => {
  await creerMaterielG2(page, "T1", "Écran");
  await creerMaterielG2(page, "T2", "Smartphone");
  await page.goto("/tickets");
  await page.getByRole("button", { name: "Nouveau ticket…" }).click();
  const feuille = page.getByRole("dialog", { name: "Nouveau ticket" });
  const champ = feuille.getByRole("combobox", { name: "Matériel concerné (tout le parc)" });
  await champ.fill(`${MARQUE_G2}-T1`);
  const option = feuille.getByRole("option", { name: new RegExp(`${MARQUE_G2}-T1`) });
  await expect(option).toHaveCount(1);
  await expect(feuille.getByRole("option", { name: new RegExp(`${MARQUE_G2}-T2`) })).toHaveCount(0);
  await champ.press("ArrowDown");
  await champ.press("Enter");
  await expect(champ).toHaveValue(new RegExp(`${MARQUE_G2}-T1`));

  // T2 se trouve par sa propre recherche
  await champ.fill(`${MARQUE_G2}-T2`);
  await expect(feuille.getByRole("option", { name: new RegExp(`${MARQUE_G2}-T2`) })).toHaveCount(1);
  await expect(feuille.getByRole("option", { name: new RegExp(`${MARQUE_G2}-T1`) })).toHaveCount(0);
});

test("nouveau ticket : le menu du materiel affecte au salarie reste groupe par type", async ({ page }) => {
  const nom = `Groupe${PASSAGE}`;
  const salarie = await apiPost(page.request, "/users", { nom, prenom: "Alex", matricule: `G2-${PASSAGE}`, email: `alex.g2.${PASSAGE.toLowerCase()}@exemple.test` });
  const t1 = await creerMaterielG2(page, "G1", "Écran");
  const t2 = await creerMaterielG2(page, "G2", "Smartphone");
  await apiPost(page.request, "/assignments", { user_id: salarie.id, asset_ids: [t1.id, t2.id], cree_par: "informatique", sans_charte: true });
  await page.goto("/tickets");
  await page.getByRole("button", { name: "Nouveau ticket…" }).click();
  const feuille = page.getByRole("dialog", { name: "Nouveau ticket" });
  await feuille.getByRole("combobox", { name: "Salarié" }).fill(nom);
  await feuille.getByRole("option", { name: new RegExp(nom) }).click();
  const liste = feuille.getByLabel("Matériel concerné (affecté à ce salarié)");
  await expect(liste.locator('optgroup[label="Écran"] option', { hasText: `${MARQUE_G2}-G1` })).toHaveCount(1);
  await expect(liste.locator('optgroup[label="Smartphone"] option', { hasText: `${MARQUE_G2}-G2` })).toHaveCount(1);
});
