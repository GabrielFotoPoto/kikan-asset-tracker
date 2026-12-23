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

// Socle de la charte « Clarté » (lot 4) : palette Ctrl K filtrée par le serveur et utilisable au clavier, thème qui suit
// le système, raccourcis Ctrl Entrée / Échap / lettres dans une liste, panneau de détail et feuille.
import { randomBytes } from "node:crypto";
import { expect, test } from "@playwright/test";
import { PASSAGE, apiPost, seConnecter } from "../lib/session.js";

const touche = (page) => (process.platform === "darwin" ? "Meta" : "Control");

async function ouvrirPalette(page) {
  await page.keyboard.press(`${touche(page)}+k`);
  const champ = page.getByRole("combobox", { name: /Rechercher une page/ });
  await expect(champ).toBeFocused();
  return champ;
}

test("palette : ouverture par Ctrl K, combobox et listbox, flèches, Entrée et Échap", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
  const champ = await ouvrirPalette(page);
  const liste = page.getByRole("listbox", { name: "Résultats" });
  await expect(champ).toHaveAttribute("aria-controls", "pal-liste");
  await expect(liste.getByRole("option").first()).toBeVisible();
  await expect(page.locator("dialog.palette [role=status]")).toHaveText(/résultats?, flèches/);

  // Le terme ne passe jamais dans l'adresse : POST /palette, corps JSON.
  const requete = page.waitForRequest((r) => r.url().includes("/api/palette"));
  await champ.fill("paramétrage");
  const envoyee = await requete;
  expect(envoyee.method()).toBe("POST");
  expect(envoyee.url()).not.toContain("param");
  await expect(liste.getByRole("option", { name: /Paramétrage/ })).toBeVisible();
  await expect(liste.getByRole("option")).toHaveCount(1);
  await expect(liste.getByRole("option").first()).toHaveAttribute("aria-selected", "true");
  await expect(champ).toHaveAttribute("aria-activedescendant", "pal-opt-0");

  await champ.fill("zzz-aucune-entree");
  await expect(page.locator("dialog.palette [role=status]")).toHaveText("Aucun résultat pour « zzz-aucune-entree »");

  await champ.fill("rapports");
  await expect(liste.getByRole("option", { name: /Rapports/ })).toBeVisible();
  await champ.press("Enter");
  await expect(page).toHaveURL(/\/statistiques$/);
  await expect(page.locator("dialog.palette")).toHaveCount(0);

  // Entree tapee aussitot apres la saisie, avant la reponse : elle vaut pour le terme tape, pas pour l'ancienne liste.
  const vite = await ouvrirPalette(page);
  await vite.pressSequentially("rgpd", { delay: 0 });
  await vite.press("Enter");
  await expect(page).toHaveURL(/\/rgpd$/);

  await ouvrirPalette(page);
  await page.keyboard.press("Escape");
  await expect(page.locator("dialog.palette")).toHaveCount(0);
});

test("palette et actions fréquentes d'un compte RH : aucune action ni page réservée à l'informatique", async ({ page, browser }) => {
  const rh = { username: `rh.charte.${PASSAGE.toLowerCase()}`, password: `Rh-${randomBytes(12).toString("hex")}-Aa1` };
  await apiPost(page.request, "/auth/accounts", { ...rh, role: "rh", portee_globale: true, nom_affiche: "RH charte" });
  const { baseURL } = test.info().project.use;
  const contexte = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
  try {
    const vue = await contexte.newPage();
    await seConnecter(vue, rh);
    await expect(vue.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
    const puces = vue.getByRole("list", { name: "Actions fréquentes" });
    await expect(puces.getByRole("link")).toHaveCount(4);
    for (const autorise of ["Préparer une arrivée", "Saisir un besoin", "Déclarer un départ", "Examiner les accès"]) {
      await expect(puces.getByRole("link", { name: autorise })).toBeVisible();
    }
    for (const interdit of ["Ouvrir un ticket", "Remettre du matériel"]) {
      await expect(puces.getByRole("link", { name: interdit })).toHaveCount(0);
    }
    const champ = await ouvrirPalette(vue);
    const liste = vue.getByRole("listbox", { name: "Résultats" });
    await expect(liste.getByRole("option", { name: /Ajouter un salarié/ })).toBeVisible();
    for (const reserve of [/Créer un ticket/, /Importer un fichier/, /Paramétrage/, /Journal d'audit/]) {
      await expect(liste.getByRole("option", { name: reserve })).toHaveCount(0);
    }
    await champ.fill("import");
    await expect(vue.locator("dialog.palette [role=status]")).toHaveText("Aucun résultat pour « import »");
  } finally {
    await contexte.close();
  }
});

test("thème : suit le système par défaut, choix Nuit et Clair mémorisés dans Mon compte", async ({ browser }) => {
  const { baseURL, storageState } = test.info().project.use;
  const contexte = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState, colorScheme: "dark" });
  try {
    const page = await contexte.newPage();
    await page.goto("/compte");
    await expect(page.getByRole("heading", { name: "Mon compte" })).toBeVisible();
    const fond = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    expect(await page.evaluate(() => document.documentElement.getAttribute("data-theme"))).toBeNull();
    expect(await fond()).toBe("rgb(12, 18, 34)");
    const theme = page.getByRole("group", { name: "Thème de l'interface" });
    await expect(theme.getByRole("button", { name: "Système" })).toHaveAttribute("aria-pressed", "true");
    await theme.getByRole("button", { name: "Clair" }).click();
    await expect(theme.getByRole("button", { name: "Clair" })).toHaveAttribute("aria-pressed", "true");
    expect(await fond()).toBe("rgb(242, 242, 245)");
    await page.reload();
    expect(await page.evaluate(() => document.documentElement.getAttribute("data-theme"))).toBe("light");
    await page.getByRole("group", { name: "Thème de l'interface" }).getByRole("button", { name: "Nuit" }).click();
    await expect(page.getByRole("group", { name: "Thème de l'interface" }).getByRole("button", { name: "Nuit" })).toHaveAttribute("aria-pressed", "true");
    expect(await page.evaluate(() => document.documentElement.getAttribute("data-theme"))).toBe("dark");
    expect(await fond()).toBe("rgb(12, 18, 34)");
    await page.getByRole("group", { name: "Thème de l'interface" }).getByRole("button", { name: "Système" }).click();
    expect(await fond()).toBe("rgb(12, 18, 34)");
  } finally {
    await contexte.close();
  }
});

test("Mon compte : feuille du mot de passe, Échap rend le focus, Ctrl Entrée valide", async ({ page }) => {
  await page.goto("/compte");
  const bouton = page.getByRole("button", { name: "Changer le mot de passe…" });
  await bouton.click();
  const feuille = page.getByRole("dialog", { name: "Changer le mot de passe" });
  await expect(feuille).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(feuille).toBeHidden();
  await expect(bouton).toBeFocused();

  await bouton.click();
  await feuille.getByLabel("Mot de passe actuel").fill("mauvais-mot-de-passe-1");
  await feuille.getByLabel("Nouveau mot de passe").fill("Nouveau-mdp-charte-2026");
  await feuille.getByLabel("Confirmation").fill("Autre-mdp-charte-2026");
  await page.keyboard.press(`${touche(page)}+Enter`);
  // Ctrl Entree a bien soumis : la verification locale refuse deux nouveaux mots de passe differents.
  await expect(feuille.getByRole("alert")).toHaveText("Les deux nouveaux mots de passe sont différents.");
});

test("raccourcis d'une lettre : désactivables, et sans effet hors d'une liste qui a le focus", async ({ page }) => {
  await page.goto("/compte");
  const inter = page.getByRole("switch", { name: /Raccourcis d'une seule lettre/ });
  await expect(inter).toHaveAttribute("aria-checked", "true");
  await inter.click();
  await expect(inter).toHaveAttribute("aria-checked", "false");
  expect(await page.evaluate(() => localStorage.getItem("kikan_raccourcis_lettres"))).toBe("non");
  await inter.click();
  await expect(inter).toHaveAttribute("aria-checked", "true");
  // Une lettre tapee hors liste ne fait rien (ni navigation ni ouverture).
  await page.keyboard.press("j");
  await expect(page).toHaveURL(/\/compte$/);
});

test("accueil Aujourd'hui : champ central, actions fréquentes, cartes d'attention et d'état du parc, libellés du menu entiers à 1440 px et liste au clavier", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  // Un depart fictif garantit au moins une ligne dans « Départs à suivre » et une carte d'attention.
  const fiche = await apiPost(page.request, "/users", { nom: "Fictif", prenom: `Charte${PASSAGE}`, matricule: `CHARTE-${PASSAGE}`,
    email: `charte.${PASSAGE.toLowerCase()}@exemple.test` });
  await apiPost(page.request, `/lifecycle/depart/${fiche.id}`, { date_sortie: "2099-12-31" });
  const appels = [];
  page.on("request", (req) => {
    const p = new URL(req.url()).pathname;
    if (p === "/api/accueil" || p === "/api/users" || p === "/api/assets") appels.push(p);
  });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
  await expect(page.locator(".k-resume-accueil")).toContainText(/demande(?:nt)? votre attention :/);
  const puces = page.getByRole("list", { name: "Actions fréquentes" });
  await expect(puces.getByRole("link")).toHaveCount(4);
  for (const action of ["Préparer une arrivée", "Ouvrir un ticket", "Remettre du matériel", "Déclarer un départ"]) {
    await expect(puces.getByRole("link", { name: action })).toBeVisible();
  }
  await expect(page.getByRole("list", { name: "À traiter" }).getByRole("link").first()).toBeVisible();
  await expect(page.getByRole("list", { name: "État du parc" }).getByRole("link").first()).toBeVisible();
  expect(appels).toContain("/api/accueil");
  expect(appels).not.toContain("/api/users");
  expect(appels).not.toContain("/api/assets");
  // Lot B2 : « Renouvellements » n'est plus une entree du menu (vue de la destination Matériel) ; le libelle long
  // restant du Parc/Personnes passe a la ligne au lieu d'etre coupe.
  await expect(page.locator('.k-laterale nav a[href="/renouvellements"]')).toHaveCount(0);
  const libelleLong = page.locator('.k-laterale nav a[href="/sorties"] .k-libelle-menu');
  await expect(libelleLong).toBeVisible();
  const deborde = await libelleLong.evaluate((el) => el.scrollWidth > el.clientWidth);
  expect(deborde).toBe(false);
  await expect(page.getByRole("banner").getByRole("button", { name: "Rechercher ou aller à…" })).toBeVisible();
  await page.getByRole("banner").getByRole("button", { name: "Rechercher ou aller à…" }).click();
  await expect(page.getByRole("combobox", { name: /Rechercher une page/ })).toBeFocused();
  await page.keyboard.press("Escape");

  await expect(page.getByRole("button", { name: /^En départ \(/ })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("button", { name: /^Sortis récents \(/ })).toBeVisible();
  await expect(page.getByRole("link", { name: "Voir toutes les sorties" })).toHaveAttribute("href", "/sorties");

  const lignes = page.getByRole("table", { name: /Salariés en départ/ }).locator("tbody tr");
  const ligne = lignes.filter({ hasText: `Charte${PASSAGE}` });
  await expect(ligne).toHaveCount(1);
  await lignes.first().focus();
  // J et Fin : la ligne suivante puis la derniere prennent le focus (tabindex mobile) ; Debut revient en tete.
  if (await lignes.count() > 1) {
    await page.keyboard.press("j");
    await expect(lignes.nth(1)).toBeFocused();
  }
  await page.keyboard.press("End");
  await expect(lignes.last()).toBeFocused();
  await page.keyboard.press("Home");
  await expect(lignes.first()).toBeFocused();
  await ligne.focus();
  await page.keyboard.press("Enter");
  const panneau = page.getByRole("complementary").filter({ has: page.getByRole("button", { name: "Fermer le panneau" }) });
  await expect(panneau).toBeVisible();
  await expect(panneau.getByRole("heading", { level: 2 })).toBeFocused();
  await expect(panneau.getByText(`CHARTE-${PASSAGE}`)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(panneau).toHaveCount(0);
  await expect(ligne).toBeFocused();
});

test("accueil Aujourd'hui : champ central « Que voulez-vous faire ? » en POST /api/palette, navigation clavier et sans terme dans l'URL", async ({ page }) => {
  await page.goto("/");
  const champ = page.getByRole("combobox", { name: /Que voulez-vous faire/ });
  const liste = page.getByRole("listbox", { name: "Résultats de la recherche" });
  const requete = page.waitForRequest((r) => r.url().includes("/api/palette"));
  await champ.fill("rapports");
  const envoyee = await requete;
  expect(envoyee.method()).toBe("POST");
  expect(envoyee.url()).not.toContain("rapports");
  await expect(liste.getByRole("option", { name: /Rapports/ })).toBeVisible();
  await expect(page.locator(".k-hero [role=status]")).toHaveText(/résultats?, flèches/);
  await champ.press("Enter");
  await expect(page).toHaveURL(/\/statistiques$/);
});

test("accueil Aujourd'hui : état « Tout est à jour » et phrase de résumé sans élément à traiter", async ({ page }) => {
  await page.route("**/api/accueil", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify({
      utilisateurs: { total: 42, en_depart: 0 },
      actifs: { total: 80, affecte: 65, stock: 15 },
      compteurs: { besoins: 0, anomalies: 0, retard: 0 },
      departs: { limite: 50, en_depart: [], en_depart_total: 0, sortis_recents: [], sortis_recents_total: 0 },
    }),
  }));
  await page.route("**/api/accueil/compteurs", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify({ besoins: 0, anomalies: 0, retard: 0 }),
  }));
  await page.route("**/api/revues/anomalies", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify({ count: 0 }),
  }));
  await page.route("**/api/confirmations/compteur", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify({ en_attente: 0, delegations_actives: 0 }),
  }));
  await page.route("**/api/tickets/compteurs", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify({ nouveaux: 0 }),
  }));
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Tout est à jour" })).toBeVisible();
  await expect(page.locator(".k-resume-accueil")).toHaveText("Tout est à jour sur votre périmètre. Vous pouvez préparer la suite sans urgence.");
  await expect(page.getByRole("list", { name: "À traiter" })).toHaveCount(0);
  await expect(page.getByRole("list", { name: "État du parc" }).getByRole("link")).toHaveCount(4);
  await page.unroute("**/api/accueil");
  await page.unroute("**/api/accueil/compteurs");
  await page.unroute("**/api/revues/anomalies");
  await page.unroute("**/api/confirmations/compteur");
  await page.unroute("**/api/tickets/compteurs");
});

test("tableau de bord : à 390 px, aucun défilement horizontal (en-tête à halo compris) et le libellé précède le chiffre", async ({ page }) => {
  await page.route("**/api/accueil", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify({
      utilisateurs: { total: 12, en_depart: 1 },
      actifs: { total: 20, affecte: 15, stock: 5 },
      compteurs: { besoins: 1, anomalies: 0, retard: 0 },
      departs: { limite: 50, en_depart: [], en_depart_total: 1, sortis_recents: [], sortis_recents_total: 0 },
    }),
  }));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
  await expect(page.locator(".k-carte-attention").first()).toBeVisible();
  const depasse = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(depasse, "défilement horizontal de la page").toBe(false);
  // Ordre de lecture : le libellé vient avant le nombre dans le DOM (le nombre est placé en premier par CSS seulement).
  const ordre = await page.locator(".k-carte-attention").first().evaluate((li) => {
    const l = li.querySelector(".k-attention-l"), n = li.querySelector(".k-attention-n");
    return Boolean(l.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING);
  });
  expect(ordre).toBe(true);
  await page.unroute("**/api/accueil");
});

test("tableau de bord : états chargement puis indisponible explicites (aucun faux zéro)", async ({ page }) => {
  let debloquer;
  const attente = new Promise((r) => { debloquer = r; });
  await page.route("**/api/accueil", async (route) => {
    await attente;
    await route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Service temporairement indisponible" }),
    });
  });
  await page.goto("/");
  const statutChargement = page.getByRole("status").filter({ hasText: "Chargement du tableau de bord..." });
  await expect(statutChargement).toBeVisible();
  await expect(page.getByRole("list", { name: "État du parc" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Tout est à jour" })).toHaveCount(0);
  await expect(page.getByText("Aucun départ en cours.")).toHaveCount(0);

  debloquer();
  const statutIndispo = page.getByRole("status").filter({ hasText: "Les données du tableau de bord sont temporairement indisponibles." });
  await expect(statutIndispo).toBeVisible();
  await expect(page.getByRole("button", { name: "Réessayer" })).toBeVisible();
  await expect(page.getByRole("list", { name: "État du parc" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Tout est à jour" })).toHaveCount(0);
  await page.unroute("**/api/accueil");
});

test("tableau de bord : note de troncature annoncée (role=status), ordre précisé et reliée au tableau (aria-describedby)", async ({ page }) => {
  const enDepartMock = Array.from({ length: 50 }, (_, i) => ({
    id: i + 1, nom: `Martin${i}`, prenom: "Alice", matricule: `M${i + 1}`, statut: "en_depart", date_sortie: "2026-12-20",
  }));
  const sortisMock = Array.from({ length: 50 }, (_, i) => ({
    id: 100 + i, nom: `Durand${i}`, prenom: "Luc", matricule: `S${i + 1}`, statut: "sorti", date_sortie: "2026-11-28",
  }));
  await page.route("**/api/accueil", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        utilisateurs: { total: 120, en_depart: 73 },
        actifs: { total: 200, affecte: 150, stock: 30 },
        compteurs: { besoins: 2, anomalies: 1, retard: 0 },
        departs: {
          limite: 50,
          en_depart: enDepartMock,
          en_depart_total: 73,
          sortis_recents: sortisMock,
          sortis_recents_total: 61,
        },
      }),
    });
  });
  await page.goto("/");
  const note = page.locator("#note-troncature-departs");
  await expect(note).toBeVisible();
  await expect(note).toContainText("50 premiers (du plus proche au plus lointain) sur 73");
  await expect(page.getByRole("status").filter({ has: note })).toHaveAttribute("aria-live", "polite");
  const tableDeparts = page.getByRole("table", { name: /Salariés en départ/ });
  await expect(tableDeparts).toHaveAttribute("aria-describedby", "note-troncature-departs");

  await page.getByRole("button", { name: "Sortis récents (61)" }).click();
  await expect(note).toContainText("50 premiers (du plus récent au plus ancien) sur 61");
  const tableSortis = page.getByRole("table", { name: /Salariés sortis/ });
  await expect(tableSortis).toHaveAttribute("aria-describedby", "note-troncature-departs");
  await page.unroute("**/api/accueil");
});

test("densité des listes : Confortable (60 px) par défaut, Compact (40 px) au clavier, persistance localStorage sans appel serveur et cibles >= 24 px", async ({ browser, page }) => {
  // Garantit au moins une ligne dans Matériel et Utilisateurs.
  await apiPost(page.request, "/assets", {
    identifiant_interne: `DENS-PC-${PASSAGE}`,
    type: "PC portable",
    marque: "Lenovo",
    modele: `Densite-${PASSAGE}`,
    numero_serie: `SN-DENS-${PASSAGE}`,
    statut: "stock",
  });
  await apiPost(page.request, "/users", {
    nom: "Densite",
    prenom: `Salarie${PASSAGE}`,
    matricule: `MAT-DENS-${PASSAGE}`,
    email: `densite.${PASSAGE.toLowerCase()}@exemple.test`,
  });

  const { baseURL, storageState } = test.info().project.use;
  const contexte = await browser.newContext({
    baseURL,
    ignoreHTTPSErrors: true,
    storageState,
    viewport: { width: 1440, height: 900 },
  });
  try {
    const vue = await contexte.newPage();
    await vue.goto("/materiel");
    const tableMateriel = vue.getByRole("table", { name: /Matériel, page affichée/ });
    const premiereLigne = tableMateriel.locator("tbody tr").first();
    await expect(premiereLigne).toBeVisible();

    expect(await vue.evaluate(() => localStorage.getItem("kikan_densite"))).toBeNull();
    const selecteur = vue.getByRole("group", { name: "Densité des lignes" });
    const btnConfortable = selecteur.getByRole("button", { name: "Confortable" });
    const btnCompact = selecteur.getByRole("button", { name: "Compact" });
    await expect(btnConfortable).toHaveAttribute("aria-pressed", "true");
    await expect(btnCompact).toHaveAttribute("aria-pressed", "false");
    expect(Math.round((await premiereLigne.boundingBox()).height)).toBe(60);

    // Navigation clavier dans le contrôle segmenté et absence totale de requête serveur lors du basculement.
    const requetesServeur = [];
    const ecouterRequetes = (req) => requetesServeur.push(req.url());
    vue.on("request", ecouterRequetes);
    await btnConfortable.focus();
    await vue.keyboard.press("ArrowRight");
    await expect(btnCompact).toBeFocused();
    await vue.keyboard.press("Enter");
    vue.off("request", ecouterRequetes);

    expect(requetesServeur).toEqual([]);
    await expect(btnCompact).toHaveAttribute("aria-pressed", "true");
    await expect(btnConfortable).toHaveAttribute("aria-pressed", "false");
    expect(await vue.evaluate(() => localStorage.getItem("kikan_densite"))).toBe("compact");
    expect(await vue.evaluate(() => document.documentElement.getAttribute("data-densite"))).toBe("compact");
    expect(Math.round((await premiereLigne.boundingBox()).height)).toBe(40);

    // Cibles interactives >= 24x24 px en mode Compact (sélecteur, boutons de tri, cases à cocher).
    const ciblesTropPetites = await vue.evaluate(() => {
      const selecteurs = ".k-outils-tableau button, .k-tableau button, .k-tableau a, .k-tableau input, .k-tableau select";
      const fautifs = [];
      for (const el of document.querySelectorAll(selecteurs)) {
        const rect = el.getBoundingClientRect();
        if (rect.width === 0 && rect.height === 0) continue;
        if (Math.round(rect.width) < 24 || Math.round(rect.height) < 24) {
          fautifs.push(`${el.tagName.toLowerCase()} (${rect.width.toFixed(1)}x${rect.height.toFixed(1)})`);
        }
      }
      return fautifs;
    });
    expect(ciblesTropPetites, "cibles < 24 px en mode Compact").toEqual([]);

    // Persistance au rechargement et en changeant d'écran de liste.
    await vue.reload();
    await expect(vue.getByRole("group", { name: "Densité des lignes" }).getByRole("button", { name: "Compact" }))
      .toHaveAttribute("aria-pressed", "true");
    expect(Math.round((await vue.getByRole("table", { name: /Matériel, page affichée/ }).locator("tbody tr").first().boundingBox()).height)).toBe(40);

    await vue.goto("/utilisateurs");
    // La fiche du test seule : sinon les largeurs de colonnes dependent des autres lignes, et un nom coupe en deux lignes
    // depasse la hauteur minimale de la densite.
    await vue.getByRole("searchbox").fill(`Salarie${PASSAGE}`);
    const lignesSalaries = vue.getByRole("table", { name: /Salariés, page affichée/ }).locator("tbody tr");
    await expect(lignesSalaries).toHaveCount(1);
    const ligneSalarie = lignesSalaries.first();
    await expect(ligneSalarie).toContainText(`Salarie${PASSAGE} Densite`);
    await expect(vue.getByRole("group", { name: "Densité des lignes" }).getByRole("button", { name: "Compact" }))
      .toHaveAttribute("aria-pressed", "true");
    expect(Math.round((await ligneSalarie.boundingBox()).height)).toBe(40);

    // Une valeur invalide dans localStorage est ignorée et ramène au mode Confortable (60 px).
    await vue.evaluate(() => localStorage.setItem("kikan_densite", "invalide"));
    await vue.reload();
    await expect(vue.getByRole("group", { name: "Densité des lignes" }).getByRole("button", { name: "Confortable" }))
      .toHaveAttribute("aria-pressed", "true");
    expect(Math.round((await vue.getByRole("table", { name: /Salariés, page affichée/ }).locator("tbody tr").first().boundingBox()).height)).toBe(60);
  } finally {
    await contexte.close();
  }
});
