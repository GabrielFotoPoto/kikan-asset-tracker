/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 * Licence GPLv3 (voir LICENSE).
 */

import { test } from "node:test";
import assert from "node:assert/strict";
import { manquantsMateriel, messageMateriel } from "./materiel.js";

test("formulaire vide : type et identifiant manquants, meme message que le serveur", () => {
  assert.deepEqual(manquantsMateriel({}), ["type", "numero de serie ou identifiant interne"]);
  assert.equal(messageMateriel({ type: "", numero_serie: "", identifiant_interne: "" }),
    "Champs obligatoires manquants : type ; numero de serie ou identifiant interne");
});

test("type et un identifiant suffisent", () => {
  assert.equal(messageMateriel({ type: "PC portable", numero_serie: "ZZ-SN-1" }), null);
  assert.equal(messageMateriel({ type: "PC portable", identifiant_interne: "ZZ-PC-1" }), null);
  assert.equal(messageMateriel({ type: "PC portable", id_externe: "glpi-42" }), null);
});

test("espaces seuls et marque ne comptent pas", () => {
  assert.deepEqual(manquantsMateriel({ type: "  ", numero_serie: " ", marque: "Fictive" }),
    ["type", "numero de serie ou identifiant interne"]);
});
