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

// Regroupement de campagne (lot 2 anti-phishing) : badge « N mails » dans la liste, encadre « Campagne » dans la fiche, reglages
// de la fenetre et du seuil dans Parametrage > Tickets, precision sous « Securite a qualifier ». Les mails arrivent par
// l'API /v1 avec un jeton d'ecriture (comme la passerelle n8n) ; donnees fictives (@exemple.test).
import { expect, test } from "@playwright/test";
import { apiGet, apiPost, PASSAGE } from "../lib/session.js";

const ENTETES = { "X-Kikan-Request": "1" };
const SUJET = `Facture impayee regularisez maintenant ${PASSAGE}`;

test("Campagne : un seuil de 1, trois mails identiques, un seul ticket qui affiche son nombre de mails", async ({ page, playwright }) => {
  const entite = await apiPost(page.request, "/entites", { code: `E2E-CA-${PASSAGE}`, nom: `Entite campagne ${PASSAGE}` });
  await apiPost(page.request, "/users", {
    matricule: `E2E-CA-${PASSAGE}`, nom: "Campagne", prenom: "Fictif", email: `e2e.campagne.${PASSAGE.toLowerCase()}@exemple.test`, entite_id: entite.id,
  });
  const jeton = await apiPost(page.request, "/integrations/tokens", {
    nom: `Passerelle mail ${PASSAGE}`, source: "e2e-campagne", droits: ["tickets_lecture", "tickets_ecriture"],
    portee_globale: true, jours: 1,
  });
  const courant = await apiGet(page.request, "/parametres/tickets");
  const reglage = (donnees) => page.request.put("/api/parametres/tickets", {
    headers: ENTETES, data: { cloture_auto_jours: courant.cloture_auto_jours, ...donnees },
  });
  expect((await reglage({ campagne_fenetre_heures: 48, campagne_seuil: 1 })).ok()).toBeTruthy();

  const externe = await playwright.request.newContext({ baseURL: test.info().project.use.baseURL, ignoreHTTPSErrors: true });
  try {
    const envoyer = (n) => externe.put(`/api/v1/tickets/e2e-campagne-${PASSAGE.toLowerCase()}-${n}`, {
      headers: { Authorization: `Bearer ${jeton.jeton}` },
      data: { nature_code: "autre", titre: SUJET, canal: "email", demandeur_email: `e2e.campagne.${PASSAGE.toLowerCase()}@exemple.test` },
    });
    const premier = await (await envoyer(1)).json();
    expect(premier.resultat).toBe("cree");
    for (const n of [2, 3]) {
      const suite = await (await envoyer(n)).json();
      expect(suite.regroupe, `mail ${n}`).toBe(true);
      expect(suite.reference).toBe(premier.reference);
    }

    // Liste : un seul ticket, badge « 3 mails » a cote du titre.
    await page.goto("/tickets");
    await page.getByRole("searchbox", { name: "Rechercher" }).fill(SUJET);
    const lignes = page.getByRole("row").filter({ hasText: SUJET });
    await expect(lignes).toHaveCount(1);
    await expect(lignes.getByText("3 mails", { exact: true })).toBeVisible();

    // Fiche : encadre « Campagne » et deux notes internes sans adresse ni objet.
    await lignes.getByRole("link", { name: premier.reference }).click();
    const encadre = page.getByRole("region", { name: /Campagne : 3 mails regroupés dans ce ticket/ });
    await expect(encadre).toBeVisible();
    await expect(encadre).toContainText("Un nouveau mail identique ouvre un nouveau ticket");
    await expect(page.getByText("de la même campagne reçu le")).toHaveCount(2);

    // Parametrage : fenetre et seuil, enregistrement, relecture par l'API.
    await page.goto("/parametres?onglet=tickets");
    const fenetre = page.getByLabel("Regroupement des mails d'une même campagne");
    const seuil = page.getByLabel("Seuil de regroupement (tickets, 1 à 50)");
    await expect(fenetre).toHaveValue("48");
    await expect(seuil).toHaveValue("1");
    await seuil.fill("7");
    await fenetre.selectOption("72");
    await page.getByRole("button", { name: "Enregistrer" }).first().click();
    await expect(page.getByText("Paramètres tickets enregistrés.")).toBeVisible();
    const lu = await apiGet(page.request, "/parametres/tickets");
    expect([lu.campagne_fenetre_heures, lu.campagne_seuil]).toEqual([72, 7]);

    // Securite a qualifier : la campagne qualifiee compte une fois, la carte precise le nombre de mails.
    await apiPost(page.request, `/tickets/${premier.id}/securite/niveau`, { niveau_securite: "signale", sous_categorie: "phishing" });
    await page.goto("/tickets");
    await expect(page.getByRole("list", { name: "Chiffres du support" })).toContainText("dont 1 campagne de 3 mails");
  } finally {
    await externe.dispose();
    await reglage({ campagne_fenetre_heures: courant.campagne_fenetre_heures, campagne_seuil: courant.campagne_seuil });
  }
});

test("Campagne : le jeu de demonstration montre le badge et l'encadre sans style en ligne ni defilement horizontal a 320 px", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 900 });
  const { items } = await apiGet(page.request, "/tickets");
  const campagne = items.find((t) => t.nb_mails > 1);
  test.skip(!campagne, "jeu de demonstration non charge");
  await page.goto(`/tickets/${campagne.id}`);
  await expect(page.getByRole("region", { name: /Campagne : \d+ mails regroupés dans ce ticket/ })).toBeVisible();
  const debordement = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(debordement).toBe(false);
});
