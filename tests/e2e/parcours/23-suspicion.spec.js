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

// Marqueur de suspicion de securite : liste, fiche, confirmation au clavier, etat ecarte, echec de l'appel, ticket clos et absence
// de trace cote salarie. Les tickets suspects arrivent par l'API /v1 avec un jeton d'ecriture (comme la passerelle n8n) ;
// donnees fictives (@exemple.test).
import { randomBytes } from "node:crypto";
import { expect, test } from "@playwright/test";
import { apiGet, apiPost, PASSAGE } from "../lib/session.js";

const ENTETES = { "X-Kikan-Request": "1" };
let compteur = 0;

// Entite, salarie fictif (ses tickets lui sont rattaches par son adresse) et jeton d'ecriture pour la passerelle.
async function preparer(page, playwright) {
  compteur += 1;
  const n = `${PASSAGE}${compteur}`;
  const entite = await apiPost(page.request, "/entites", { code: `E2E-SU-${n}`, nom: `Entite suspicion ${n}` });
  const adresse = `e2e.suspicion.${n.toLowerCase()}@exemple.test`;
  const user = await apiPost(page.request, "/users", {
    matricule: `E2E-SU-${n}`, nom: "Marqueur", prenom: "Fictif", email: adresse, entite_id: entite.id, statut: "actif",
  });
  const jeton = await apiPost(page.request, "/integrations/tokens", {
    nom: `Passerelle mail suspicion ${n}`, source: "e2e-suspicion", droits: ["tickets_lecture", "tickets_ecriture"],
    portee_globale: true, jours: 1,
  });
  const externe = await playwright.request.newContext({ baseURL: test.info().project.use.baseURL, ignoreHTTPSErrors: true });
  let rang = 0;
  async function mail(suspicion, titre) {
    rang += 1;
    const r = await externe.put(`/api/v1/tickets/e2e-suspicion-${n.toLowerCase()}-${rang}`, {
      headers: { Authorization: `Bearer ${jeton.jeton}` },
      data: { nature_code: "autre", titre, canal: "email", demandeur_email: adresse, suspicion_securite: suspicion },
    });
    expect(r.ok(), `PUT mail ${titre} -> ${r.status()}`).toBeTruthy();
    return r.json();
  }
  return { user, mail, fermer: () => externe.dispose() };
}

const ligneDe = (page, ticket) => page.getByRole("row").filter({ has: page.getByRole("link", { name: ticket.reference }) });
const chercher = async (page) => {
  await page.goto("/tickets");
  await page.getByRole("searchbox", { name: "Rechercher" }).fill(PASSAGE);
};

test("S1 S2 Liste : badge de suspicion (Hameçonnage, Vol), absent d'un ticket ordinaire, présent sur le parent d'une campagne", async ({ page, playwright }) => {
  const { mail, fermer } = await preparer(page, playwright);
  const courant = await apiGet(page.request, "/parametres/tickets");
  const reglage = (donnees) => page.request.put("/api/parametres/tickets", {
    headers: ENTETES, data: { cloture_auto_jours: courant.cloture_auto_jours, ...donnees },
  });
  try {
    const hameconnage = await mail("phishing", `Facture à régler en urgence ${PASSAGE}`);
    const vol = await mail("vol", `Ordinateur portable introuvable ${PASSAGE}`);
    const ordinaire = await mail("aucune", `Imprimante du 2e étage ${PASSAGE}`);
    expect((await reglage({ campagne_fenetre_heures: 48, campagne_seuil: 1 })).ok()).toBeTruthy();
    const sujet = `Votre colis est bloqué ${PASSAGE}`;
    const parent = await mail("phishing", sujet);
    for (let n = 0; n < 2; n += 1) expect((await mail("phishing", sujet)).regroupe).toBe(true);

    await chercher(page);
    await expect(ligneDe(page, hameconnage)).toContainText("Suspicion : Hameçonnage");
    await expect(ligneDe(page, vol)).toContainText("Suspicion : Vol");
    await expect(ligneDe(page, ordinaire).locator(".k-badge.suspicion, .k-badge.ecartee")).toHaveCount(0);
    await expect(ligneDe(page, parent)).toContainText("Suspicion : Hameçonnage");
    await expect(ligneDe(page, parent)).toContainText("3 mails");
    await expect(page.getByRole("row").filter({ hasText: /phishing/i })).toHaveCount(0);
  } finally {
    await reglage({ campagne_fenetre_heures: courant.campagne_fenetre_heures, campagne_seuil: courant.campagne_seuil });
    await fermer();
  }
});

test("S1 Liste : « Signalé » et la suspicion se posent côte à côte (réponse du serveur modifiée pour ce cas, jamais produit par le serveur)", async ({ page }) => {
  const signale = await apiPost(page.request, "/tickets", {
    nature_code: "autre", criticite: "haute", titre: `Mot de passe partagé par erreur ${PASSAGE}`, description: "Donnée fictive de test.",
    signaler_securite: true,
  });
  await page.route("**/api/tickets/recherche", async (route) => {
    const reponse = await route.fetch();
    const corps = await reponse.json();
    for (const t of Array.isArray(corps) ? corps : corps.items) if (t.id === signale.id) t.suspicion_securite = "phishing";
    await route.fulfill({ response: reponse, json: corps });
  });
  await chercher(page);
  const ligne = ligneDe(page, signale);
  await expect(ligne.locator(".k-badge", { hasText: "Signalé" })).toBeVisible();
  await expect(ligne.locator(".k-badge.suspicion")).toHaveText("Suspicion : Hameçonnage");
});

test("S3 S4 S5 Fiche : badge, encadré, confirmation (focus sur Annuler, bouton bleu), puis état écarté sans bouton", async ({ page, playwright }) => {
  const { mail, fermer } = await preparer(page, playwright);
  try {
    const ticket = await mail("phishing", `Facture à régler en urgence ${PASSAGE}`);
    await page.goto(`/tickets/${ticket.id}`);
    await expect(page.locator(".k-badge.suspicion")).toHaveText("Suspicion : Hameçonnage");
    const encadre = page.getByRole("region", { name: "Suspicion : Hameçonnage" });
    await expect(encadre).toContainText("Aucun niveau de sécurité n'est appliqué");
    const ecarter = encadre.getByRole("button", { name: "Écarter la suspicion" });
    await expect(ecarter).toHaveAccessibleDescription("Suspicion : Hameçonnage");

    // Annuler : rien ne change, le focus revient au bouton.
    await ecarter.click();
    const fenetre = page.getByRole("dialog", { name: "Écarter la suspicion « Hameçonnage » ?" });
    await expect(fenetre).toBeVisible();
    await expect(fenetre).toHaveAccessibleDescription(new RegExp(ticket.reference));
    await expect(fenetre).toContainText("ne la reposera pas");
    await expect(fenetre).toContainText("journal d'audit");
    await expect(fenetre.getByRole("textbox")).toHaveCount(0);  // aucun motif a saisir
    await expect(fenetre.getByRole("button", { name: "Annuler" })).toBeFocused();
    await expect(fenetre.getByRole("button", { name: "Écarter la suspicion" })).toHaveClass(/k-btn-principal/);
    await fenetre.getByRole("button", { name: "Annuler" }).click();
    await expect(fenetre).toBeHidden();
    await expect(ecarter).toBeFocused();
    expect((await apiGet(page.request, `/tickets/${ticket.id}`)).suspicion_securite).toBe("phishing");

    // Confirmer : message annonce, etat ecarte, plus de bouton, focus sur le titre de l'encadre.
    await ecarter.click();
    await fenetre.getByRole("button", { name: "Écarter la suspicion" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Suspicion écartée." })).toBeVisible();
    await expect(page.locator(".k-badge.ecartee")).toHaveText("Suspicion écartée");
    await expect(page.locator(".k-badge.suspicion")).toHaveCount(0);
    const ecartee = page.getByRole("region", { name: "Suspicion écartée" });
    await expect(ecartee).toContainText("Écartée par l'informatique");
    await expect(ecartee).not.toContainText(/\d{2}\/\d{2}\/\d{4}/);
    await expect(page.getByRole("button", { name: "Écarter la suspicion" })).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "Suspicion écartée", level: 3 })).toBeFocused();
    expect((await apiGet(page.request, `/tickets/${ticket.id}`)).suspicion_securite).toBe("ecartee");

    // La suspicion reste visible en liste, en badge neutre.
    await chercher(page);
    await expect(ligneDe(page, ticket).locator(".k-badge.ecartee")).toHaveText("Suspicion écartée");
  } finally {
    await fermer();
  }
});

test("S6 Échec : l'appel refusé par le serveur s'affiche en alerte, la suspicion et le bouton restent", async ({ page, playwright }) => {
  const { mail, fermer } = await preparer(page, playwright);
  try {
    const ticket = await mail("vol", `Ordinateur portable introuvable ${PASSAGE}`);
    await page.route("**/api/tickets/*/securite/suspicion", (route) => route.fulfill({ status: 500, json: { detail: "Erreur interne simulée" } }));
    await page.goto(`/tickets/${ticket.id}`);
    await page.getByRole("button", { name: "Écarter la suspicion" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Écarter la suspicion" }).click();
    await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toBeVisible();
    await expect(page.getByRole("status").filter({ hasText: "Suspicion écartée." })).toHaveCount(0);
    await expect(page.locator(".k-badge.suspicion")).toHaveText("Suspicion : Vol");
    await expect(page.getByRole("button", { name: "Écarter la suspicion" })).toBeVisible();
  } finally {
    await fermer();
  }
});

test("S7 Ticket clos : l'encadré reste, sans bouton", async ({ page, playwright }) => {
  const { mail, fermer } = await preparer(page, playwright);
  try {
    const ticket = await mail("vol", `Ordinateur portable introuvable ${PASSAGE}`);
    await apiPost(page.request, `/tickets/${ticket.id}/statut`, { statut: "annule" });
    await page.goto(`/tickets/${ticket.id}`);
    const encadre = page.getByRole("region", { name: "Suspicion : Vol" });
    await expect(encadre).toContainText("Le ticket est clos.");
    await expect(page.getByRole("button", { name: "Écarter la suspicion" })).toHaveCount(0);
  } finally {
    await fermer();
  }
});

test("S8 Salarié : aucune trace de la suspicion, ni dans l'interface ni dans la réponse du serveur", async ({ page, browser, playwright }) => {
  const { user, mail, fermer } = await preparer(page, playwright);
  const titre = `Facture à régler en urgence ${PASSAGE}`;
  try {
    const ticket = await mail("phishing", titre);
    expect((await apiGet(page.request, `/tickets/${ticket.id}`)).user_id, "ticket rattaché au salarié").toBe(user.id);
    const compte = await apiPost(page.request, `/users/${user.id}/compte-demandeur`, { mode: "mot_de_passe" });
    const { baseURL } = test.info().project.use;
    const contexte = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
    try {
      const connexion = await contexte.request.post("/api/auth/login", {
        headers: ENTETES, data: { username: compte.username, password: compte.mot_de_passe_provisoire } });
      expect(connexion.status(), "connexion du salarié").toBe(200);
      const changement = await contexte.request.post("/api/auth/change-password", {
        headers: ENTETES, data: { old_password: compte.mot_de_passe_provisoire, new_password: `Sp-${randomBytes(12).toString("hex")}-Aa1` } });
      expect(changement.status(), "mot de passe provisoire remplacé").toBe(200);
      const vue = await contexte.newPage();
      await vue.goto("/");
      await vue.evaluate(() => localStorage.setItem("kikan_session", "1"));
      await vue.goto("/mes-tickets");
      await expect(vue.getByRole("heading", { name: "Mes tickets" })).toBeVisible();
      await expect(vue.getByRole("row").filter({ hasText: titre })).toHaveCount(1);
      await expect(vue.locator(".k-badge.suspicion, .k-badge.ecartee")).toHaveCount(0);
      await vue.getByRole("link", { name: titre }).click();
      await expect(vue.getByRole("heading", { name: new RegExp(titre) })).toBeVisible();
      await expect(vue.locator(".k-badge.suspicion, .k-badge.ecartee")).toHaveCount(0);
      await expect(vue.getByRole("region", { name: /suspicion/i })).toHaveCount(0);
      await expect(vue.getByRole("button", { name: /suspicion/i })).toHaveCount(0);

      const liste = await (await contexte.request.get("/api/tickets", { headers: ENTETES })).json();
      const fiche = await (await contexte.request.get(`/api/tickets/${ticket.id}`, { headers: ENTETES })).json();
      for (const vueApi of [fiche, ...(liste.items || liste)]) {
        expect(Object.keys(vueApi)).not.toContain("suspicion_securite");
        expect(Object.keys(vueApi)).not.toContain("nb_mails");
      }
      expect((await contexte.request.delete(`/api/tickets/${ticket.id}/securite/suspicion`, { headers: ENTETES })).status()).toBe(404);
    } finally {
      await contexte.close();
    }
  } finally {
    await fermer();
  }
});
