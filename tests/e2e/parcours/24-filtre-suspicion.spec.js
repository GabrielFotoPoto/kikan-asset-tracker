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

// Filtre « Suspicion » de la liste des tickets : valeurs Active, Hameçonnage, Vol, Écartée, combinaison avec les autres filtres,
// états vides (dont la phrase pour une suspicion + Incident ou Sans suite), pilotage au clavier, absence de filtre côté salarié.
// Les tickets suspects arrivent par l'API /v1 avec un jeton d'écriture ; données fictives (@exemple.test).
import { randomBytes } from "node:crypto";
import { expect, test } from "@playwright/test";
import { apiGet, apiPost, PASSAGE } from "../lib/session.js";

const ENTETES = { "X-Kikan-Request": "1" };
const PHRASE_QUALIFIEE = "n'a plus de suspicion : cette combinaison ne donne jamais de ticket";
let compteur = 0;

async function preparer(page, playwright) {
  compteur += 1;
  const n = `${PASSAGE}${compteur}`;
  // Terme propre a ce test : un autre test ou un autre parcours du passage ne doit pas entrer dans la liste cherchee.
  const marque = `FILTRE${n}X`;
  const entite = await apiPost(page.request, "/entites", { code: `E2E-FS-${n}`, nom: `Entite filtre suspicion ${n}` });
  const adresse = `e2e.filtre.${n.toLowerCase()}@exemple.test`;
  const user = await apiPost(page.request, "/users", {
    matricule: `E2E-FS-${n}`, nom: "Filtre", prenom: "Fictif", email: adresse, entite_id: entite.id, statut: "actif",
  });
  const jeton = await apiPost(page.request, "/integrations/tokens", {
    nom: `Passerelle mail filtre ${n}`, source: "e2e-filtre", droits: ["tickets_lecture", "tickets_ecriture"], portee_globale: true, jours: 1,
  });
  const externe = await playwright.request.newContext({ baseURL: test.info().project.use.baseURL, ignoreHTTPSErrors: true });
  let rang = 0;
  async function mail(suspicion, titre, criticite = "moyenne") {
    rang += 1;
    const r = await externe.put(`/api/v1/tickets/e2e-filtre-${n.toLowerCase()}-${rang}`, {
      headers: { Authorization: `Bearer ${jeton.jeton}` },
      data: { nature_code: "autre", titre, canal: "email", demandeur_email: adresse, criticite, suspicion_securite: suspicion },
    });
    expect(r.ok(), `PUT mail ${titre} -> ${r.status()}`).toBeTruthy();
    return r.json();
  }
  return { user, mail, marque, fermer: () => externe.dispose() };
}

const ligneDe = (page, ticket) => page.getByRole("row").filter({ has: page.getByRole("link", { name: ticket.reference }) });
const champ = (page, nom) => page.getByRole("combobox", { name: nom, exact: true });
const compte = (page) => page.getByRole("status").filter({ hasText: /\bticket/ });

async function ouvrirListe(page, marque) {
  await page.goto("/tickets");
  await page.getByRole("searchbox", { name: "Rechercher" }).fill(marque);
}

// Choisit une valeur et attend la liste rechargee (la recherche part en POST /tickets/recherche).
async function filtrer(page, nom, valeur) {
  const reponse = page.waitForResponse((r) => r.url().endsWith("/api/tickets/recherche") && r.request().method() === "POST");
  await champ(page, nom).selectOption(valeur);
  await reponse;
}

test("F1 F2 F3 F4 Liste : Active, Écartée, Toutes et combinaison avec Statut et Criticité", async ({ page, playwright }) => {
  const { mail, marque, fermer } = await preparer(page, playwright);
  try {
    const hameconnage = await mail("phishing", `Facture à régler en urgence ${marque}`, "haute");
    const vol = await mail("vol", `Ordinateur portable introuvable ${marque}`);
    const ecartee = await mail("vol", `Newsletter fournisseur ${marque}`);
    expect((await page.request.delete(`/api/tickets/${ecartee.id}/securite/suspicion`, { headers: ENTETES })).status()).toBe(200);
    const ordinaire = await mail("aucune", `Imprimante du 2e étage ${marque}`);

    await ouvrirListe(page, marque);
    await expect(compte(page)).toHaveText("4 tickets");
    const libelles = await champ(page, "Suspicion").locator("option").allTextContents();
    expect(libelles).toEqual(["Toutes", "Active", "Hameçonnage", "Vol", "Écartée"]);

    await filtrer(page, "Suspicion", "active");
    await expect(compte(page)).toHaveText("2 tickets");
    await expect(ligneDe(page, hameconnage)).toBeVisible();
    await expect(ligneDe(page, vol)).toBeVisible();
    await expect(ligneDe(page, ecartee)).toHaveCount(0);
    await expect(ligneDe(page, ordinaire)).toHaveCount(0);

    await filtrer(page, "Suspicion", "ecartee");
    await expect(compte(page)).toHaveText("1 ticket");
    await expect(ligneDe(page, ecartee)).toBeVisible();

    await filtrer(page, "Suspicion", "active");
    await filtrer(page, "Statut", "nouveau");
    await filtrer(page, "Criticité", "haute");
    await expect(compte(page)).toHaveText("1 ticket");
    await expect(ligneDe(page, hameconnage)).toBeVisible();
    await expect(ligneDe(page, vol)).toHaveCount(0);

    await filtrer(page, "Statut", "");
    await filtrer(page, "Criticité", "");
    const corps = page.waitForRequest((r) => r.url().endsWith("/api/tickets/recherche") && r.method() === "POST");
    await champ(page, "Suspicion").selectOption("");
    expect(Object.keys((await corps).postDataJSON()), "« Toutes » n'envoie aucun paramètre de suspicion").not.toContain("suspicion_securite");
    await expect(compte(page)).toHaveText("4 tickets");
    await expect(ligneDe(page, ordinaire)).toBeVisible();
  } finally {
    await fermer();
  }
});

test("F5 F6 États vides : message actuel, et phrase seulement pour une suspicion avec Incident ou Sans suite", async ({ page, playwright }) => {
  const { mail, marque, fermer } = await preparer(page, playwright);
  try {
    await mail("phishing", `Lien de connexion douteux ${marque}`);
    await ouvrirListe(page, marque);
    await filtrer(page, "Suspicion", "active");
    await expect(compte(page)).toHaveText("1 ticket");

    await filtrer(page, "Statut", "resolu");
    await expect(page.getByRole("heading", { name: "Aucun ticket ne correspond" })).toBeVisible();
    await expect(page.getByText("Retirez un filtre ou modifiez la recherche.")).toBeVisible();
    await expect(page.getByText(PHRASE_QUALIFIEE)).toHaveCount(0);

    await filtrer(page, "Statut", "");
    // Incident et Sans suite ne s'obtiennent que par la qualification, qui remplace la suspicion : toujours vide, avec la phrase.
    for (const securite of ["incident", "sans_suite"]) {
      for (const suspicion of ["active", "phishing", "vol", "ecartee"]) {
        await filtrer(page, "Suspicion", suspicion);
        await filtrer(page, "Sécurité", securite);
        await expect(compte(page), `${suspicion} + ${securite}`).toHaveText("0 ticket");
        await expect(page.getByRole("heading", { name: "Aucun ticket ne correspond" })).toBeVisible();
        await expect(page.getByText(PHRASE_QUALIFIEE), `${suspicion} + ${securite}`).toBeVisible();
        await expect(page.getByText("Retirez un filtre ou modifiez la recherche.")).toBeVisible();
      }
    }

    // « À qualifier » (signalé) n'a pas la phrase : une suspicion peut y rester (nature qui signale la sécurité).
    await filtrer(page, "Suspicion", "active");
    await filtrer(page, "Sécurité", "signale");
    await expect(page.getByRole("heading", { name: "Aucun ticket ne correspond" })).toBeVisible();
    await expect(page.getByText(PHRASE_QUALIFIEE)).toHaveCount(0);

    // Sans suspicion choisie, Incident seul n'a pas la phrase non plus.
    await filtrer(page, "Suspicion", "");
    await filtrer(page, "Sécurité", "incident");
    await expect(page.getByText(PHRASE_QUALIFIEE)).toHaveCount(0);
  } finally {
    await fermer();
  }
});

test("F11 Clavier : le champ a un libellé, se focalise et se pilote aux flèches", async ({ page, playwright }) => {
  const { mail, marque, fermer } = await preparer(page, playwright);
  try {
    const hameconnage = await mail("phishing", `Facture à régler en urgence ${marque}`);
    const ordinaire = await mail("aucune", `Imprimante du 2e étage ${marque}`);
    await ouvrirListe(page, marque);
    await expect(ligneDe(page, ordinaire)).toBeVisible();
    await expect(page.getByText("Suspicion", { exact: true })).toBeVisible();
    await champ(page, "Sécurité").focus();
    await page.keyboard.press("Tab");
    await expect(champ(page, "Suspicion")).toBeFocused();
    const reponse = page.waitForResponse((r) => r.url().endsWith("/api/tickets/recherche") && r.request().method() === "POST");
    await page.keyboard.press("ArrowDown");
    await reponse;
    await expect(champ(page, "Suspicion")).toHaveValue("active");
    await expect(ligneDe(page, hameconnage)).toBeVisible();
    await expect(ligneDe(page, ordinaire)).toHaveCount(0);
  } finally {
    await fermer();
  }
});

test("F10 Salarié : ni filtre ni champ de suspicion dans Mes tickets, paramètre ignoré par le serveur", async ({ page, browser, playwright }) => {
  const { user, mail, marque, fermer } = await preparer(page, playwright);
  const titre = `Facture à régler en urgence ${marque}`;
  try {
    const ticket = await mail("phishing", titre);
    const compteSalarie = await apiPost(page.request, `/users/${user.id}/compte-demandeur`, { mode: "mot_de_passe" });
    const { baseURL } = test.info().project.use;
    const contexte = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
    try {
      const connexion = await contexte.request.post("/api/auth/login", {
        headers: ENTETES, data: { username: compteSalarie.username, password: compteSalarie.mot_de_passe_provisoire } });
      expect(connexion.status(), "connexion du salarié").toBe(200);
      const changement = await contexte.request.post("/api/auth/change-password", {
        headers: ENTETES, data: { old_password: compteSalarie.mot_de_passe_provisoire, new_password: `Sp-${randomBytes(12).toString("hex")}-Aa1` } });
      expect(changement.status(), "mot de passe provisoire remplacé").toBe(200);
      const vue = await contexte.newPage();
      await vue.goto("/");
      await vue.evaluate(() => localStorage.setItem("kikan_session", "1"));
      await vue.goto("/mes-tickets");
      await expect(vue.getByRole("row").filter({ hasText: titre })).toHaveCount(1);
      await expect(vue.getByRole("combobox")).toHaveCount(0);
      await expect(vue.getByRole("searchbox")).toHaveCount(0);
      await expect(vue.locator(".k-filtres")).toHaveCount(0);

      const sans = await (await contexte.request.get("/api/tickets?limit=200", { headers: ENTETES })).json();
      for (const valeur of ["active", "bidon"]) {
        const rep = await contexte.request.get(`/api/tickets?limit=200&suspicion_securite=${valeur}`, { headers: ENTETES });
        expect(rep.status(), `?suspicion_securite=${valeur}`).toBe(200);
        expect(await rep.json()).toEqual(sans);
      }
      expect((await contexte.request.post("/api/tickets/recherche", { headers: ENTETES, data: { suspicion_securite: "active" } })).status()).toBe(404);
      expect(ticket.id).toBeTruthy();
    } finally {
      await contexte.close();
    }
  } finally {
    await fermer();
  }
});

test("F7 API : valeur hors liste fermée refusée (422) pour l'informatique, GET et POST", async ({ page }) => {
  const get = await page.request.get("/api/tickets?suspicion_securite=bidon", { headers: ENTETES });
  expect(get.status()).toBe(422);
  const post = await page.request.post("/api/tickets/recherche", { headers: ENTETES, data: { suspicion_securite: "aucune" } });
  expect(post.status()).toBe(422);
  expect((await apiGet(page.request, "/tickets?suspicion_securite=active")).total).toBeGreaterThanOrEqual(0);
});
