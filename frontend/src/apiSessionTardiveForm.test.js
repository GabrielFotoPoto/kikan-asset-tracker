/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 * Licence GPLv3 (voir LICENSE).
 */

import { afterEach, beforeEach, test } from "node:test";
import assert from "node:assert/strict";
import { downloadFile, postForm, setSession } from "./api.js";

// Depot de fichier et 401 tardif : meme regle que les autres requetes. Un 401 est refuse avant toute ecriture, donc un seul
// rejeu ne depose jamais deux fois. Donnees fictives, aucun reseau (fetch simule).

const reponse = (status, corps = {}) => ({
  status, ok: status >= 200 && status < 300, headers: { get: () => null, has: () => false },
  json: async () => corps, text: async () => JSON.stringify(corps),
});

let precedents, appels, corpsEnvoyes, evenements, stockage;
const URL_DEPOT = "/api/tickets/1/pieces-jointes";
const DEPOT = `POST ${URL_DEPOT}`;

beforeEach(() => {
  precedents = { fetch: globalThis.fetch, window: globalThis.window, ls: Object.getOwnPropertyDescriptor(globalThis, "localStorage"),
    ss: Object.getOwnPropertyDescriptor(globalThis, "sessionStorage") };
  appels = [];
  corpsEnvoyes = [];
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
    if (url === URL_DEPOT) corpsEnvoyes.push(opts.body);
    return scenario(url, appels.filter((a) => a === DEPOT).length);
  };
};
const depots = () => appels.filter((a) => a === DEPOT).length;

test("401 tardif sur un depot, session ouverte : rejoue une fois avec le meme formulaire, sans deconnexion", async () => {
  simuler((url, n) => (url === "/api/auth/session" ? reponse(200) : n === 1 ? reponse(401) : reponse(201, { id: 7 })));
  const form = { fictif: true };
  assert.deepEqual(await postForm("/tickets/1/pieces-jointes", form), { id: 7 });
  assert.deepEqual(appels, [DEPOT, "GET /api/auth/session", DEPOT]);
  assert.ok(corpsEnvoyes.every((c) => c === form));
  assert.deepEqual(evenements, []);
  assert.equal(stockage.get("kikan_session"), "1");
});

test("depot avec session fermee : un seul envoi et retour a la connexion", async () => {
  simuler(() => reponse(401));
  await assert.rejects(postForm("/tickets/1/pieces-jointes", {}), (e) => e.status === 401);
  assert.equal(depots(), 1);
  assert.deepEqual(evenements, ["kikan-unauth"]);
  assert.equal(stockage.has("kikan_session"), false);
});

test("un second 401 sur le depot deconnecte, sans troisieme envoi", async () => {
  simuler((url) => (url === "/api/auth/session" ? reponse(200) : reponse(401)));
  await assert.rejects(postForm("/tickets/1/pieces-jointes", {}), (e) => e.status === 401);
  assert.equal(depots(), 2);
  assert.deepEqual(evenements, ["kikan-unauth"]);
});

test("un autre refus ou une coupure reseau n'est jamais rejoue", async () => {
  simuler(() => reponse(500, { detail: "panne" }));
  await assert.rejects(postForm("/tickets/1/pieces-jointes", {}), /panne/);
  assert.equal(depots(), 1);
  appels = [];
  simuler(() => { throw new TypeError("reseau"); });
  await assert.rejects(postForm("/tickets/1/pieces-jointes", {}), TypeError);
  assert.equal(depots(), 1);
});

const URL_FICHIER = "/api/policies/1/fichier";
const FICHIER = `GET ${URL_FICHIER}`;
const lectures = () => appels.filter((a) => a === FICHIER).length;
const telecharger = () => downloadFile("/policies/1/fichier", "charte.pdf");
const fichier = () => ({ ...reponse(200), blob: async () => new Blob(["fictif"]) });

test("401 tardif sur un telechargement, session ouverte : rejoue une fois, sans deconnexion", async () => {
  const avant = { document: globalThis.document, creer: URL.createObjectURL, liberer: URL.revokeObjectURL };
  const liens = [];
  globalThis.document = { createElement: () => ({ click() { liens.push(this.download); }, remove() {} }), body: { appendChild() {} } };
  URL.createObjectURL = () => "blob:fictif";
  URL.revokeObjectURL = () => {};
  try {
    globalThis.fetch = async (url, opts = {}) => {
      appels.push(`${opts.method || "GET"} ${url}`);
      if (url === "/api/auth/session") return reponse(200);
      return lectures() === 1 ? reponse(401) : fichier();
    };
    await telecharger();
    assert.deepEqual(appels, [FICHIER, "GET /api/auth/session", FICHIER]);
    assert.deepEqual(liens, ["charte.pdf"]);
    assert.deepEqual(evenements, []);
    assert.equal(stockage.get("kikan_session"), "1");
  } finally {
    globalThis.document = avant.document;
    URL.createObjectURL = avant.creer;
    URL.revokeObjectURL = avant.liberer;
  }
});

test("telechargement avec session fermee : une seule lecture et retour a la connexion", async () => {
  simuler(() => reponse(401));
  await assert.rejects(telecharger(), (e) => e.status === 401);
  assert.equal(lectures(), 1);
  assert.deepEqual(evenements, ["kikan-unauth"]);
  assert.equal(stockage.has("kikan_session"), false);
});

test("un second 401 sur le telechargement deconnecte, sans troisieme lecture", async () => {
  simuler((url) => (url === "/api/auth/session" ? reponse(200) : reponse(401)));
  await assert.rejects(telecharger(), (e) => e.status === 401);
  assert.equal(lectures(), 2);
  assert.deepEqual(evenements, ["kikan-unauth"]);
});
