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

// Role lecture minimise, PR 1 (backend/app/vue_salarie.py) : tableau de bord ("Departs a suivre") et page Sorties vus par
// un compte lecture. GET /users ne lui envoie pas la date de sortie : pas de colonne ni de ligne de detail "Date de sortie",
// et les departs sont tries par nom. Donnees fictives, suffixe propre au passage.
import { randomBytes } from "node:crypto";
import { expect, test } from "@playwright/test";
import { PASSAGE, apiPost, seConnecter } from "../lib/session.js";

// "Aaa" : en tete de la liste triee par nom. Le premier par le nom a la date de sortie la plus lointaine, pour qu'un tri par
// date les donne dans l'autre ordre.
const PREMIER = { nom: `AaaLectA${PASSAGE}`, sortie: "2099-12-30", fr: "30/12/2099" };
const SECOND = { nom: `AaaLectB${PASSAGE}`, sortie: "2099-01-02", fr: "02/01/2099" };

async function partant(request, { nom, sortie }) {
  const u = await apiPost(request, "/users", { nom, prenom: "Dominique", matricule: `E2E-LS-${nom}`, statut: "actif" });
  await apiPost(request, `/lifecycle/depart/${u.id}`, { date_sortie: sortie });
  return u;
}

async function sansDateAffichee(vue) {
  const texte = await vue.locator("#contenu").innerText();
  for (const p of [PREMIER, SECOND]) {
    expect(texte).not.toContain(p.fr);
    expect(texte).not.toContain(p.sortie);
  }
}

test("role lecture : tableau de bord et Sorties sans date de sortie, departs tries par nom", async ({ page, browser }) => {
  for (const p of [PREMIER, SECOND]) await partant(page.request, p);
  const lecteur = { username: `lecture.ls.${PASSAGE.toLowerCase()}`, password: `Le-${randomBytes(12).toString("hex")}-Aa1` };
  await apiPost(page.request, "/auth/accounts", { ...lecteur, role: "lecture", portee_globale: true, nom_affiche: "Lecture essai" });

  const { baseURL } = test.info().project.use;
  const contexte = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
  try {
    const vue = await contexte.newPage();
    await seConnecter(vue, lecteur);
    await expect(vue.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
    await expect(vue.getByRole("list", { name: "Actions fréquentes" })).toHaveCount(0);
    await expect(vue.locator(".k-resume-accueil")).toContainText("Vous consultez Kikan en lecture seule :");

    // Accueil : "Departs a suivre" par nom, sans colonne ni detail de date ni segmente Sortis recents
    const departs = vue.locator("section").filter({ has: vue.getByRole("heading", { name: "Départs à suivre" }) });
    await expect(departs.getByRole("button", { name: /Sortis récents/ })).toHaveCount(0);
    await expect(departs.getByRole("link", { name: "Voir toutes les sorties" })).toBeVisible();
    const lignes = departs.getByRole("row").filter({ hasText: /AaaLect[AB]/ });
    await expect(lignes).toHaveCount(2);
    await expect(lignes.nth(0)).toContainText(PREMIER.nom);
    await expect(lignes.nth(1)).toContainText(SECOND.nom);
    await expect(departs.getByRole("columnheader", { name: "Date de sortie" })).toHaveCount(0);
    await lignes.nth(0).click();
    const detail = vue.getByRole("complementary", { name: `Dominique ${PREMIER.nom}` });
    await expect(detail).toContainText("Matricule");
    await expect(detail).not.toContainText("Date de sortie");
    await sansDateAffichee(vue);

    // Sorties : liste des departs en cours sans colonne de date
    await vue.goto("/sorties");
    await expect(vue.getByRole("heading", { name: "Sorties et restitutions" })).toBeVisible();
    await expect(vue.getByRole("row").filter({ hasText: PREMIER.nom })).toHaveCount(1);
    await expect(vue.getByRole("columnheader", { name: "Date de sortie" })).toHaveCount(0);
    await sansDateAffichee(vue);
  } finally {
    await contexte.close();
  }
});

test("informatique : le bandeau des Sorties signale le compte d'une personne qui part, jusqu'a sa desactivation", async ({ page }) => {
  const adresse = `zz.bandeau.${PASSAGE.toLowerCase()}@exemple.test`;
  const compte = await apiPost(page.request, "/auth/accounts", { username: `rh.bandeau.${PASSAGE.toLowerCase()}`, role: "rh", email: adresse });
  const nom = `Bandeau${PASSAGE}`;
  const u = await apiPost(page.request, "/users", { nom, prenom: "Camille", matricule: `E2E-LS-${nom}`, email: adresse, statut: "actif" });
  await apiPost(page.request, `/lifecycle/depart/${u.id}`, { date_sortie: "2099-01-15" });

  const bandeau = page.getByRole("status").filter({ hasText: compte.username });
  await page.goto("/sorties");
  await expect(bandeau).toContainText(`Départ de Camille ${nom} le 15/01/2099 : son compte Kikan « ${compte.username} » (RH) est actif. Pensez à le désactiver à son départ.`);
  await expect(bandeau).not.toHaveClass(/attention/);

  // La date change : le bandeau suit, en avertissement.
  await apiPost(page.request, `/lifecycle/depart/${u.id}`, { date_sortie: "2020-01-15" });
  await page.reload();
  await expect(bandeau).toContainText("est encore actif. Désactivez-le dans Comptes.");
  await expect(bandeau).toHaveClass(/attention/);
  await bandeau.getByRole("link", { name: "Ouvrir Comptes" }).click();
  await expect(page).toHaveURL(/\/comptes$/);

  const ligne = page.getByRole("row").filter({ hasText: compte.username });
  await expect(ligne).toBeVisible();   // le compte n'a pas ete desactive par le depart
  const reponse = await page.request.put(`/api/auth/accounts/${compte.id}`, { data: { actif: false }, headers: { "X-Kikan-Request": "1" } });
  expect(reponse.status()).toBe(200);
  await page.goto("/sorties");
  await expect(page.getByRole("row").filter({ hasText: nom })).toHaveCount(1);
  await expect(bandeau).toHaveCount(0);
});
