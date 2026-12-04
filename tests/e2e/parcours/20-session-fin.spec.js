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


// Avertissement avant la fin de session et prolongation sur clic (lot P5-e, RGAA 13.1.4) : boite `alertdialog` environ 2 minutes
// avant la fin, focus sur « Prolonger la session », Echap sans prolonger, saisie conservee, ancien jeton revoque, message
// « Session expiree » a l'echeance. Pourquoi des reponses simulees pour GET /api/auth/session : la duree reglee va de 30 min a
// 12 h, aucun test ne peut attendre 4 h. La page croit que la fin approche ; la prolongation, elle, est REELLE (POST sur la pile
// jetable) : le serveur emet un jeton neuf et revoque l'ancien. Aucun contournement n'existe dans le produit. Le plafond de
// 12 h et la revocation sont verifies cote serveur (backend/tests/test_session_prolongation.py, tests/security_check.py).
import { expect, test } from "@playwright/test";
import { identifiantsAdmin, seConnecter } from "../lib/session.js";

test.use({ storageState: { cookies: [], origins: [] } });  // connexion propre : la session partagee des autres parcours reste intacte

const ETAT = { plafond_restant_s: 40000, duree_s: 14400, avertir_avant_s: 120, peut_prolonger: true };

// Reponses successives de GET /api/auth/session ; au-dela de la liste, la vraie reponse du serveur.
async function simulerLectures(page, reponses) {
  let rang = 0;
  await page.route("**/api/auth/session", (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const reponse = reponses[rang++];
    if (!reponse) return route.continue();
    if (reponse.status) return route.fulfill({ status: reponse.status, json: { detail: "Session expirée" } });
    return route.fulfill({ json: { ...ETAT, ...reponse } });
  });
}

async function ouvrirMaterielEtSaisir(page, texte) {
  await seConnecter(page, identifiantsAdmin());
  await expect(page.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
  await page.getByRole("link", { name: "Matériel" }).first().click();
  const recherche = page.getByRole("searchbox", { name: "Rechercher" });
  await recherche.fill(texte);
  return recherche;
}

test("2 minutes avant la fin : boite annoncee, focus sur Prolonger, saisie conservee, prolongation reelle", async ({ page }) => {
  await simulerLectures(page, [{ restant_s: 128 }, { restant_s: 119 }]);
  const recherche = await ouvrirMaterielEtSaisir(page, "E2E-SESSION");
  const boite = page.getByRole("alertdialog", { name: "Votre session va se terminer" });
  await expect(boite).toBeVisible({ timeout: 20_000 });
  await expect(boite).toContainText("Sans action de votre part, vous serez déconnecté à");
  await expect(page.getByRole("button", { name: "Prolonger la session" })).toBeFocused();
  await expect(boite.getByRole("timer")).toContainText("Temps restant");

  const ancien = (await page.context().cookies()).find((c) => c.name === "kikan_session").value;
  const reponse = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/auth/session/prolonger");
  await page.getByRole("button", { name: "Prolonger la session" }).click();
  expect((await reponse).status()).toBe(200);
  await expect(boite).toBeHidden();
  await expect(recherche).toHaveValue("E2E-SESSION");  // la page n'a pas ete rechargee
  await expect(page.getByText(/Session prolongée jusqu'à \d\d:\d\d/)).toBeVisible();

  const neuf = (await page.context().cookies()).find((c) => c.name === "kikan_session").value;
  expect(neuf).not.toBe(ancien);
  expect((await page.request.get("/api/auth/me")).status()).toBe(200);
  const rejeu = await page.request.get("/api/auth/me", { headers: { Cookie: `kikan_session=${ancien}` } });
  expect(rejeu.status()).toBe(401);  // l'ancien jeton est revoque
});

test("Echap ferme la boite sans prolonger et rend le focus a la saisie", async ({ page }) => {
  await simulerLectures(page, [{ restant_s: 128 }, { restant_s: 119 }]);
  let prolongations = 0;
  page.on("request", (r) => { if (new URL(r.url()).pathname === "/api/auth/session/prolonger") prolongations += 1; });
  const recherche = await ouvrirMaterielEtSaisir(page, "E2E-ECHAP");
  const boite = page.getByRole("alertdialog", { name: "Votre session va se terminer" });
  await expect(boite).toBeVisible({ timeout: 20_000 });
  await page.keyboard.press("Escape");
  await expect(boite).toBeHidden();
  await expect(recherche).toBeFocused();
  await expect(recherche).toHaveValue("E2E-ECHAP");
  expect(prolongations).toBe(0);  // jamais de prolongation sans clic
});

test("plafond atteint : pas de bouton Prolonger, heure de fin annoncee, retour a la connexion avec « Session expirée »", async ({ page }) => {
  await simulerLectures(page, [{ restant_s: 4, peut_prolonger: false, plafond_restant_s: 4 }, { status: 401 }]);
  await seConnecter(page, identifiantsAdmin());
  const boite = page.getByRole("alertdialog", { name: "Votre session se termine bientôt" });
  await expect(boite).toBeVisible({ timeout: 20_000 });
  await expect(boite).toContainText(/Votre session se termine à \d\d:\d\d, enregistrez votre travail/);
  await expect(page.getByRole("button", { name: "Prolonger la session" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Fermer" })).toBeFocused();
  await expect(page.getByRole("button", { name: "Se connecter" })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("alert")).toHaveText("Session expirée, reconnectez-vous.");
});

test("deux onglets : la prolongation faite dans l'un referme la boite perimee de l'autre", async ({ page, context }) => {
  await simulerLectures(page, [{ restant_s: 128 }, { restant_s: 119 }]);
  await seConnecter(page, identifiantsAdmin());
  const boite = page.getByRole("alertdialog", { name: "Votre session va se terminer" });
  await expect(boite).toBeVisible({ timeout: 20_000 });

  const autre = await context.newPage();
  await autre.goto("/");
  await expect(autre.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
  await expect(autre.getByRole("alertdialog")).toHaveCount(0);  // l'autre onglet lit le vrai temps restant : rien a montrer
  const statut = await autre.evaluate(async () => {
    const r = await fetch("/api/auth/session/prolonger", { method: "POST", headers: { "X-Kikan-Request": "1" } });
    localStorage.setItem("kikan_session_prolongee", String(Date.now()));  // ce que fait le bouton de l'interface
    return r.status;
  });
  expect(statut).toBe(200);
  await expect(boite).toBeHidden({ timeout: 10_000 });
});

test("une confirmation d'assistant en attente est signalee dans l'avertissement (elle sera annulee)", async ({ page }) => {
  await simulerLectures(page, [{ restant_s: 119 }]);
  await page.route("**/api/confirmations/compteur", (route) => route.fulfill({ json: { en_attente: 1, a_valider: 1, total: 1 } }));
  await seConnecter(page, identifiantsAdmin());
  const boite = page.getByRole("alertdialog", { name: "Votre session va se terminer" });
  await expect(boite).toBeVisible({ timeout: 20_000 });
  await expect(boite).toContainText("Une demande de l'assistant attend votre confirmation");
});
