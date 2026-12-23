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

// Proposition de l'IA locale (lot 16b) : l'IA est simulee par le jeton qui a cree le ticket, comme le flux du mail.
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { apiPost, PASSAGE } from "../lib/session.js";

const NOUVEAU = `DEMO ${PASSAGE} : <b>écran figé</b> <img src=x onerror="alert(1)">`;
let jeton;

test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage();
  await page.goto("/");
  ({ jeton } = await apiPost(page.request, "/integrations/tokens", {
    nom: `DEMO flux IA ${PASSAGE}`, source: `demo-ia-${PASSAGE.toLowerCase()}`, droits: ["tickets_creation", "tickets_proposition"],
    duree_jours: 2, mode_strict: true, usage: "outil", portee_globale: true,
  }));
  await page.close();
});

async function envoyer(request, chemin, data) {
  const reponse = await request.put(`/api/v1${chemin}`, { data, headers: { Authorization: `Bearer ${jeton}` } });
  expect(reponse.ok(), `${chemin} : ${reponse.status()} ${await reponse.text()}`).toBeTruthy();
  return reponse.json();
}

async function ticketDuMail(request, cle, proposition) {
  const titre = `DEMO ${PASSAGE} ${cle} ca marche plus`;
  const ticket = await envoyer(request, `/tickets/demo-ia-${PASSAGE}-${cle}`, {
    nature_code: "autre", titre, description: "Donnée fictive de test.", canal: "email",
  });
  await envoyer(request, `/tickets/${ticket.reference}/proposition`, proposition);
  return { ...ticket, titre };
}

async function sansViolation(page) {
  const resultats = await new AxeBuilder({ page }).include(".k-proposition-zone").analyze();
  expect(resultats.violations.map((v) => `${v.id} : ${v.nodes.map((n) => n.target).join(" ; ")}`)).toEqual([]);
}

const PROPOSITION = { nature_code: "incident_logiciel", criticite: "haute", titre: NOUVEAU };

test("Proposition de l'IA : un champ décoché, appliquer, rétablir l'ancien titre", async ({ page }) => {
  const ticket = await ticketDuMail(page.request, "appliquer", PROPOSITION);
  await page.goto(`/tickets/${ticket.id}`);
  const carte = page.getByRole("region", { name: "Proposition de l'IA locale, à vérifier" });
  await expect(carte).toBeVisible();
  await expect(carte.getByRole("checkbox")).toHaveCount(3);
  await expect(carte.getByText(NOUVEAU)).toBeVisible();  // du texte, jamais du balisage
  await expect(carte.locator("b, img")).toHaveCount(0);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("ca marche plus");
  await sansViolation(page);

  await carte.getByRole("checkbox", { name: /Criticité/ }).uncheck();
  await carte.getByRole("button", { name: "Appliquer" }).click();
  const faite = page.getByRole("region", { name: "Proposition de l'IA locale : appliquée" });
  await expect(faite).toContainText("Champs concernés : nature, titre.");
  await expect(faite.getByRole("heading")).toBeFocused();
  await expect(page.getByRole("status").filter({ hasText: "Proposition appliquée." })).toHaveCount(1);
  await expect(page.getByRole("heading", { level: 1 })).toContainText(NOUVEAU);
  await expect(faite).toContainText(`Ancien titre : « ${ticket.titre} »`);
  await expect(page.locator("main.main").locator("h1 b, h1 img")).toHaveCount(0);
  await sansViolation(page);

  await faite.getByRole("button", { name: "Rétablir l'ancien titre" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(ticket.titre);
  await expect(faite.getByRole("heading")).toBeFocused();
  await expect(faite.getByRole("button", { name: "Rétablir l'ancien titre" })).toHaveCount(0);
});

test("Proposition de l'IA : ticket changé entre-temps, puis écartée au clavier", async ({ page }) => {
  const ticket = await ticketDuMail(page.request, "conflit", PROPOSITION);
  await page.goto(`/tickets/${ticket.id}`);
  const carte = page.getByRole("region", { name: "Proposition de l'IA locale, à vérifier" });
  await expect(carte).toBeVisible();
  // Une autre personne change la criticité après l'affichage.
  const autre = await page.request.put(`/api/tickets/${ticket.id}`, {
    data: { criticite: "critique" }, headers: { "X-Kikan-Request": "1" },
  });
  expect(autre.ok()).toBeTruthy();
  await carte.getByRole("button", { name: "Appliquer" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Le ticket a changé entre-temps" })).toBeVisible();
  await expect(carte).toContainText("Critique");
  await sansViolation(page);

  await carte.getByRole("button", { name: "Écarter" }).focus();
  await page.keyboard.press("Enter");
  const ecartee = page.getByText(/Proposition de l'IA locale écartée par /);
  await expect(ecartee).toBeFocused();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(ticket.titre);
});

test("Proposition de l'IA : nature de sécurité et IA sans réponse, à 360 px sans défilement latéral", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  const securite = await ticketDuMail(page.request, "securite", { nature_code: "message_suspect", criticite: "haute" });
  await page.goto(`/tickets/${securite.id}`);
  const carte = page.getByRole("region", { name: "Proposition de l'IA locale, à vérifier" });
  await expect(carte.getByRole("heading")).toBeInViewport();
  await expect(carte).toContainText("L'IA pense à un signalement de sécurité : Message suspect.");
  await expect(carte.getByRole("checkbox")).toHaveCount(1);
  await sansViolation(page);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  await carte.getByRole("button", { name: "Aller au bloc Sécurité" }).click();
  await expect(page.getByRole("heading", { name: "Sécurité et dossier d'investigation", exact: true })).toBeFocused();

  const muette = await ticketDuMail(page.request, "muette", { indisponible: true });
  await page.goto(`/tickets/${muette.id}`);
  await expect(page.getByText("L'IA locale n'a pas répondu pour ce mail. Qualifiez le ticket comme d'habitude.")).toBeVisible();
  await sansViolation(page);
});

test("Proposition de l'IA : réponse perdue après l'enregistrement, le message n'affirme pas que rien n'a été fait", async ({ page }) => {
  const ticket = await ticketDuMail(page.request, "perdue", PROPOSITION);
  await page.goto(`/tickets/${ticket.id}`);
  // Le serveur applique, puis la passerelle perd la réponse.
  await page.route(/\/api\/tickets\/\d+\/proposition\/appliquer$/, async (route) => {
    expect((await route.fetch()).ok()).toBeTruthy();
    await route.fulfill({ status: 502, json: { detail: "Passerelle en erreur." } });
  });
  await page.getByRole("region", { name: "Proposition de l'IA locale, à vérifier" }).getByRole("button", { name: "Appliquer" }).click();
  await expect(page.getByRole("region", { name: "Proposition de l'IA locale : appliquée" })).toBeVisible();
  const refus = page.getByRole("alert").filter({ hasText: "Passerelle en erreur" });
  await expect(refus).toHaveText("Passerelle en erreur. Vérifiez le ticket avant de recommencer.");
});
