/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 * Licence GPLv3 (voir LICENSE).
 */

import { test } from "node:test";
import assert from "node:assert/strict";
import { IDENTIFIANTS_REFUSES, messageConnexion } from "./connexion.js";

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
