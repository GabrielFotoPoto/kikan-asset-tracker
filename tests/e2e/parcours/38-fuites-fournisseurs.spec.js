/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

import { randomBytes } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";
import { apiGet, apiPost, PASSAGE } from "../lib/session.js";

const SORTIE = process.env.KIKAN_E2E_SORTIE || "tests/e2e/sortie";

function cheminCapture(nom) {
  const dir = path.join(SORTIE, "captures");
  fs.mkdirSync(dir, { recursive: true });
  return path.join(dir, nom);
}

const VEILLE_ALERTE = {
  active: true,
  source_url: "https://frenchbreaches.com/feed.xml",
  derniere_lecture: "2026-12-28T08:15:00Z",
  derniere_tentative: "2026-12-28T09:15:00Z",
  erreur: "delai_depasse",
  derniere_erreur_le: "2026-12-28T09:15:00Z",
  alerte_panne: true,
  ignorees: 2,
  entrees_manquees: true,
  entrees_manquees_detecte_le: "2026-12-28T08:15:00Z",
  entrees_manquees_depuis: "2026-12-20T08:00:00Z",
  intervalle_heures: 6,
  alerte_heures: 48,
  conservation_decision_jours: 90,
  conservation_sans_decision_jours: 180,
  bandeau_manquees_jours: 7,
};

const PROPOSITIONS_BASE = [
  {
    id: 1,
    titre: "Incident <script>alert(1)</script> (via Beta ZZ-TEST)",
    niveau: "credible",
    confirme: false,
    mention_niveau: "Revendication, non confirmée",
    publie_le: "2026-12-28T07:00:00Z",
    lu_le: "2026-12-28T08:15:00Z",
    fournisseur_touche: "Beta ZZ-TEST",
    fournisseur_id: 10,
    lien: "https://frenchbreaches.com/article-zz-test-1",
    statut: "a_valider",
    traite_le: null,
    ticket_id: null,
  },
  {
    id: 2,
    titre: "Fuite confirmée Alpha ZZ-TEST",
    niveau: "confirmed",
    confirme: true,
    mention_niveau: "Confirmée",
    publie_le: "2026-12-27T18:00:00Z",
    lu_le: "2026-12-28T08:15:00Z",
    fournisseur_touche: "Alpha ZZ-TEST",
    fournisseur_id: 11,
    lien: "https://frenchbreaches.com/article-zz-test-2",
    statut: "a_valider",
    traite_le: null,
    ticket_id: null,
  },
];

async function simulerFuites(page, { vide = false, erreur = false } = {}) {
  let propositions = vide ? [] : PROPOSITIONS_BASE.map((p) => ({ ...p }));
  let fournisseurs = [
    { id: 10, nom: "Alpha ZZ-TEST", alias: ["Beta ZZ-TEST"], cree_le: "2026-12-27T10:00:00Z", maj_le: "2026-12-27T10:00:00Z" },
  ];
  let reglages = {
    active: false,
    intervalle_heures: 6,
    alerte_heures: 48,
    conservation_decision_jours: 90,
    conservation_sans_decision_jours: 180,
    bandeau_manquees_jours: 7,
  };
  let actions = [
    { id: 1, code: "contacter_fournisseur", fait: false, fait_le: null, fait_par: null },
    { id: 2, code: "verifier_donnees", fait: true, fait_le: "2026-12-28T09:00:00Z", fait_par: "admin" },
    { id: 3, code: "action_inconnue_future", fait: false, fait_le: null, fait_par: null },
  ];

  await page.route(/\/api\/tickets\/(1|2)$/, async (route) => {
    if (route.request().method() === "GET") {
      const id = route.request().url().endsWith("/2") ? 2 : 1;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id,
          reference: `TKT-ZZ-TEST-${id}`,
          titre: "Fuite fournisseur Alpha ZZ-TEST",
          description: "Incident fournisseur ZZ-TEST",
          statut: id === 2 ? "ferme" : "nouveau",
          criticite: "moyenne",
          canal: "interne",
          nature_code: "incident",
          niveau_securite: "signale",
          cree_le: "2026-12-28T09:00:00Z",
          maj_le: "2026-12-28T09:00:00Z",
          pieces_jointes: [],
          messages: [],
        }),
      });
      return;
    }
    await route.continue();
  });

  await page.route(/\/api\/tickets\/(1|2)\/securite$/, async (route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ dossier: null }) });
  });

  await page.route("**/api/accueil/compteurs", async (route) => {
    const resp = await route.fetch();
    const json = await resp.json();
    const aValider = propositions.filter((p) => p.statut === "a_valider").length;
    if (aValider > 0) json.fuites_a_valider = aValider;
    else delete json.fuites_a_valider;
    await route.fulfill({ status: resp.status(), contentType: "application/json", body: JSON.stringify(json) });
  });

  await page.route("**/api/fuites-fournisseurs/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const p = url.pathname.replace(/^\/api/, "");

    if (erreur && p === "/fuites-fournisseurs/propositions") {
      await route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "Erreur serveur ZZ-TEST" }) });
      return;
    }

    if (p === "/fuites-fournisseurs/propositions" && req.method() === "GET") {
      const statut = url.searchParams.get("statut") || "a_valider";
      const niveau = url.searchParams.get("niveau");
      const compteurs = {
        a_valider: propositions.filter((x) => x.statut === "a_valider").length,
        ecarte: propositions.filter((x) => x.statut === "ecarte").length,
        ticket_cree: propositions.filter((x) => x.statut === "ticket_cree").length,
      };
      const filtrees = propositions.filter((x) => x.statut === statut && (!niveau || x.niveau === niveau));
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ veille: VEILLE_ALERTE, compteurs, total: filtrees.length, lignes: filtrees }),
      });
      return;
    }

    const mTicket = p.match(/^\/fuites-fournisseurs\/propositions\/(\d+)\/ticket$/);
    if (mTicket && req.method() === "POST") {
      const id = Number(mTicket[1]);
      const body = req.postDataJSON();
      if (!body || typeof body.titre !== "string" || !("entite_id" in body) || !["faible", "moyenne", "haute", "critique"].includes(body.criticite)) {
        await route.fulfill({ status: 422, contentType: "application/json", body: JSON.stringify({ detail: "Corps invalide" }) });
        return;
      }
      const prop = propositions.find((x) => x.id === id);
      if (!prop || prop.statut === "ecarte") {
        await route.fulfill({ status: 409, contentType: "application/json", body: JSON.stringify({ detail: "Proposition écartée" }) });
        return;
      }
      const deja = prop.statut === "ticket_cree";
      prop.statut = "ticket_cree";
      prop.ticket_id = 1;
      await route.fulfill({ status: deja ? 200 : 201, contentType: "application/json", body: JSON.stringify({ ticket_id: 1, deja_cree: deja }) });
      return;
    }

    if (p === "/fuites-fournisseurs/propositions/ecarter" && req.method() === "POST") {
      const { ids } = req.postDataJSON();
      propositions = propositions.map((x) => (ids.includes(x.id) ? { ...x, statut: "ecarte" } : x));
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ecartes: ids.length }) });
      return;
    }

    if (p === "/fuites-fournisseurs/propositions/retablir" && req.method() === "POST") {
      const { ids } = req.postDataJSON();
      propositions = propositions.map((x) => (ids.includes(x.id) ? { ...x, statut: "a_valider" } : x));
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ retablis: ids.length }) });
      return;
    }

    if (p === "/fuites-fournisseurs/fournisseurs" && req.method() === "GET") {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ total: fournisseurs.length, fournisseurs }) });
      return;
    }

    if (p === "/fuites-fournisseurs/fournisseurs" && req.method() === "POST") {
      const body = req.postDataJSON();
      const cree = { id: 100 + fournisseurs.length, nom: body.nom, alias: body.alias || [], cree_le: "2026-12-28T10:00:00Z", maj_le: "2026-12-28T10:00:00Z" };
      fournisseurs = [...fournisseurs, cree];
      await route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(cree) });
      return;
    }

    const mMaj = p.match(/^\/fuites-fournisseurs\/fournisseurs\/(\d+)$/);
    if (mMaj && req.method() === "PUT") {
      const id = Number(mMaj[1]);
      const body = req.postDataJSON();
      fournisseurs = fournisseurs.map((f) => (f.id === id ? { ...f, nom: body.nom ?? f.nom, alias: body.alias ?? f.alias } : f));
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(fournisseurs.find((f) => f.id === id)) });
      return;
    }
    if (mMaj && req.method() === "DELETE") {
      const id = Number(mMaj[1]);
      fournisseurs = fournisseurs.filter((f) => f.id !== id);
      await route.fulfill({ status: 204, body: "" });
      return;
    }

    if (p === "/fuites-fournisseurs/suggestions" && req.method() === "GET") {
      const suggs = Array.from({ length: 200 }, (_, i) => ({
        nom: `Editeur ${String(i + 1).padStart(3, "0")} ZZ-TEST`,
        source: i % 3 === 0 ? "application" : i % 3 === 1 ? "materiel" : "edr",
      }));
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ total: 235, suggestions: suggs }) });
      return;
    }

    if (p === "/fuites-fournisseurs/reglages" && req.method() === "GET") {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(reglages) });
      return;
    }
    if (p === "/fuites-fournisseurs/reglages" && req.method() === "PUT") {
      reglages = { ...reglages, ...req.postDataJSON() };
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(reglages) });
      return;
    }

    if (/^\/fuites-fournisseurs\/tickets\/\d+\/actions$/.test(p) && req.method() === "GET") {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ actions }) });
      return;
    }

    const mAct = p.match(/^\/fuites-fournisseurs\/tickets\/\d+\/actions\/(\d+)$/);
    if (mAct && req.method() === "PUT") {
      const aid = Number(mAct[1]);
      const { fait } = req.postDataJSON();
      actions = actions.map((a) => (a.id === aid ? { ...a, fait, fait_le: fait ? "2026-12-28T10:05:00Z" : null, fait_par: fait ? "admin" : null } : a));
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(actions.find((a) => a.id === aid)) });
      return;
    }

    await route.continue();
  });
}

test.afterEach(({ page }) => page.unrouteAll({ behavior: "wait" }));

test("Fuites fournisseurs (vraies routes) : suivre, creer ticket, cocher/decocher, clore et captures", async ({ page }) => {
  await page.goto("/fuites-fournisseurs");
  await expect(page.getByRole("heading", { level: 1, name: "Fuites fournisseurs" })).toBeVisible();

  const listeProps = page.getByRole("list", { name: "Propositions" }).getByRole("listitem");
  await expect(listeProps.first()).toBeVisible();
  await expect(page.getByText("Fuite confirmee Alpha ZZ-TEST")).toBeVisible();

  // 1. Onglet Fournisseurs suivis : suivre un fournisseur reel en base + captures Nuit / Clair
  await page.getByRole("tab", { name: "Fournisseurs suivis" }).click();
  await page.getByLabel("Nom du fournisseur ou produit").fill("LogiPaie ZZ-TEST");
  await page.getByLabel("Alias facultatifs (séparés par des virgules)").fill("Portail Paie ZZ-TEST");
  await page.getByRole("button", { name: "Ajouter à la liste" }).click();
  await expect(page.getByText("Fournisseur « LogiPaie ZZ-TEST » ajouté.")).toBeVisible();

  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "dark"));
  await page.screenshot({ path: cheminCapture("fuites-reel-fournisseurs-nuit.png"), fullPage: true });
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"));
  await page.screenshot({ path: cheminCapture("fuites-reel-fournisseurs-clair.png"), fullPage: true });
  await page.evaluate(() => document.documentElement.removeAttribute("data-theme"));

  // 2. Onglet Reglages : enregistrer un reglage sans activer le flux + captures Nuit / Clair
  await page.getByRole("tab", { name: "Réglages" }).click();
  await page.getByLabel("Fréquence de lecture (heures)").fill("12");
  await page.getByRole("button", { name: "Enregistrer les réglages" }).click();
  await expect(page.getByText("Réglages enregistrés.")).toBeVisible();

  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "dark"));
  await page.screenshot({ path: cheminCapture("fuites-reel-reglages-nuit.png"), fullPage: true });
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"));
  await page.screenshot({ path: cheminCapture("fuites-reel-reglages-clair.png"), fullPage: true });
  await page.evaluate(() => document.documentElement.removeAttribute("data-theme"));

  // 3. Revenir aux Propositions et creer un vrai ticket depuis la proposition ZZ-TEST
  await page.getByRole("tab", { name: "Propositions" }).click();
  const propAlpha = page.getByRole("list", { name: "Propositions" }).getByRole("listitem").filter({ hasText: "Fuite confirmee Alpha ZZ-TEST" });
  await propAlpha.getByRole("button", { name: "Créer un ticket" }).click();
  const dialog = page.getByRole("dialog", { name: "Créer un ticket depuis cette proposition" });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Créer le ticket" }).click();
  await expect(page.getByText("Ticket créé.")).toBeVisible();

  const lienTicket = page.getByRole("link", { name: "Ouvrir le ticket" });
  await expect(lienTicket).toBeVisible();
  const hrefTicket = await lienTicket.getAttribute("href");
  const ticketId = Number(String(hrefTicket).split("/").pop());
  expect(ticketId).toBeGreaterThan(0);

  // 4. Ouvrir le vrai ticket : pas d'expediteur non verifie, cocher/decocher, recharger
  await lienTicket.click();
  await expect(page).toHaveURL(new RegExp(`/tickets/${ticketId}$`));
  await expect(page.getByText("Expéditeur non vérifié")).toHaveCount(0);

  const zoneActions = page.getByRole("region", { name: "Actions de vérification (fuite fournisseur)" });
  await expect(zoneActions).toBeVisible();
  const caseContacter = zoneActions.getByLabel("Contacter le fournisseur");
  await expect(caseContacter).not.toBeChecked();

  const repCocher = page.waitForResponse((r) => r.url().includes(`/api/fuites-fournisseurs/tickets/${ticketId}/actions/`) && r.request().method() === "PUT");
  await caseContacter.click();
  expect((await repCocher).status()).toBe(200);
  await expect(caseContacter).toBeChecked();
  await expect(zoneActions).toContainText("Fait par admin");
  await page.screenshot({ path: cheminCapture("fuites-reel-ticket-cases.png"), fullPage: true });

  await page.reload();
  const zoneApresReload = page.getByRole("region", { name: "Actions de vérification (fuite fournisseur)" });
  await expect(zoneApresReload.getByLabel("Contacter le fournisseur")).toBeChecked();

  const repDecocher = page.waitForResponse((r) => r.url().includes(`/api/fuites-fournisseurs/tickets/${ticketId}/actions/`) && r.request().method() === "PUT");
  await zoneApresReload.getByLabel("Contacter le fournisseur").click();
  expect((await repDecocher).status()).toBe(200);
  await expect(zoneApresReload.getByLabel("Contacter le fournisseur")).not.toBeChecked();

  // 5. Clore le ticket et verifier les cases visibles mais desactivees
  await apiPost(page.request, `/tickets/${ticketId}/securite/niveau`, { niveau_securite: "sans_suite" });
  await apiPost(page.request, `/tickets/${ticketId}/statut`, { statut: "en_cours" });
  await apiPost(page.request, `/tickets/${ticketId}/statut`, { statut: "resolu" });
  await apiPost(page.request, `/tickets/${ticketId}/statut`, { statut: "ferme" });

  await page.reload();
  const zoneClos = page.getByRole("region", { name: "Actions de vérification (fuite fournisseur)" });
  await expect(zoneClos).toBeVisible();
  await expect(zoneClos).toContainText("Ticket clos ou annulé : les cases ne peuvent plus être modifiées.");
  await expect(zoneClos.getByLabel("Contacter le fournisseur")).toBeDisabled();
  await page.screenshot({ path: cheminCapture("fuites-reel-ticket-clos.png"), fullPage: true });
});

test("Fuites fournisseurs (vraies routes) : comptes rh et lecture sans menu, page ni compteur", async ({ page, browser }, testInfo) => {
  const baseURL = testInfo.project.use.baseURL;
  const suffixe = PASSAGE.toLowerCase();
  for (const role of ["rh", "lecture"]) {
    const compte = {
      username: `${role}.fuites.${suffixe}`,
      password: `Fu-${randomBytes(12).toString("hex")}-Aa1`,
    };
    await apiPost(page.request, "/auth/accounts", {
      ...compte,
      role,
      portee_globale: true,
      nom_affiche: `${role.toUpperCase()} Fuites ZZ-TEST`,
    });

    const contexte = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
    try {
      const p = await contexte.newPage();
      await p.goto("/");
      await p.getByLabel("Identifiant").fill(compte.username);
      await p.getByLabel("Mot de passe").fill(compte.password);
      await p.getByRole("button", { name: "Se connecter" }).click();
      await expect(p.getByRole("navigation")).toBeVisible();

      await expect(p.getByRole("link", { name: /Fuites fournisseurs/ })).toHaveCount(0);
      const compteurs = await apiGet(p.request, "/accueil/compteurs");
      expect(compteurs).not.toHaveProperty("fuites_a_valider");

      const repApi = await p.request.get("/api/fuites-fournisseurs/propositions");
      expect(repApi.status()).toBe(404);

      await p.goto("/fuites-fournisseurs");
      await expect(p.getByRole("heading", { level: 1, name: "Fuites fournisseurs" })).toHaveCount(0);
    } finally {
      await contexte.close();
    }
  }
});

test("Fuites fournisseurs : propositions, fournisseurs, reglages, ticket et captures", async ({ page }) => {
  await simulerFuites(page);
  await page.goto("/fuites-fournisseurs");

  await expect(page.getByRole("heading", { level: 1, name: "Fuites fournisseurs" })).toBeVisible();
  await expect(page.getByText("Alerte de panne sur la source.")).toBeVisible();
  await expect(page.getByText("la source n'a pas répondu dans le délai imparti")).toBeVisible();
  await expect(page.getByText("Des entrées ont pu être manquées.")).toBeVisible();
  await expect(page.getByText("2 entrées illisibles ignorées")).toBeVisible();

  const sourceLink = page.getByRole("link", { name: "Flux public FrenchBreaches" });
  await expect(sourceLink).toHaveAttribute("rel", "noopener noreferrer");

  const liste = page.getByRole("list", { name: "Propositions" }).getByRole("listitem");
  await expect(liste).toHaveCount(2);
  await expect(liste.first()).toContainText("Revendication, non confirmée (crédible)");
  await expect(liste.first()).toContainText("<script>alert(1)</script>");
  await expect(liste.nth(1)).toContainText("Confirmée");

  // Capture theme Nuit
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "dark"));
  await page.screenshot({ path: cheminCapture("fuites-nuit.png"), fullPage: true });

  // Theme Clair
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"));
  await page.screenshot({ path: cheminCapture("fuites-clair.png"), fullPage: true });

  // Telephone 360px
  await page.setViewportSize({ width: 360, height: 800 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
  await page.screenshot({ path: cheminCapture("fuites-telephone.png"), fullPage: true });

  await page.setViewportSize({ width: 1280, height: 800 });
  await page.evaluate(() => document.documentElement.removeAttribute("data-theme"));

  // Actions propositions : ecarter, retablir, creer un ticket
  await liste.first().getByRole("button", { name: "Écarter" }).click();
  await expect(page.getByText("Proposition écartée.")).toBeVisible();
  await expect(liste).toHaveCount(1);

  await liste.first().getByRole("button", { name: "Créer un ticket" }).click();
  const dialog = page.getByRole("dialog", { name: "Créer un ticket depuis cette proposition" });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByLabel("Titre du ticket")).toHaveValue(/^Fuite fournisseur - /);
  await expect(dialog.getByLabel("Criticité initiale")).toHaveValue("haute");
  await expect(dialog).toContainText("Contacter le fournisseur");
  await expect(dialog).toContainText("Savoir si nos données sont touchées");
  await expect(dialog).toContainText("Renouveler les mots de passe et accès");
  await expect(dialog).toContainText("Prévenir les équipes du risque de hameçonnage");
  await expect(dialog).toContainText("Saisir le DPO");
  await dialog.evaluate((el) => Promise.all(el.getAnimations().map((a) => a.finished)));

  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "dark"));
  await page.screenshot({ path: cheminCapture("fuites-panneau-ticket-nuit.png"), fullPage: true });
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"));
  await page.screenshot({ path: cheminCapture("fuites-panneau-ticket-clair.png"), fullPage: true });
  await page.setViewportSize({ width: 360, height: 800 });
  await page.screenshot({ path: cheminCapture("fuites-panneau-ticket-telephone.png"), fullPage: true });
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.evaluate(() => document.documentElement.removeAttribute("data-theme"));

  await dialog.getByRole("button", { name: "Créer le ticket" }).click();
  await expect(page.getByText("Ticket créé.")).toBeVisible();

  // Onglet Fournisseurs suivis (navigation clavier depuis tablist)
  const tabProps = page.getByRole("tab", { name: "Propositions" });
  await tabProps.focus();
  await tabProps.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Fournisseurs suivis" })).toHaveAttribute("aria-selected", "true");

  await page.getByLabel("Nom du fournisseur ou produit").fill("OVH");
  await expect(page.getByText("Nom ou alias très court (3 caractères ou moins)")).toBeVisible();
  await page.getByRole("button", { name: "Ajouter à la liste" }).click();
  await expect(page.getByText("Fournisseur « OVH » ajouté.")).toBeVisible();
  await expect(page.getByText("200 suggestions affichées ; 35 autres ne sont pas montrées.")).toBeVisible();

  // Onglet Reglages
  await page.getByRole("tab", { name: "Réglages" }).click();
  await page.getByLabel("Activer la veille FrenchBreaches").check();
  await page.getByRole("button", { name: "Enregistrer les réglages" }).click();
  await expect(page.getByText("Réglages enregistrés.")).toBeVisible();

  // Cases a cocher sur la fiche ticket (si liste presente, dont code inconnu)
  await page.goto("/tickets/1");
  const zoneActions = page.getByRole("region", { name: "Actions de vérification (fuite fournisseur)" });
  await expect(zoneActions).toBeVisible();
  await expect(zoneActions).toContainText("Contacter le fournisseur");
  await expect(zoneActions).toContainText("action_inconnue_future");
  await zoneActions.getByLabel("Contacter le fournisseur").click();
  await expect(zoneActions.getByLabel("Contacter le fournisseur")).toBeChecked();
  await page.screenshot({ path: cheminCapture("fuites-ticket-cases.png"), fullPage: true });

  // Ticket clos : cases visibles mais desactivees avec phrase explicative
  await page.goto("/tickets/2");
  const zoneClos = page.getByRole("region", { name: "Actions de vérification (fuite fournisseur)" });
  await expect(zoneClos).toBeVisible();
  await expect(zoneClos).toContainText("Ticket clos ou annulé : les cases ne peuvent plus être modifiées.");
  await expect(zoneClos.getByLabel("Contacter le fournisseur")).toBeDisabled();
});

test("Fuites fournisseurs : etats vide et erreur + captures", async ({ page }) => {
  await simulerFuites(page, { vide: true });
  await page.goto("/fuites-fournisseurs");
  await expect(page.getByText("Aucune proposition dans cette vue.")).toBeVisible();

  await page.unrouteAll({ behavior: "wait" });
  await simulerFuites(page, { erreur: true });
  await page.goto("/fuites-fournisseurs");
  await expect(page.getByRole("button", { name: "Réessayer" })).toBeVisible();
  await page.screenshot({ path: cheminCapture("fuites-erreur.png"), fullPage: true });
});

test("Fuites fournisseurs : entites en echec dans le panneau ticket + reference Feuille", async ({ page }) => {
  await simulerFuites(page);
  let entitesEnEchec = true;
  await page.route("**/api/entites", async (route) => {
    if (entitesEnEchec) {
      await route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "Erreur entites" }) });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([{ id: 7, nom: "Entite Reprise ZZ-TEST" }]),
    });
  });

  await page.goto("/fuites-fournisseurs");
  await page.getByRole("list", { name: "Propositions" }).getByRole("listitem").first().getByRole("button", { name: "Créer un ticket" }).click();
  const dialog = page.getByRole("dialog", { name: "Créer un ticket depuis cette proposition" });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText("Liste des entités indisponible (création possible pour le groupe).")).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Créer le ticket" })).toBeEnabled();

  entitesEnEchec = false;
  await dialog.getByRole("button", { name: "Réessayer" }).click();
  await expect(dialog.getByLabel("Entité concernée").getByRole("option", { name: "Entite Reprise ZZ-TEST" })).toBeAttached();
  await dialog.getByRole("button", { name: "Annuler" }).click();
});
