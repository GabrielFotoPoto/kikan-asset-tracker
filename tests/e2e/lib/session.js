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

// Session et appels d'API communs aux tests navigateur. Les identifiants viennent de l'environnement (secrets jetables
// generes par run_e2e.sh) et ne sont jamais ecrits dans les fichiers ni dans les messages des tests.
import { expect } from "@playwright/test";

const sortie = process.env.KIKAN_E2E_SORTIE || "sortie";
export const SESSION_ADMIN = `${sortie}/.auth/admin.json`;
export const SESSION_DEMANDEUR = `${sortie}/.auth/demandeur.json`;  // portail salarie (audit d'accessibilite)

export function identifiantsAdmin() {
  const username = process.env.KIKAN_E2E_USER || "admin";
  const password = process.env.KIKAN_E2E_PASSWORD;
  if (!password) throw new Error("KIKAN_E2E_PASSWORD absent : lancer les tests par tests/e2e/run_e2e.sh");
  return { username, password };
}

// Suffixe propre a un passage : les donnees creees par les tests ne se melangent pas d'un passage a l'autre.
export const PASSAGE = Date.now().toString(36).slice(-5).toUpperCase();

export async function seConnecter(page, { username, password }) {
  await page.goto("/");
  await page.getByLabel("Identifiant").fill(username);
  await page.getByLabel("Mot de passe").fill(password);
  await page.getByRole("button", { name: "Se connecter" }).click();
}

// Ouvre `chemin` et rend le corps JSON de la premiere reponse GET /api/...`finDeChemin` emise par le NOUVEL ecran.
// Pourquoi passer d'abord par about:blank : l'ecran precedent peut avoir une lecture du meme chemin encore en vol (le
// tableau de bord lit /users, le menu lit /stats sur chaque ecran). Attrapee a sa place, son corps n'est plus lisible
// apres la navigation (Protocol error, Network.getResponseBody). Quitter l'ecran annule ses requetes avant d'ecouter.
export async function ouvrirEtLire(page, chemin, finDeChemin) {
  await page.goto("about:blank");
  const reponse = page.waitForResponse((r) => {
    const p = new URL(r.url()).pathname;
    return p.startsWith("/api/") && p.endsWith(finDeChemin) && r.request().method() === "GET";
  });
  await page.goto(chemin);
  const r = await reponse;
  expect(r.status(), `GET ${finDeChemin}`).toBe(200);
  return r.json();
}

// Appels de preparation par l'API (memes cookies que la page, en-tete anti-CSRF exige par Kikan pour toute ecriture).
const ENTETES = { "X-Kikan-Request": "1" };

export async function apiGet(request, chemin) {
  const r = await request.get(`/api${chemin}`, { headers: ENTETES });
  expect(r.ok(), `GET ${chemin} -> ${r.status()}`).toBeTruthy();
  return r.json();
}

// Une trace passee par la file d'attente arrive au journal environ une seconde plus tard : a attendre avant de le lire.
export async function attendreFileVide(request) {
  await expect.poll(async () => (await apiGet(request, "/audit/integrite")).attente.en_attente,
    { message: "file d'attente du journal versee", timeout: 30_000 }).toBe(0);
}

export async function apiPost(request, chemin, data) {
  const r = await request.post(`/api${chemin}`, { headers: ENTETES, data });
  expect(r.ok(), `POST ${chemin} -> ${r.status()}`).toBeTruthy();
  return r.status() === 204 ? null : r.json();
}

export async function apiPut(request, chemin, data) {
  const r = await request.put(`/api${chemin}`, { headers: ENTETES, data });
  expect(r.ok(), `PUT ${chemin} -> ${r.status()}`).toBeTruthy();
  return r.json();
}

export async function apiDelete(request, chemin) {
  return request.delete(`/api${chemin}`, { headers: ENTETES });
}
