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

// Confier la conversation a un assistant depuis "A valider" (issue #486, option A) : choix, code affiche une seule fois, copie,
// masquage, temps restant, "Mettre fin". Donnees fictives (assistants "Assistant fictif ... PASSAGE"). Le code de delegation
// n'est jamais ecrit dans un message de test : il n'est lu que pour verifier qu'il n'apparait nulle part ailleurs.
import { expect, test } from "@playwright/test";
import { PASSAGE, apiGet, apiPost } from "../lib/session.js";

const MENU = (page) => page.getByRole("navigation", { name: "Navigation principale" });
const BLOC = (page) => page.getByRole("region", { name: "Votre assistant" });
// Le libelle suit les fins recentes lues du serveur (#546) : "Confier de nouveau" des qu'une delegation a pris fin il y a moins de
// 10 minutes, "Confier à un assistant" sinon. Un test qui n'a pas la main sur ces fins ne doit pas dependre de la lecture en cours.
const BOUTON_CONFIER = /^Confier (à un assistant|de nouveau)$/;
const CHAMP_CODE = (page) => page.getByLabel("Code de délégation (à coller dans votre assistant)");

async function creerAssistant(page, nom, roles = ["informatique"]) {
  return apiPost(page.request, "/integrations/tokens", {
    nom, source: "e2e-delegation", droits: ["users_lecture", "referentiels_lecture"], portee_globale: true, mode_strict: true,
    jours: 1, usage: "assistant", roles_delegants: roles,
  });
}

async function confier(page, nom) {
  await BLOC(page).getByRole("button", { name: BOUTON_CONFIER }).click();
  await page.getByRole("radio", { name: nom }).check();
  await page.getByRole("button", { name: "Générer le code" }).click();
}

async function delegationsDe(page, nom) {
  return (await apiGet(page.request, "/delegations")).filter((d) => d.assistant.nom === nom);
}

test("Entrée du menu : visible dès qu'un assistant est disponible, cachée sinon", async ({ page }) => {
  const cas = async (compteur) => {
    await page.route(/\/api\/confirmations\/compteur$/, (route) => route.fulfill({ json: compteur }));
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  };
  await cas({ en_attente: 0, delegations_actives: 0, assistants_disponibles: 1 });
  const lien = MENU(page).getByRole("link", { name: /À valider/ });
  await expect(lien).toBeVisible();
  await expect(lien.locator(".k-nb-menu")).toHaveCount(0);   // pas de badge tant qu'il n'y a rien à valider
  await page.unroute(/\/api\/confirmations\/compteur$/);
  await cas({ en_attente: 0, delegations_actives: 0, assistants_disponibles: 0 });
  await expect(MENU(page).getByRole("link", { name: /À valider/ })).toHaveCount(0);
});

test("Aucun assistant disponible : message sans bouton Confier", async ({ page }) => {
  await page.route(/\/api\/delegations\/assistants$/, (route) => route.fulfill({ json: [] }));
  await page.route(/\/api\/delegations$/, (route) => route.fulfill({ json: [] }));
  await page.goto("/a-valider");
  await expect(BLOC(page).getByText("Aucun assistant n'est disponible pour votre profil.")).toBeVisible();
  await expect(BLOC(page).getByRole("button", { name: /Confier/ })).toHaveCount(0);
});

test("Parcours complet : code affiché une fois, copié, masqué, temps restant, mettre fin", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const nom = `Assistant fictif parcours ${PASSAGE}`;
  await creerAssistant(page, nom);
  const requetes = [];
  const messages = [];
  page.on("request", (r) => requetes.push(r.url()));
  page.on("console", (m) => messages.push(m.text()));

  await page.goto("/a-valider");
  await expect(BLOC(page).getByRole("button", { name: "Confier à un assistant" })).toBeVisible();
  await confier(page, nom);

  // Critère 6 : code affiché, focus sur le champ, avertissement visible, heure de fin indiquée.
  const champ = CHAMP_CODE(page);
  await expect(champ).toBeFocused();
  await expect(champ).toHaveAttribute("readonly", "");
  const code = await champ.inputValue();
  expect(code.startsWith("kdg_")).toBe(true);
  await expect(page.getByText("Ne partagez pas votre écran et ne le photographiez pas.")).toBeVisible();
  await expect(BLOC(page)).toContainText(/Le code expire avec la délégation, à \d\d:\d\d/);

  // Critère 8 : copie au clavier, message de statut.
  await BLOC(page).getByRole("button", { name: "Copier le code" }).focus();
  await page.keyboard.press("Enter");
  await expect(BLOC(page).getByRole("status").filter({ hasText: "Code copié" }).first()).toBeAttached();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(code);

  // Critère 7 : aucune trace du code hors du champ (adresse, stockage, historique, requêtes, console, DOM hors champ).
  const traces = await page.evaluate(() => JSON.stringify([location.href, Object.entries(localStorage), Object.entries(sessionStorage),
    document.cookie, history.state, document.referrer]));
  expect(traces.includes(code)).toBe(false);
  expect(requetes.some((u) => u.includes(code))).toBe(false);
  expect(messages.some((m) => m.includes(code))).toBe(false);

  // Masquer : le code disparaît de la page, le focus va sur « Code masqué », la délégation reste active.
  await BLOC(page).getByRole("button", { name: "Masquer le code" }).click();
  await expect(page.getByRole("heading", { name: "Code masqué" })).toBeFocused();
  expect((await page.content()).includes(code)).toBe(false);
  const active = BLOC(page).getByRole("article", { name: new RegExp(nom) });
  await expect(active).toContainText("Délégation active");
  await expect(active.getByRole("timer")).toContainText(/\d+ min \d\d s|\d+ s/);

  // Critère 12 : au rechargement, la délégation est relue côté serveur, le code ne revient jamais.
  await page.reload();
  await expect(BLOC(page).getByRole("article", { name: new RegExp(nom) })).toBeVisible();
  await expect(CHAMP_CODE(page)).toHaveCount(0);
  expect((await page.content()).includes(code)).toBe(false);
  expect((await delegationsDe(page, nom)).length).toBe(1);

  // Critère 14 : « Garder » ne change rien et rend le focus à « Mettre fin » ; « Oui, mettre fin » termine.
  const article = BLOC(page).getByRole("article", { name: new RegExp(nom) });
  await article.getByRole("button", { name: "Mettre fin" }).click();
  await expect(page.getByRole("button", { name: "Oui, mettre fin" })).toBeFocused();
  await page.getByRole("button", { name: "Garder la délégation" }).click();
  await expect(article.getByRole("button", { name: "Mettre fin" })).toBeFocused();
  expect((await delegationsDe(page, nom)).length).toBe(1);
  await article.getByRole("button", { name: "Mettre fin" }).click();
  await page.getByRole("button", { name: "Oui, mettre fin" }).click();
  await expect(page.getByRole("heading", { name: "La délégation a pris fin" })).toBeFocused();
  await expect(BLOC(page)).toContainText(`Vous avez mis fin à la délégation de « ${nom} »`);
  expect((await delegationsDe(page, nom)).length).toBe(0);
  expect(requetes.some((u) => u.includes(code))).toBe(false);

  // Critère 16 (#546) : un rechargement montre la même fin, lue du serveur (motif, jamais le code).
  await page.reload();
  await expect(BLOC(page)).toContainText(`Vous avez mis fin à la délégation de « ${nom} »`);
  await expect(BLOC(page).getByRole("button", { name: "Confier de nouveau" })).toBeVisible();
  const fins = (await apiGet(page.request, "/delegations/terminees")).filter((f) => f.assistant.nom === nom);
  expect(fins.map((f) => f.motif)).toEqual(["terminee"]);
  expect(JSON.stringify(fins).includes(code)).toBe(false);
});

test("Délégation coupée par Kikan : un rechargement redit « a été coupée », et une nouvelle délégation efface le message", async ({ page }) => {
  const nom = `Assistant fictif coupé ${PASSAGE}`;
  const autre = `Assistant fictif autre ${PASSAGE}`;
  const jeton = await creerAssistant(page, nom);
  await creerAssistant(page, autre);
  await page.goto("/a-valider");
  await confier(page, nom);
  await expect(CHAMP_CODE(page)).toBeVisible();
  await apiPost(page.request, `/integrations/tokens/${jeton.id}/revoquer`, {});
  expect((await apiGet(page.request, "/delegations/terminees")).map((f) => [f.assistant.nom, f.motif])).toContainEqual([nom, "coupee"]);

  await page.reload();
  await expect(BLOC(page).getByText(`La délégation de « ${nom} » a été coupée.`)).toBeVisible();
  await expect(CHAMP_CODE(page)).toHaveCount(0);

  await confier(page, autre);
  await expect(CHAMP_CODE(page)).toBeVisible();
  await expect(BLOC(page).getByText(`La délégation de « ${nom} » a été coupée.`)).toHaveCount(0);
});

test("Copie refusée : le code est sélectionné et un message invite à faire Ctrl+C", async ({ page }) => {
  const nom = `Assistant fictif copie ${PASSAGE}`;
  await creerAssistant(page, nom);
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "clipboard", { value: { writeText: () => Promise.reject(new Error("refus")) }, configurable: true });
  });
  await page.goto("/a-valider");
  await confier(page, nom);
  await BLOC(page).getByRole("button", { name: "Copier le code" }).click();
  await expect(BLOC(page).getByRole("status").filter({ hasText: "faites Ctrl+C" }).first()).toBeAttached();
  await expect(CHAMP_CODE(page)).toBeFocused();
  const selection = await page.evaluate(() => {
    const champ = document.getElementById("deleg-code");
    return champ.value.slice(champ.selectionStart, champ.selectionEnd) === champ.value;
  });
  expect(selection).toBe(true);
});

test("Changer de page efface le code : il ne revient pas en revenant sur À valider", async ({ page }) => {
  const nom = `Assistant fictif page ${PASSAGE}`;
  await creerAssistant(page, nom);
  await page.goto("/a-valider");
  await confier(page, nom);
  const code = await CHAMP_CODE(page).inputValue();
  await MENU(page).getByRole("link", { name: "Aujourd'hui" }).click();
  await expect(page.getByRole("heading", { level: 1 })).not.toHaveText("À valider");
  await MENU(page).getByRole("link", { name: /À valider/ }).click();
  await expect(BLOC(page).getByRole("article", { name: new RegExp(nom) })).toBeVisible();   // la délégation reste active, relue du serveur
  await expect(CHAMP_CODE(page)).toHaveCount(0);
  expect((await page.content()).includes(code)).toBe(false);
  await page.goBack();
  await page.goForward();
  expect((await page.content()).includes(code)).toBe(false);
});

test("Assistant révoqué entre la liste et le clic : message vague, aucun code", async ({ page }) => {
  const nom = `Assistant fictif révoqué ${PASSAGE}`;
  const jeton = await creerAssistant(page, nom);
  await page.goto("/a-valider");
  await BLOC(page).getByRole("button", { name: BOUTON_CONFIER }).click();
  await page.getByRole("radio", { name: nom }).check();
  await apiPost(page.request, `/integrations/tokens/${jeton.id}/revoquer`, {});
  await page.getByRole("button", { name: "Générer le code" }).click();
  const alerte = page.getByRole("alert").filter({ hasText: "Cet assistant n'est pas disponible." });
  await expect(alerte).toBeVisible();
  await expect(CHAMP_CODE(page)).toHaveCount(0);
  await expect(page.getByRole("radio", { name: nom })).toHaveCount(0);   // la liste est relue : le jeton n'y figure plus
});

test("Nouvelle délégation du même assistant : l'ancien code ne marche plus, une seule délégation affichée", async ({ page, playwright }) => {
  const nom = `Assistant fictif double ${PASSAGE}`;
  const jeton = await creerAssistant(page, nom);
  await page.goto("/a-valider");
  await confier(page, nom);
  const ancien = await CHAMP_CODE(page).inputValue();
  await BLOC(page).getByRole("button", { name: "Masquer le code" }).click();
  await confier(page, nom);
  const nouveau = await CHAMP_CODE(page).inputValue();
  expect(nouveau).not.toBe(ancien);
  const externe = await playwright.request.newContext({ baseURL: test.info().project.use.baseURL, ignoreHTTPSErrors: true });
  try {
    const vers = (delegation) => externe.get("/api/v1/me", { headers: { Authorization: `Bearer ${jeton.jeton}`, "X-Kikan-Delegation": delegation } });
    expect((await vers(ancien)).status(), "ancien code").toBe(401);
    expect((await vers(nouveau)).status(), "nouveau code").toBe(200);
  } finally {
    await externe.dispose();
  }
  await BLOC(page).getByRole("button", { name: "Masquer le code" }).click();
  await expect(BLOC(page).getByRole("article", { name: new RegExp(nom) })).toHaveCount(1);
  expect((await delegationsDe(page, nom)).length).toBe(1);
});

// Délégation simulée (réponses d'API remplacées, horloge de la page pilotée) : annonces aux seuils et fin sans action.
const DEBUT = new Date("2026-12-11T10:00:00Z");
const delegationSimulee = (finEnSecondes) => ({
  id: 9001, assistant: { id: 77, nom: "Assistant fictif horloge" }, expire_le: new Date(DEBUT.getTime() + finEnSecondes * 1000).toISOString().slice(0, 19),
});

async function simulerHorloge(page, etat) {
  await page.clock.install({ time: DEBUT });
  await page.route(/\/api\/delegations\/assistants$/, (route) => route.fulfill({ json: [{ id: 77, nom: "Assistant fictif horloge" }] }));
  await page.route(/\/api\/delegations$/, (route) => route.fulfill({ json: etat.fini ? [] : [delegationSimulee(etat.fin)] }));
  await page.goto("/a-valider");
  await expect(BLOC(page).getByRole("article", { name: /Assistant fictif horloge/ })).toBeVisible();
  await page.clock.pauseAt(new Date(DEBUT.getTime() + 5000));
}

test("Compte à rebours : annonces à 10, 5 et 1 minute seulement, puis fin sans action de la personne", async ({ page }) => {
  const etat = { fin: 1800, fini: false };
  await simulerHorloge(page, etat);
  await page.evaluate(() => {
    window.__annonces = [];
    new MutationObserver(() => window.__annonces.push(document.getElementById("deleg-annonce").textContent))
      .observe(document.getElementById("deleg-annonce"), { childList: true, characterData: true, subtree: true });
  });
  const annonces = () => page.evaluate(() => window.__annonces.filter((t) => t));
  const article = BLOC(page).getByRole("article", { name: /Assistant fictif horloge/ });

  await page.clock.runFor(1190_000);   // 605 s restantes : aucun seuil franchi
  expect(await annonces()).toEqual([]);
  await expect(article.getByText("Moins de 5 minutes.")).toHaveCount(0);
  await page.clock.runFor(10_000);     // 595 s
  await expect.poll(annonces).toEqual(["Il reste 10 minutes avant la fin de la délégation de Assistant fictif horloge."]);
  await page.clock.runFor(290_000);    // 305 s
  await expect(article.getByText("Moins de 5 minutes.")).toHaveCount(0);
  await page.clock.runFor(10_000);     // 295 s
  await expect(article.getByText("Moins de 5 minutes.")).toBeVisible();
  await expect.poll(async () => (await annonces()).length).toBe(2);
  await page.clock.runFor(240_000);    // 55 s
  await expect.poll(async () => (await annonces()).length).toBe(3);
  expect((await annonces())[2]).toContain("Il reste 1 minute");

  await page.clock.runFor(54_000);     // 1 s restante
  etat.fini = true;                    // le serveur ne la liste plus : heure de fin atteinte
  await page.clock.runFor(3_000);
  await expect(BLOC(page).getByText("La délégation de « Assistant fictif horloge » a pris fin.")).toBeVisible();
  expect(await annonces()).toHaveLength(3);   // trois annonces en tout, pas une par seconde
});

test("Délégation coupée par Kikan avant son heure de fin : message dédié, sans motif détaillé", async ({ page }) => {
  const etat = { fin: 1200, fini: false };
  await simulerHorloge(page, etat);
  etat.fini = true;                    // déconnexion, mot de passe changé, compte désactivé ou jeton révoqué
  await page.clock.runFor(20_000);
  await expect(BLOC(page).getByText("La délégation de « Assistant fictif horloge » a été coupée.")).toBeVisible();
  await expect(BLOC(page)).toContainText("Rien n'a été écrit sans votre clic.");
  await expect(BLOC(page).getByRole("button", { name: "Confier de nouveau" })).toBeVisible();
});
