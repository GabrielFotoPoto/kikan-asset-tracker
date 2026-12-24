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

// Domaine Pilotage et administration (charte Clarte, lot 5) : Comptes (feuille de creation, mot de passe montre une seule
// fois, inspecteur, confirmation de desactivation), Statistiques (vues Parc et Tickets reservees a l'informatique), Journal
// d'audit (filtres), droits (rh et lecture sans les pages d'administration), aucun style en ligne et pas de defilement
// horizontal a 320 px. Donnees fictives, suffixe propre au passage ; chaque test cree ses donnees.
import { randomBytes } from "node:crypto";
import { expect, test } from "@playwright/test";
import { PASSAGE, apiPost, attendreFileVide, seConnecter } from "../lib/session.js";

const ENTETES = { "X-Kikan-Request": "1" };
let compteur = 0;

function suffixe() {
  compteur += 1;
  return `${PASSAGE}${compteur}`.toLowerCase();
}

test("Comptes : création dans une feuille, mot de passe montré une seule fois, inspecteur et désactivation confirmée", async ({ page }) => {
  const identifiant = `essai.pil.${suffixe()}`;
  await page.goto("/comptes");
  await expect(page.getByRole("heading", { name: "Comptes", level: 1 })).toBeVisible();

  await page.getByRole("button", { name: "Nouveau compte…" }).click();
  const feuille = page.getByRole("dialog", { name: "Nouveau compte" });
  await expect(feuille).toBeVisible();
  await feuille.getByLabel("Identifiant").fill(identifiant);
  await feuille.getByLabel("Nom de la personne").fill("Compte fictif pilotage");
  await feuille.getByLabel("Rôle").selectOption("lecture");
  await feuille.getByLabel("Toute l'organisation").check();
  await feuille.getByRole("button", { name: "Créer le compte" }).click();

  // Le mot de passe provisoire n'est montre qu'une fois : Echap ne ferme pas la feuille, seul « J'ai noté » le fait.
  const secret = page.getByRole("dialog", { name: "Mot de passe provisoire" });
  await expect(secret).toBeVisible();
  await expect(secret).toContainText(identifiant);
  await page.keyboard.press("Escape");
  await expect(secret).toBeVisible();
  await secret.getByRole("button", { name: "J'ai noté le mot de passe" }).click();
  await expect(secret).toBeHidden();

  // La ligne ouvre l'inspecteur ; la desactivation passe par une confirmation, qu'on peut annuler.
  const ligne = page.getByRole("table", { name: "Comptes" }).getByRole("row").filter({ hasText: identifiant });
  await ligne.click();
  const panneau = page.getByRole("complementary").filter({ hasText: identifiant });
  await expect(panneau.getByRole("switch", { name: /Compte de secours/ })).toBeVisible();
  await panneau.getByRole("button", { name: "Désactiver…" }).click();
  const confirmation = page.getByRole("dialog", { name: `Désactiver le compte ${identifiant} ?` });
  await expect(confirmation).toBeVisible();
  await confirmation.getByRole("button", { name: "Annuler" }).click();
  await expect(ligne).toContainText("Actif");
  await panneau.getByRole("button", { name: "Désactiver…" }).click();
  await confirmation.getByRole("button", { name: "Confirmer la désactivation" }).click();
  await expect(ligne).toContainText("Désactivé");
});

test("Statistiques : vues Parc et Tickets pour l'informatique, adresse ?tab=tickets", async ({ page }) => {
  await page.goto("/statistiques");
  await expect(page.getByRole("heading", { name: "Statistiques du parc", level: 1 })).toBeVisible();
  const vues = page.getByRole("group", { name: "Statistiques affichées" });
  await expect(vues.getByRole("button", { name: "Parc matériel" })).toHaveAttribute("aria-pressed", "true");
  await vues.getByRole("button", { name: "Tickets" }).click();
  await expect(page).toHaveURL(/tab=tickets/);
  await expect(page.getByRole("heading", { name: "1. Activité et backlog" })).toBeVisible();
  await expect(page.getByRole("list", { name: "Chiffres clés des tickets" })).toBeVisible();
});

test("Statistiques : courbe des créés et résolus par mois, bascule Graphique / Tableau", async ({ page }) => {
  // Donnees du test : deux tickets fictifs dont un resolu, pour que la courbe ait ses deux series.
  const fictifs = [`Ecran courbe ${suffixe()}`, `Clavier courbe ${suffixe()}`];
  const t1 = await apiPost(page.request, "/tickets", { nature_code: "panne_materiel", criticite: "moyenne", titre: fictifs[0], description: "Donnée fictive de test." });
  const t2 = await apiPost(page.request, "/tickets", { nature_code: "panne_materiel", criticite: "faible", titre: fictifs[1], description: "Donnée fictive de test." });
  await apiPost(page.request, `/tickets/${t2.id}/statut`, { statut: "en_cours" });
  await apiPost(page.request, `/tickets/${t2.id}/statut`, { statut: "resolu" });

  await page.goto("/statistiques?tab=tickets");
  await expect(page.getByRole("heading", { name: "1. Activité et backlog", level: 2 })).toBeVisible();
  const affichage = page.getByRole("group", { name: "Affichage de l'évolution mensuelle" });
  await expect(affichage.getByRole("button", { name: "Graphique" })).toHaveAttribute("aria-pressed", "true");
  // La courbe porte un nom (titre) et une description ; les deux séries ont des marqueurs distincts (ronds et carrés).
  const courbe = page.getByRole("img", { name: /Tickets créés et résolus par mois/ });
  await expect(courbe).toBeVisible();
  await expect(courbe.locator("circle.k-courbe-rond").first()).toBeVisible();
  await expect(courbe.locator("rect.k-courbe-carre").first()).toBeVisible();
  // Le tableau basculé reste l'équivalent accessible complet : les valeurs du graphique y sont lisibles.
  await affichage.getByRole("button", { name: "Tableau" }).click();
  const tableau = page.getByRole("table", { name: "Évolution mensuelle des tickets" });
  await expect(tableau).toBeVisible();
  await expect(courbe).toHaveCount(0);
  await affichage.getByRole("button", { name: "Graphique" }).click();
  await expect(courbe).toBeVisible();
  await expect(tableau).toHaveCount(0);
});

test("Journal d'audit : filtre par compte dans l'adresse, liste triable", async ({ page }) => {
  await page.goto("/journal");
  await expect(page.getByRole("heading", { name: "Journal d'audit", level: 1 })).toBeVisible();
  await page.getByLabel("Compte", { exact: true }).fill("admin");
  await page.getByRole("button", { name: "Filtrer" }).click();
  await expect(page).toHaveURL(/compte=admin/);
  const tableau = page.getByRole("table", { name: "Journal d'audit, page affichée" });
  await expect(tableau.getByRole("columnheader", { name: "Date (UTC)" })).toBeVisible();
});

test("Journal d'audit : panneau Reçus, empreintes réelles du journal et chaîne vérifiée", async ({ page, playwright }) => {
  // Une demande d'assistant (simulation : rien n'est ecrit) laisse deux recus dans le panneau, la simulation et la demande preparee.
  const entite = `E2E-E3-${PASSAGE}`;
  await apiPost(page.request, "/entites", { code: entite, nom: `Entite fictive ${PASSAGE}` });
  const jeton = await apiPost(page.request, "/integrations/tokens", {
    nom: `Assistant recus ${PASSAGE}`, source: "e2e-recus", droits: ["users_lecture", "users_ecriture", "referentiels_lecture"],
    portee_globale: true, mode_strict: true, jours: 1, usage: "assistant", roles_delegants: ["informatique"],
  });
  const delegation = await apiPost(page.request, "/delegations", { token_id: jeton.id });
  const externe = await playwright.request.newContext({ baseURL: test.info().project.use.baseURL, ignoreHTTPSErrors: true });
  try {
    const r = await externe.put(`/api/v1/users/e2e-e3-${PASSAGE.toLowerCase()}?dry_run=true`, {
      headers: { Authorization: `Bearer ${jeton.jeton}`, "X-Kikan-Delegation": delegation.delegation },
      data: { nom: "Fictif", prenom: `Recu${PASSAGE}`, matricule: `E2E-E3-${PASSAGE}`, entite_code: entite, service: null },
    });
    expect(r.status(), "simulation par l'assistant").toBe(200);
  } finally {
    await externe.dispose();
  }

  await attendreFileVide(page.request);
  await page.goto("/journal");
  await expect(page.getByRole("heading", { name: "Reçus", level: 2 })).toBeVisible();

  // Etat de la chaine : le mot et l'icone, jamais la couleur seule, et les compteurs reels du rapport.
  const etat = page.locator(".k-recu-chaine");
  await page.getByRole("button", { name: "Vérifier la chaîne" }).click();
  await expect(etat).toContainText("Chaîne vérifiée");
  await expect(etat.locator(".k-badge svg")).toBeVisible();
  await expect(etat).toContainText(/entrées vérifiées/);

  // Recu lisible : ce que l'assistant a demande, ce qui est arrive, et l'empreinte reelle du journal (8 caracteres).
  const tableau = page.getByRole("table", { name: "Reçus des demandes d'assistant, page affichée" });
  const recu = tableau.getByRole("row").filter({ hasText: `api:Assistant recus ${PASSAGE}` })
    .filter({ hasText: "Simulé, rien écrit" }).first();
  await expect(recu).toContainText("Simulation");
  await expect(recu).toContainText("Simulé, rien écrit");
  expect(await recu.locator(".k-recu-empreinte").innerText(), "empreinte du journal tronquée à 8 caracteres")
    .toMatch(/^[0-9a-f]{8}/);
  await expect(tableau.getByRole("row").filter({ hasText: "Demande préparée" }).first()).toBeVisible();
  // Aucun secret ni jeton dans le panneau : le compte technique de l'assistant seulement.
  await expect(page.locator(".k-recu-note")).toContainText("Aucun secret");
});

test("Droits : les rôles rh et lecture n'ont aucune page d'administration ni la vue Tickets des statistiques", async ({ page, browser }) => {
  const { baseURL } = test.info().project.use;
  for (const role of ["rh", "lecture"]) {
    const compte = { username: `${role}.pil.${suffixe()}`, password: `Pi-${randomBytes(12).toString("hex")}-Aa1` };
    await apiPost(page.request, "/auth/accounts", { ...compte, role, portee_globale: true, nom_affiche: `Essai ${role}` });
    const contexte = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
    try {
      const vue = await contexte.newPage();
      await seConnecter(vue, compte);
      await expect(vue.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
      for (const chemin of ["/rgpd", "/import", "/parametres", "/comptes"]) {
        await vue.goto(chemin);
        await expect(vue.getByRole("heading", { name: "Page introuvable" })).toBeVisible();
      }
      const r = await vue.request.get("/api/auth/accounts", { headers: ENTETES });
      expect([403, 404], `GET /auth/accounts pour ${role}`).toContain(r.status());
      await vue.goto("/statistiques?tab=tickets");
      await expect(vue.getByRole("heading", { name: "Statistiques du parc", level: 1 })).toBeVisible();
      await expect(vue.getByRole("group", { name: "Statistiques affichées" })).toHaveCount(0);
      // Lot B3 : les deux vues de la destination Rapports et statistiques restent accessibles a ces roles.
      const vues = vue.getByRole("group", { name: "Vue des rapports et statistiques" });
      await expect(vues.getByRole("button", { name: "Rapports" })).toBeVisible();
      await expect(vues.getByRole("button", { name: "Statistiques" })).toBeVisible();
      await vues.getByRole("button", { name: "Rapports" }).click();
      await expect(vue).toHaveURL(/vue=rapports/);
      await expect(vue.getByRole("heading", { name: "Rapports - détentions à l'instant T", level: 1 })).toBeVisible();
    } finally {
      await contexte.close();
    }
  }
});

test("Parc : pages jumelles fusionnées en vues, /renouvellements et /previsions redirigent vers la bonne vue de Matériel", async ({ page }) => {
  await page.goto("/renouvellements");
  await expect(page).toHaveURL(/\/materiel\?vue=renouvellements$/);
  await expect(page.getByRole("heading", { name: "Renouvellements", level: 1 })).toBeVisible();
  const vues = page.getByRole("group", { name: "Vue du parc" });
  await expect(vues.getByRole("button", { name: "À renouveler" })).toHaveAttribute("aria-pressed", "true");

  await page.goto("/previsions");
  await expect(page).toHaveURL(/\/materiel\?vue=previsions$/);
  await expect(page.getByRole("heading", { name: "Prévisions de renouvellement", level: 1 })).toBeVisible();
  await expect(vues.getByRole("button", { name: "Prévisions" })).toHaveAttribute("aria-pressed", "true");

  // Bascule entre les vues : la vue vit dans l'adresse, partageable.
  await vues.getByRole("button", { name: "Inventaire" }).click();
  await expect(page).toHaveURL(/\/materiel$/);
  await expect(vues.getByRole("button", { name: "Inventaire" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("heading", { name: "Matériel", exact: true, level: 1 })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Prévisions de renouvellement" })).toHaveCount(0);

  await vues.getByRole("button", { name: "À renouveler" }).click();
  await expect(page).toHaveURL(/\/materiel\?vue=renouvellements$/);
  await expect(page.getByRole("heading", { name: "Renouvellements", level: 1 })).toBeVisible();
});


test("Stockage et sauvegarde : pages jumelles fusionnées, /sauvegarde redirige vers la vue Sauvegarde", async ({ page }) => {
  await page.goto("/sauvegarde");
  await expect(page).toHaveURL(/\/stockage\?vue=sauvegarde$/);
  await expect(page.getByRole("heading", { name: "Stockage et sauvegarde", level: 1 })).toBeVisible();
  const vues = page.getByRole("group", { name: "Vue du stockage et de la sauvegarde" });
  await expect(vues.getByRole("button", { name: "Sauvegarde" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("heading", { name: "Dernière sauvegarde", level: 2 })).toBeVisible();

  await vues.getByRole("button", { name: "Stockage" }).click();
  await expect(page).toHaveURL(/\/stockage$/);
  await expect(vues.getByRole("button", { name: "Stockage" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("heading", { name: /Stockage actif/, level: 2 })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Dernière sauvegarde", level: 2 })).toHaveCount(0);
});


test("Rapports et statistiques : pages jumelles fusionnées, /rapports redirige vers la vue Rapports", async ({ page }) => {
  await page.goto("/rapports");
  await expect(page).toHaveURL(/\/statistiques\?vue=rapports$/);
  await expect(page.getByRole("heading", { name: "Rapports - détentions à l'instant T", level: 1 })).toBeVisible();
  const vues = page.getByRole("group", { name: "Vue des rapports et statistiques" });
  await expect(vues.getByRole("button", { name: "Rapports" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("heading", { name: "Détentions", level: 2 })).toBeVisible();

  await vues.getByRole("button", { name: "Statistiques" }).click();
  await expect(page).toHaveURL(/\/statistiques$/);
  await expect(vues.getByRole("button", { name: "Statistiques" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("heading", { name: "Statistiques du parc", level: 1 })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Détentions", level: 2 })).toHaveCount(0);

  // La vue Tickets des statistiques (informatique) vit toujours dans l'adresse, a cote de la vue Rapports.
  await page.goto("/statistiques?tab=tickets");
  await expect(page.getByRole("heading", { name: "1. Activité et backlog", level: 2 })).toBeVisible();
  await expect(page.getByRole("group", { name: "Vue des rapports et statistiques" })).toBeVisible();
});

test("Rapports : un PDF trop long affiche le conseil du serveur, pas une erreur générale", async ({ page }) => {
  const conseil = "PDF trop long à produire : aucun fichier n'a été remis. Choisissez Excel ou CSV, ou filtrez par entité";
  await page.route("**/api/reports/holdings?format=pdf*", (route) => route.fulfill({ status: 503, json: { detail: conseil, code: "export_pdf_trop_long" } }));
  await page.goto("/statistiques?vue=rapports");
  await page.getByRole("button", { name: "Exporter PDF" }).click();
  await expect(page.getByRole("alert").filter({ hasText: conseil })).toBeVisible();
});

test("Pilotage et administration : aucun style en ligne, pas de défilement horizontal à 320 px", async ({ page }) => {
  const chemins = ["/materiel", "/materiel?vue=renouvellements", "/materiel?vue=previsions", "/rapports", "/statistiques", "/statistiques?vue=rapports", "/statistiques?tab=tickets", "/rgpd", "/import", "/comptes", "/stockage", "/stockage?vue=sauvegarde", "/journal"];
  for (const chemin of chemins) {
    await page.goto(chemin);
    await expect(page.locator("h1")).toHaveCount(1);
    await page.waitForLoadState("networkidle");
    expect(await page.locator("#contenu [style]").count(), `attribut style dans ${chemin}`).toBe(0);
  }
  await page.setViewportSize({ width: 320, height: 800 });
  for (const chemin of chemins) {
    await page.goto(chemin);
    await expect(page.locator("h1")).toHaveCount(1);
    await page.waitForLoadState("networkidle");
    const mesures = await page.evaluate(() => ({
      page: document.documentElement.scrollWidth > document.documentElement.clientWidth,
      listes: [...document.querySelectorAll("#contenu .k-defile")].filter((z) => z.scrollWidth > z.clientWidth).length,
    }));
    expect(mesures.page, `défilement horizontal de la page ${chemin}`).toBe(false);
    expect(mesures.listes, `liste qui défile horizontalement dans ${chemin}`).toBe(0);
  }
});
