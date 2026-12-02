/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 * Licence GPLv3 (voir LICENSE).
 */

import { test } from "node:test";
import assert from "node:assert/strict";
import { IDENTIFIANTS_REFUSES, messageConnexion } from "./connexion.js";
import { endSession, hasSession, setSession } from "./api.js";

test("un 401 donne le message unique, quel que soit le texte du serveur", () => {
  assert.equal(messageConnexion(401, "Identifiants invalides"), IDENTIFIANTS_REFUSES);
  assert.equal(messageConnexion(401, ""), IDENTIFIANTS_REFUSES);
});

test("le message unique ne parle ni de session ni de compte inconnu", () => {
  assert.doesNotMatch(IDENTIFIANTS_REFUSES, /session|expir|inconnu|existe/i);
});

test("les autres refus gardent le texte du serveur (429, 403 reserve a Microsoft 365)", () => {
  assert.equal(messageConnexion(429, "Trop de tentatives, reessayez plus tard"), "Trop de tentatives, reessayez plus tard");
  assert.equal(messageConnexion(403, "Connexion par mot de passe reservee"), "Connexion par mot de passe reservee");
});

test("endSession attend la fin de POST /api/auth/logout avec en-tete anti-CSRF et keepalive", async () => {
  const store = new Map();
  const prevStorageDesc = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  const prevFetch = globalThis.fetch;
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    writable: true,
    value: {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)),
      removeItem: (k) => store.delete(k),
    },
  });

  let appel = null;
  let finirFetch;
  globalThis.fetch = (url, opts) => {
    appel = { url, opts };
    return new Promise((resolve) => { finirFetch = resolve; });
  };

  try {
    setSession(true);
    assert.equal(hasSession(), true);

    let termine = false;
    const promesse = endSession().then(() => { termine = true; });
    assert.equal(hasSession(), false);
    assert.equal(appel.url, "/api/auth/logout");
    assert.equal(appel.opts.method, "POST");
    assert.equal(appel.opts.headers["X-Kikan-Request"], "1");
    assert.equal(appel.opts.keepalive, true);

    await Promise.resolve();
    assert.equal(termine, false);

    finirFetch({ status: 204, ok: true });
    await promesse;
    assert.equal(termine, true);
  } finally {
    if (prevStorageDesc) Object.defineProperty(globalThis, "localStorage", prevStorageDesc);
    else delete globalThis.localStorage;
    globalThis.fetch = prevFetch;
  }
});

test("endSession efface l'indicateur local et ne leve pas d'erreur si le reseau echoue", async () => {
  const store = new Map();
  const prevStorageDesc = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  const prevFetch = globalThis.fetch;
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    writable: true,
    value: {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)),
      removeItem: (k) => store.delete(k),
    },
  });
  globalThis.fetch = () => Promise.reject(new Error("reseau indisponible"));
  try {
    setSession(true);
    await assert.doesNotReject(() => endSession());
    assert.equal(hasSession(), false);
  } finally {
    if (prevStorageDesc) Object.defineProperty(globalThis, "localStorage", prevStorageDesc);
    else delete globalThis.localStorage;
    globalThis.fetch = prevFetch;
  }
});

test("endSession rend la main apres le delai maximal si le serveur ne repond pas", async () => {
  const store = new Map();
  const prevStorageDesc = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  const prevFetch = globalThis.fetch;
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    writable: true,
    value: {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)),
      removeItem: (k) => store.delete(k),
    },
  });
  globalThis.fetch = () => new Promise(() => {});
  try {
    setSession(true);
    await endSession(20);
    assert.equal(hasSession(), false);
  } finally {
    if (prevStorageDesc) Object.defineProperty(globalThis, "localStorage", prevStorageDesc);
    else delete globalThis.localStorage;
    globalThis.fetch = prevFetch;
  }
});
