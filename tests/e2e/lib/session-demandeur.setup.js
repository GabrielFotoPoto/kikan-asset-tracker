/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 * Licence GPLv3 (voir LICENSE).
 */

// Session d'un salarie du portail (role demandeur) pour l'audit d'accessibilite : compte cree par l'API sur un salarie
// actif du jeu de demonstration fictif, mot de passe provisoire remplace par un mot de passe aleatoire jetable. Aucun
// secret n'est affiche ni ecrit ailleurs que dans le fichier de session de la pile de test (detruite a la fin).
import { randomBytes } from "node:crypto";
import { expect, test } from "@playwright/test";
import { SESSION_ADMIN, SESSION_DEMANDEUR, apiGet } from "./session.js";

const ENTETES = { "X-Kikan-Request": "1" };

test("ouvrir la session d'un salarie du portail", async ({ browser }) => {
  const { baseURL } = test.info().project.use;
  const admin = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: SESSION_ADMIN });
  // Le salarie qui a ouvert des tickets d'abord : les captures du portail montrent alors une liste remplie.
  const { items: tickets } = await apiGet(admin.request, "/tickets");
  const avecTickets = new Set(tickets.map((t) => t.user_id));
  const salaries = (await apiGet(admin.request, "/users"))
    .filter((u) => u.statut === "actif" && (u.email || u.matricule))
    .sort((a, b) => avecTickets.has(b.id) - avecTickets.has(a.id));
  let compte = null;
  for (const u of salaries) {
    const r = await admin.request.post(`/api/users/${u.id}/compte-demandeur`, { headers: ENTETES, data: { mode: "mot_de_passe" } });
    if (r.status() === 201) { compte = await r.json(); break; }
  }
  await admin.close();
  expect(compte?.mot_de_passe_provisoire, "compte de portail cree sur le jeu fictif").toBeTruthy();

  const salarie = await browser.newContext({ baseURL, ignoreHTTPSErrors: true });
  const connexion = await salarie.request.post("/api/auth/login", {
    headers: ENTETES, data: { username: compte.username, password: compte.mot_de_passe_provisoire } });
  expect(connexion.status(), "connexion du salarie").toBe(200);
  const nouveau = `E2e-${randomBytes(12).toString("hex")}-Aa1`;
  const changement = await salarie.request.post("/api/auth/change-password", {
    headers: ENTETES, data: { old_password: compte.mot_de_passe_provisoire, new_password: nouveau } });
  expect(changement.status(), "mot de passe provisoire remplace").toBe(200);
  // L'interface n'interroge /auth/me que si l'indicateur non secret de session est pose (voir frontend/src/api.js).
  const page = await salarie.newPage();
  await page.goto("/");
  await page.evaluate(() => localStorage.setItem("kikan_session", "1"));
  await page.reload();
  await expect(page.getByRole("heading", { name: "Mes tickets" })).toBeVisible();
  await salarie.storageState({ path: SESSION_DEMANDEUR });
  await salarie.close();
});
