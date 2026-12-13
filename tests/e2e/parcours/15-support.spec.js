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

// Domaine Support et portail (charte Clarte, lot 5) : liste des tickets (feuille de creation, liste au clavier), fiche
// ticket (une action principale, confirmation d'annulation, note interne, piece jointe, securite), portail salarie (Mon
// materiel, feuille ouverte par « Signaler un problème », notes internes jamais montrees), droits (rh et lecture sans
// acces aux tickets), aucun style en ligne et pas de defilement horizontal a 320 px. Donnees fictives, suffixe propre au
// passage ; chaque test cree ses donnees pour pouvoir etre rejoue seul.
import { randomBytes } from "node:crypto";
import { expect, test } from "@playwright/test";
import { PASSAGE, apiPost, seConnecter } from "../lib/session.js";

const ENTETES = { "X-Kikan-Request": "1" };
let compteur = 0;

function suffixe() {
  compteur += 1;
  return `${PASSAGE}${compteur}`;
}

async function ticketInterne(request, complement = {}) {
  return apiPost(request, "/tickets", {
    nature_code: "panne_materiel", criticite: "moyenne", titre: `Ticket fictif ${suffixe()}`, description: "Donnée fictive de test.", ...complement,
  });
}

// Salarie fictif avec un materiel remis et un compte portail ; renvoie une page connectee au portail (contexte a fermer).
async function salarieDuPortail(page, browser) {
  const n = suffixe();
  const u = await apiPost(page.request, "/users", {
    nom: `Portail${n}`, prenom: "Alix", matricule: `E2E-SP-${n}`, email: `alix.portail${n.toLowerCase()}@exemple.test`, statut: "actif",
  });
  const asset = await apiPost(page.request, "/assets", {
    identifiant_interne: `E2E-SP-${n}`, type: "PC portable", marque: "Marque fictive", modele: "Modèle 14", numero_serie: `SN-SP-${n}`, statut: "stock",
  });
  await apiPost(page.request, "/assignments", { user_id: u.id, asset_ids: [asset.id], cree_par: "informatique", sans_charte: true });
  const compte = await apiPost(page.request, `/users/${u.id}/compte-demandeur`, { mode: "mot_de_passe" });

  const { baseURL } = test.info().project.use;
  const contexte = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
  const connexion = await contexte.request.post("/api/auth/login", {
    headers: ENTETES, data: { username: compte.username, password: compte.mot_de_passe_provisoire } });
  expect(connexion.status(), "connexion du salarié").toBe(200);
  const changement = await contexte.request.post("/api/auth/change-password", {
    headers: ENTETES, data: { old_password: compte.mot_de_passe_provisoire, new_password: `Sp-${randomBytes(12).toString("hex")}-Aa1` } });
  expect(changement.status(), "mot de passe provisoire remplacé").toBe(200);
  const vue = await contexte.newPage();
  await vue.goto("/");
  await vue.evaluate(() => localStorage.setItem("kikan_session", "1"));
  await vue.reload();
  await expect(vue.getByRole("heading", { name: "Mes tickets" })).toBeVisible();
  return { vue, contexte, user: u, asset };
}

test("Tickets : une action principale, feuille ouverte par ?nouveau=1, liste parcourue au clavier", async ({ page }) => {
  const n = suffixe();
  const nom = `Cherche${n}`;
  const u = await apiPost(page.request, "/users", { nom, prenom: "Alix", matricule: `E2E-SR-${n}`, email: `alix.cherche${n.toLowerCase()}@exemple.test`, statut: "actif" });
  const t = await ticketInterne(page.request, { user_id: u.id });
  const adresses = [];
  const recherches = [];
  page.on("request", (r) => {
    adresses.push(r.url());
    if (r.method() === "POST" && new URL(r.url()).pathname === "/api/tickets/recherche") recherches.push(r.postDataJSON());
  });
  await page.goto("/tickets");
  await expect(page).toHaveTitle("Tickets - Kikan");
  await expect(page.locator("h1")).toHaveText("Tickets");
  await expect(page.locator("#contenu .k-btn-principal")).toHaveCount(1);
  await expect(page.getByRole("list", { name: "Chiffres du support" }).locator("li")).toHaveCount(5);

  await page.goto("/tickets?nouveau=1");
  const feuille = page.getByRole("dialog", { name: "Nouveau ticket" });
  await expect(feuille).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(feuille).toBeHidden();
  await expect(page).toHaveURL(/\/tickets$/);

  // Filtre par le nom du salarie, puis Entree sur la ligne ouvre la fiche.
  await page.getByRole("searchbox", { name: "Rechercher" }).fill(nom);
  const ligne = page.getByRole("row").filter({ hasText: t.titre });
  await expect(ligne).toHaveCount(1);
  await expect(page.getByRole("status").filter({ hasText: /ticket/ })).toHaveText("1 ticket");
  // RGPD : le nom cherche part dans le corps de POST /tickets/recherche, jamais dans une adresse (journaux d'acces).
  expect(recherches.some((c) => c.q === nom), "recherche envoyée dans le corps").toBe(true);
  expect(adresses.filter((a) => /\/api\/tickets\?([^#]*&)?q=/.test(a) || decodeURIComponent(a).includes(nom)),
    "nom cherché absent des adresses appelées").toEqual([]);
  await expect(ligne.locator(".k-id")).toHaveText(t.reference);
  await expect(ligne).toContainText("Moyenne");
  await expect(ligne).toContainText("Nouveau");
  await ligne.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(new RegExp(`/tickets/${t.id}$`));
});

test("Fiche ticket : confirmation d'annulation, prise en charge, note interne, pièce jointe et sécurité", async ({ page }) => {
  const t = await ticketInterne(page.request);
  await page.goto(`/tickets/${t.id}`);
  await expect(page).toHaveTitle("Fiche ticket - Kikan");
  await expect(page.locator("h1 .k-id")).toHaveText(t.reference);
  const entete = page.locator(".k-entete-ticket");
  await expect(entete.locator(".k-btn-principal")).toHaveCount(1);

  // Annuler demande une confirmation ; refuser laisse le ticket tel quel et rend le focus.
  const annuler = entete.getByRole("button", { name: "Annuler le ticket…" });
  await annuler.click();
  const dialogue = page.getByRole("alertdialog", { name: "Annuler ce ticket ?" });
  await expect(dialogue).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialogue).toBeHidden();
  await expect(annuler).toBeFocused();
  await expect(entete.locator(".k-badge").first()).toHaveText("Nouveau");

  await entete.getByRole("button", { name: "Prendre en charge" }).click();
  await expect(entete.locator(".k-badge").first()).toHaveText("En cours");
  await expect(page.getByText("Statut passé à « En cours ».")).toBeVisible();

  // Note interne : choix dans le controle segmente, envoi par Ctrl Entree.
  await page.getByRole("group", { name: "Type de message" }).getByRole("button", { name: "Note interne IT" }).click();
  const note = `Note interne fictive ${PASSAGE}`;
  await page.getByRole("textbox", { name: "Note interne" }).fill(note);
  await page.keyboard.press("Control+Enter");
  const message = page.getByRole("list", { name: "Échanges" }).locator("li").filter({ hasText: note });
  await expect(message).toContainText("Note interne IT - invisible du salarié");
  await expect(message).toHaveClass(/interne/);

  // Piece jointe : depot, puis suppression par le dialogue commun.
  await page.getByLabel("Ajouter un fichier").setInputFiles({ name: "journal-fictif.txt", mimeType: "text/plain", buffer: Buffer.from("trace fictive\n") });
  const piece = page.locator(".k-piece").filter({ hasText: "journal-fictif.txt" });
  await expect(piece).toBeVisible();
  await piece.getByRole("button", { name: /^Supprimer/ }).click();
  const suppression = page.getByRole("alertdialog", { name: "Supprimer cette pièce jointe ?" });
  await suppression.getByRole("button", { name: "Supprimer" }).click();
  await expect(piece).toHaveCount(0);

  // Securite : signaler met la carte en alerte et le badge en toutes lettres.
  const securite = page.locator("section").filter({ has: page.getByRole("heading", { name: "Sécurité et dossier d'investigation" }) });
  await securite.getByRole("button", { name: "Signaler un événement de sécurité" }).click();
  await expect(securite).toContainText("Niveau : Signalé");
  await expect(securite).toHaveClass(/k-carte-alerte/);
  await expect(entete).toContainText("Sécurité : Signalé");
});

test("Portail : Signaler un problème ouvre la feuille avec le matériel, notes internes jamais montrées", async ({ page, browser }) => {
  const { vue, contexte, asset } = await salarieDuPortail(page, browser);
  try {
    await vue.goto("/tickets");
    await expect(vue.getByRole("heading", { name: "Page introuvable" })).toBeVisible();
    await vue.getByRole("link", { name: "Retour à mes tickets" }).click();
    await expect(vue).toHaveURL(/\/mes-tickets$/);
    await vue.goto("/mon-materiel");
    await expect(vue).toHaveTitle("Mon matériel - Kikan");
    const ligne = vue.getByRole("row").filter({ hasText: asset.identifiant_interne });
    await expect(ligne.locator(".k-id")).toHaveText(asset.identifiant_interne);
    await ligne.getByRole("link", { name: /Signaler un problème/ }).click();

    const feuille = vue.getByRole("dialog", { name: "Ouvrir un ticket" });
    await expect(feuille).toBeVisible();
    await expect(feuille.getByRole("combobox", { name: /^Matériel concerné/ })).toHaveValue(String(asset.id));
    await feuille.getByRole("textbox", { name: "Objet" }).fill(`Clavier fictif ${PASSAGE}`);
    await feuille.getByRole("combobox", { name: "Nature de la demande" }).selectOption("panne_materiel");
    await feuille.getByRole("button", { name: "Envoyer le ticket" }).click();
    await expect(vue).toHaveURL(/\/mes-tickets\/\d+$/);
    const id = Number(vue.url().split("/").pop());
    await expect(vue.locator("h1")).toContainText(`Clavier fictif ${PASSAGE}`);

    // L'informatique repond publiquement et ajoute une note interne : le salarie ne voit que la reponse publique.
    await apiPost(page.request, `/tickets/${id}/commentaires`, { contenu: `Réponse publique ${PASSAGE}`, interne: false });
    await apiPost(page.request, `/tickets/${id}/commentaires`, { contenu: `Secret interne ${PASSAGE}`, interne: true });
    await vue.reload();
    await expect(vue.getByText(`Réponse publique ${PASSAGE}`)).toBeVisible();
    await expect(vue.locator("#contenu")).not.toContainText(`Secret interne ${PASSAGE}`);
    await expect(vue.locator("#contenu")).not.toContainText("Note interne");
    await expect(vue.locator(".k-entete-ticket").getByRole("button", { name: "Annuler le ticket…" })).toBeVisible();

    // Materiel inconnu ou mal forme dans l'adresse : la feuille s'ouvre sans materiel choisi.
    for (const p of ["999999999", "abc"]) {
      await vue.goto(`/mes-tickets?nouveau=1&asset=${p}`);
      await expect(feuille).toBeVisible();
      await expect(feuille.getByRole("combobox", { name: /^Matériel concerné/ })).toHaveValue("");
    }
  } finally {
    await contexte.close();
  }
});

test("Droits : les rôles rh et lecture n'ont ni la page Tickets ni sa fiche", async ({ page, browser }) => {
  const t = await ticketInterne(page.request);
  const { baseURL } = test.info().project.use;
  for (const role of ["rh", "lecture"]) {
    const compte = { username: `${role}.sp.${PASSAGE.toLowerCase()}`, password: `Sp-${randomBytes(12).toString("hex")}-Aa1` };
    await apiPost(page.request, "/auth/accounts", { ...compte, role, portee_globale: true, nom_affiche: `Essai ${role}` });
    const contexte = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
    try {
      const vue = await contexte.newPage();
      await seConnecter(vue, compte);
      await expect(vue.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
      const nav = vue.getByRole("navigation", { name: "Navigation principale" });
      await expect(nav.getByRole("link", { name: /Support|Tickets/ })).toHaveCount(0);
      await expect(nav.locator('a[href="/tickets"]')).toHaveCount(0);
      for (const chemin of ["/tickets", `/tickets/${t.id}`]) {
        await vue.goto(chemin);
        await expect(vue.getByRole("heading", { name: "Page introuvable" })).toBeVisible();
        await expect(vue.locator("#contenu")).not.toContainText(t.reference);
      }
      const r = await vue.request.get(`/api/tickets/${t.id}`, { headers: ENTETES });
      expect([403, 404], `GET /tickets/{id} pour ${role}`).toContain(r.status());
    } finally {
      await contexte.close();
    }
  }
});

test("Support et portail : aucun style en ligne, pas de défilement horizontal à 320 px", async ({ page, browser }) => {
  const t = await ticketInterne(page.request);
  const { vue, contexte } = await salarieDuPortail(page, browser);
  try {
    const sien = await apiPost(vue.request, "/tickets", { nature_code: "panne_materiel", criticite: "faible", titre: `Souris fictive ${suffixe()}` });
    const parcours = [[page, "/tickets"], [page, `/tickets/${t.id}`], [vue, "/mes-tickets"], [vue, "/mon-materiel"], [vue, `/mes-tickets/${sien.id}`]];
    for (const [p, chemin] of parcours) {
      await p.goto(chemin);
      await expect(p.locator("h1")).toHaveCount(1);
      await p.waitForLoadState("networkidle");
      expect(await p.locator("#contenu [style]").count(), `attribut style dans ${chemin}`).toBe(0);
    }
    for (const [p, chemin] of parcours) {
      await p.setViewportSize({ width: 320, height: 800 });
      await p.goto(chemin);
      await expect(p.locator("h1")).toHaveCount(1);
      await p.waitForLoadState("networkidle");
      const mesures = await p.evaluate(() => ({
        page: document.documentElement.scrollWidth > document.documentElement.clientWidth,
        listes: [...document.querySelectorAll("#contenu .k-defile")].filter((z) => z.scrollWidth > z.clientWidth).length,
      }));
      expect(mesures.page, `défilement horizontal de la page ${chemin}`).toBe(false);
      expect(mesures.listes, `liste qui défile horizontalement dans ${chemin}`).toBe(0);
    }
  } finally {
    await contexte.close();
  }
});

async function creerLotTickets(request, nb, fabriquer) {
  const crees = [];
  for (let i = 0; i < nb; i += 10) {
    const tranche = [];
    for (let j = i; j < Math.min(i + 10, nb); j += 1) {
      tranche.push(ticketInterne(request, fabriquer(j)));
    }
    crees.push(...(await Promise.all(tranche)));
  }
  return crees;
}

test("Pagination Mes tickets (portail) : 120 tickets, droits A/B, erreur page 2 et ?page=99", async ({ page, browser }) => {
  test.setTimeout(120_000);
  const tag = suffixe();
  const a = await salarieDuPortail(page, browser);
  const b = await salarieDuPortail(page, browser);
  try {
    await creerLotTickets(page.request, 120, (i) => ({
      user_id: a.user.id,
      titre: `PagA-${tag}-${String(i + 1).padStart(3, "0")}`,
    }));
    await creerLotTickets(page.request, 25, (i) => ({
      user_id: b.user.id,
      titre: `PagB-${tag}-${String(i + 1).padStart(2, "0")}`,
    }));

    // Critere 1 : 120 tickets, 20 plus recents, "1-20 sur 120 tickets", page 2 appelle GET /tickets?limit=20&offset=20 sans doublon.
    const appels = [];
    a.vue.on("request", (r) => {
      if (r.method() === "GET" && new URL(r.url()).pathname === "/api/tickets") appels.push(r.url());
    });
    await a.vue.goto("/mes-tickets");
    const statutA = a.vue.locator(".pagination [role='status']");
    await expect(statutA).toHaveText("1-20 sur 120 tickets");
    await expect(a.vue.locator("tbody tr")).toHaveCount(20);
    const refsP1 = await a.vue.locator("tbody .k-id").allTextContents();
    expect(new Set(refsP1).size).toBe(20);

    await a.vue.getByRole("button", { name: "Suivant" }).click();
    await expect(statutA).toHaveText("21-40 sur 120 tickets");
    await expect(a.vue.locator("tbody tr")).toHaveCount(20);
    expect(appels.some((u) => /\/api\/tickets\?limit=20&offset=20$/.test(u)), "GET /tickets?limit=20&offset=20").toBe(true);
    const refsP2 = await a.vue.locator("tbody .k-id").allTextContents();
    expect(refsP2.filter((r) => refsP1.includes(r)), "aucun doublon entre page 1 et page 2").toEqual([]);

    // Critere 2 (droits) : A parcourt toutes ses pages sans jamais voir un ticket de B ; total = 120.
    const vusA = new Set([...refsP1, ...refsP2]);
    for (let p = 3; p <= 6; p += 1) {
      await a.vue.getByRole("button", { name: "Suivant" }).click();
      await expect(statutA).toHaveText(`${(p - 1) * 20 + 1}-${p * 20} sur 120 tickets`);
      const textes = await a.vue.locator("tbody tr").allTextContents();
      expect(textes.some((txt) => txt.includes(`PagB-${tag}`)), `aucun ticket de B en page ${p}`).toBe(false);
      for (const r of await a.vue.locator("tbody .k-id").allTextContents()) vusA.add(r);
    }
    expect(vusA.size, "120 tickets distincts pour A").toBe(120);

    // Salarie B : 25 tickets (20 + 5), jamais un ticket de A.
    await b.vue.goto("/mes-tickets");
    const statutB = b.vue.locator(".pagination [role='status']");
    await expect(statutB).toHaveText("1-20 sur 25 tickets");
    const vusB = new Set(await b.vue.locator("tbody .k-id").allTextContents());
    expect((await b.vue.locator("tbody tr").allTextContents()).some((txt) => txt.includes(`PagA-${tag}`))).toBe(false);
    await b.vue.getByRole("button", { name: "Suivant" }).click();
    await expect(statutB).toHaveText("21-25 sur 25 tickets");
    await expect(b.vue.locator("tbody tr")).toHaveCount(5);
    for (const r of await b.vue.locator("tbody .k-id").allTextContents()) vusB.add(r);
    expect(vusB.size, "25 tickets distincts pour B").toBe(25);
    expect([...vusB].filter((r) => vusA.has(r)), "aucun ticket commun entre A et B").toEqual([]);

    // Critere 3 : echec API en passant a la page 2 -> message d'erreur, page 1 reste visible.
    await a.vue.goto("/mes-tickets");
    await expect(statutA).toHaveText("1-20 sur 120 tickets");
    const avantErreur = await a.vue.locator("tbody .k-id").allTextContents();
    const bloquerPage2 = (route) => route.fulfill({
      status: 500, contentType: "application/json", body: JSON.stringify({ detail: "Erreur serveur fictive" }),
    });
    await a.vue.route("**/api/tickets?limit=20&offset=20", bloquerPage2);
    await a.vue.getByRole("button", { name: "Suivant" }).click();
    await expect(a.vue.getByRole("alert")).toBeVisible();
    await expect(statutA).toHaveText("1-20 sur 120 tickets");
    expect(await a.vue.locator("tbody .k-id").allTextContents()).toEqual(avantErreur);
    await a.vue.unroute("**/api/tickets?limit=20&offset=20", bloquerPage2);

    // Critere 4 : ?page=99 affiche la derniere page (page 6), pas une liste vide.
    await a.vue.goto("/mes-tickets?page=99");
    await expect(statutA).toHaveText("101-120 sur 120 tickets");
    await expect(a.vue.locator("tbody tr")).toHaveCount(20);
    await expect(a.vue).toHaveURL(/page=6/);
  } finally {
    await a.contexte.close();
    await b.contexte.close();
  }
});

test("Pagination Tickets (informatique) : 120 tickets, filtres, ?page=99 et recherche q dans le corps POST", async ({ page }) => {
  test.setTimeout(120_000);
  const tag = suffixe();
  const terme = `PagIT${tag}`;
  await creerLotTickets(page.request, 120, (i) => ({
    criticite: i >= 100 ? "critique" : "moyenne",
    titre: `${terme}-${String(i + 1).padStart(3, "0")}`,
  }));

  const adresses = [];
  const corpsPost = [];
  page.on("request", (r) => {
    adresses.push(r.url());
    if (r.method() === "POST" && new URL(r.url()).pathname === "/api/tickets/recherche") corpsPost.push(r.postDataJSON());
  });

  // Critere 5 : 20 lignes avec le total, page 2 donne les suivantes, changer un filtre ramene a la page 1.
  await page.goto("/tickets");
  const statutPag = page.locator(".pagination [role='status']");
  await expect(statutPag).toContainText(/^1-20 sur \d+ résultats?$/);
  await expect(page.locator("tbody tr")).toHaveCount(20);
  const refsP1 = await page.locator("tbody .k-id").allTextContents();

  await page.getByRole("button", { name: "Suivant" }).click();
  await expect(statutPag).toContainText(/^21-40 sur \d+ résultats?$/);
  await expect(page).toHaveURL(/page=2/);
  const refsP2 = await page.locator("tbody .k-id").allTextContents();
  expect(refsP2.filter((r) => refsP1.includes(r)), "aucun doublon entre page 1 et page 2").toEqual([]);

  await page.getByLabel("Criticité").selectOption("critique");
  await expect(page).not.toHaveURL(/page=2/);
  await expect(statutPag).toContainText(/^1-/);

  // Critere 6 : recherche q + changement de page -> q part dans POST /tickets/recherche, jamais dans l'adresse.
  await page.getByLabel("Criticité").selectOption("");
  await page.getByRole("searchbox", { name: "Rechercher" }).fill(terme);
  await expect(statutPag).toHaveText("1-20 sur 120 résultats");
  const refsRechP1 = await page.locator("tbody .k-id").allTextContents();

  await page.getByRole("button", { name: "Suivant" }).click();
  await expect(statutPag).toHaveText("21-40 sur 120 résultats");
  const refsRechP2 = await page.locator("tbody .k-id").allTextContents();
  expect(refsRechP2.filter((r) => refsRechP1.includes(r)), "aucun doublon en recherche paginee").toEqual([]);
  expect(corpsPost.some((c) => c?.q === terme && c?.limit === 20 && c?.offset === 20), "q + limit + offset dans POST").toBe(true);
  expect(adresses.filter((u) => /([?&])q=/.test(u) || decodeURIComponent(u).includes(terme)), "q absent de toute adresse").toEqual([]);
  expect(decodeURIComponent(page.url())).not.toContain(terme);

  // Changer q ramene a la page 1.
  await page.getByRole("searchbox", { name: "Rechercher" }).fill(`${terme}-001`);
  await expect(page).not.toHaveURL(/page=2/);
  await expect(statutPag).toHaveText("1-1 sur 1 résultat");

  // Critere 4 cote IT : ?page=99 affiche la derniere page, pas une liste vide.
  await page.goto("/tickets?page=99");
  await expect(page.locator("tbody tr")).not.toHaveCount(0);
  await expect(statutPag).toContainText(/sur \d+ résultats?$/);
  await expect(page).not.toHaveURL(/page=99/);
});
