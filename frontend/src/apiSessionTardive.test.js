/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 * Licence GPLv3 (voir LICENSE).
 */

import { afterEach, beforeEach, test } from "node:test";
import assert from "node:assert/strict";
import { api, setSession } from "./api.js";

// Un 401 tardif sur l'ancien cookie (prolongation reussie dans un autre onglet) ne doit pas deconnecter : on relit la
// session avant de decider. Donnees fictives, aucun reseau (fetch simule).

const reponse = (status, corps = {}) => ({
  status, ok: status >= 200 && status < 300, headers: { get: () => "application/json", has: () => false },
  json: async () => corps, text: async () => JSON.stringify(corps),
});

let precedents, appels, evenements, stockage;

beforeEach(() => {
  precedents = { fetch: globalThis.fetch, window: globalThis.window, ls: Object.getOwnPropertyDescriptor(globalThis, "localStorage"),
    ss: Object.getOwnPropertyDescriptor(globalThis, "sessionStorage") };
  appels = [];
  evenements = [];
  stockage = new Map();
  const faux = { getItem: (k) => (stockage.has(k) ? stockage.get(k) : null), setItem: (k, v) => stockage.set(k, String(v)), removeItem: (k) => stockage.delete(k) };
  Object.defineProperty(globalThis, "localStorage", { configurable: true, writable: true, value: faux });
  Object.defineProperty(globalThis, "sessionStorage", { configurable: true, writable: true, value: faux });
  globalThis.window = { dispatchEvent: (e) => evenements.push(e.type) };
  setSession(true);
});

afterEach(() => {
  globalThis.fetch = precedents.fetch;
  globalThis.window = precedents.window;
  for (const [nom, d] of [["localStorage", precedents.ls], ["sessionStorage", precedents.ss]]) {
    if (d) Object.defineProperty(globalThis, nom, d); else delete globalThis[nom];
  }
});

const simuler = (scenario) => {
  globalThis.fetch = async (url, opts = {}) => {
    appels.push(`${opts.method || "GET"} ${url}`);
    return scenario(url, opts, appels.length);
  };
};

test("401 tardif mais session toujours ouverte (autre onglet) : la requete est rejouee, personne n'est deconnecte", async () => {
  simuler((url, _o, n) => {
    if (url === "/api/auth/session") return reponse(200, { restant_s: 14000 });
    return n === 1 ? reponse(401) : reponse(200, { ok: 1 });
  });
  assert.deepEqual(await api.get("/materiel"), { ok: 1 });
  assert.deepEqual(appels, ["GET /api/materiel", "GET /api/auth/session", "GET /api/materiel"]);
  assert.deepEqual(evenements, []);
  assert.equal(stockage.get("kikan_session"), "1");
});

test("prolongation dont la reponse n'est pas encore arrivee : le controle est refait une fois, personne n'est deconnecte", async () => {
  let cookieArrive = false;
  simuler((url) => {
    if (cookieArrive) return reponse(200, { ok: 1 });
    if (url === "/api/auth/session") setTimeout(() => { cookieArrive = true; }, 100);
    return reponse(401);
  });
  assert.deepEqual(await api.get("/materiel"), { ok: 1 });
  assert.deepEqual(appels, ["GET /api/materiel", "GET /api/auth/session", "GET /api/auth/session", "GET /api/materiel"]);
  assert.deepEqual(evenements, []);
  assert.equal(stockage.get("kikan_session"), "1");
});

test("401 et session reellement fermee : deconnexion comme avant, apres deux controles et pas un de plus", async () => {
  simuler((url) => reponse(401));
  await assert.rejects(api.get("/materiel"), (e) => e.status === 401);
  assert.deepEqual(appels, ["GET /api/materiel", "GET /api/auth/session", "GET /api/auth/session"]);
  assert.deepEqual(evenements, ["kikan-unauth"]);
  assert.equal(stockage.has("kikan_session"), false);
});

test("un second 401 apres le rejeu deconnecte (pas de boucle)", async () => {
  simuler((url) => (url === "/api/auth/session" ? reponse(200, {}) : reponse(401)));
  await assert.rejects(api.get("/materiel"), (e) => e.status === 401);
  assert.equal(appels.filter((a) => a === "GET /api/materiel").length, 2);
  assert.deepEqual(evenements, ["kikan-unauth"]);
});

test("la prolongation n'est jamais rejouee : 401 + session ouverte = pas de deconnexion, pas de seconde prolongation", async () => {
  simuler((url) => (url === "/api/auth/session" ? reponse(200, {}) : reponse(401)));
  await assert.rejects(api.post("/auth/session/prolonger"), (e) => e.status === 401 && e.sessionOuverte === true);
  assert.deepEqual(appels, ["POST /api/auth/session/prolonger", "GET /api/auth/session"]);
  assert.deepEqual(evenements, []);
});

test("la lecture de la session elle-meme ne se verifie pas par elle-meme (pas de recursion)", async () => {
  simuler(() => reponse(401));
  await assert.rejects(api.get("/auth/session"), (e) => e.status === 401);
  assert.deepEqual(appels, ["GET /api/auth/session"]);
  assert.deepEqual(evenements, ["kikan-unauth"]);
});

test("la verification impossible (reseau coupe) retombe sur la deconnexion sure", async () => {
  simuler((url) => { if (url === "/api/auth/session") throw new TypeError("reseau"); return reponse(401); });
  await assert.rejects(api.get("/materiel"), (e) => e.status === 401);
  assert.deepEqual(evenements, ["kikan-unauth"]);
});
