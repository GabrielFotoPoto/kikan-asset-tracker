/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

import { afterEach, test } from "node:test";
import assert from "node:assert/strict";

import { errorText } from "./api.js";
import { LANGUE_DEFAUT, definirLangue } from "./i18n.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

const ex = (detail, code) => new Error(JSON.stringify({ detail, code }));

// Detail serveur (francais, inchange) -> texte attendu en anglais : message traduit puis detail technique (L25a).
const CAS = [
  ["Hote LDAP refusé (ldap.demo-interdit.exemple.test) : Adresse de serveur non autorisée", "ldap_hote_refuse",
    "LDAP host refused (ldap.demo-interdit.exemple.test): Adresse de serveur non autorisée"],
  ["Annuaire LDAP injoignable ou refusé (OSError)", "ldap_annuaire_injoignable",
    "LDAP directory unreachable or refused (OSError)"],
  ["Configuration LDAP incomplète : KIKAN_LDAP_HOSTS, KIKAN_LDAP_BASE_DN", "ldap_configuration_incomplete_champs",
    "Incomplete LDAP configuration: KIKAN_LDAP_HOSTS, KIKAN_LDAP_BASE_DN"],
  ["Microsoft injoignable ou configuration refusée (reseau : OSError: boom)", "sso_microsoft_injoignable",
    "Microsoft unreachable or configuration refused (reseau: OSError: boom)"],
  ["Test impossible (config)", "sso_test_impossible", "Test not possible (config)"],
  ["Configuration incomplète : KIKAN_SSO_TENANT_ID", "sso_configuration_incomplete_champs",
    "Incomplete Microsoft 365 configuration: KIKAN_SSO_TENANT_ID"],
  ["Activation impossible : Raison A ; Raison B", "sso_activation_impossible", "Cannot enable: Raison A ; Raison B"],
];

test("L25a : en francais le detail LDAP/SSO reste identique octet pour octet", () => {
  definirLangue("fr");
  for (const [detail, code] of CAS) assert.equal(errorText(ex(detail, code)), detail);
});

test("L25a : en anglais, message traduit suivi du detail technique (hote, erreur renvoyee)", () => {
  definirLangue("en");
  for (const [detail, code, attendu] of CAS) {
    const texte = errorText(ex(detail, code));
    assert.equal(texte, attendu, code);
    assert.doesNotMatch(texte, /[\u2013\u2014]/);
  }
});

test("L25a : un detail qui ne suit pas le format attendu n'ajoute rien (message traduit seul, pas d'exception)", () => {
  definirLangue("en");
  assert.equal(errorText(ex("Test impossible", "sso_test_impossible")), "Test not possible");
  assert.equal(errorText(ex("{hote} {erreur}", "ldap_hote_refuse")), "LDAP host refused");
});

test("L25a : sans code (ancien serveur), le detail francais est repris tel quel", () => {
  definirLangue("en");
  const detail = "Annuaire LDAP injoignable ou refusé (OSError)";
  assert.equal(errorText(new Error(JSON.stringify({ detail }))), detail);
});

// Detail variable hostile (saut de ligne, retour chariot, tabulation, controle, vide) : le message traduit est
// toujours produit et le detail technique reste repris tel quel (revue L25a).
const HOSTILES = ["a\nb", "a\rb", "a\tb", "a\u0000\u001fb", "\n", ""];

test("L25a : detail variable hostile, en anglais le message traduit et le detail technique sont conserves", () => {
  definirLangue("en");
  for (const v of HOSTILES) {
    assert.equal(errorText(ex(`Test impossible (${v})`, "sso_test_impossible")), `Test not possible (${v})`);
    assert.equal(errorText(ex(`Activation impossible : ${v}`, "sso_activation_impossible")), `Cannot enable: ${v}`);
    assert.equal(
      errorText(ex(`Microsoft injoignable ou configuration refusée (reseau : ${v})`, "sso_microsoft_injoignable")),
      `Microsoft unreachable or configuration refused (reseau: ${v})`,
    );
    assert.equal(errorText(ex(`Annuaire LDAP injoignable ou refusé (${v})`, "ldap_annuaire_injoignable")),
      `LDAP directory unreachable or refused (${v})`);
    assert.equal(errorText(ex(`Hote LDAP refusé (${v}) : ${v}`, "ldap_hote_refuse")), `LDAP host refused (${v}): ${v}`);
  }
});

test("L25a : detail hostile, en francais le detail reste identique octet pour octet", () => {
  definirLangue("fr");
  for (const v of HOSTILES) {
    const detail = `Configuration incomplète : ${v}`;
    assert.equal(errorText(ex(detail, "sso_configuration_incomplete_champs")), detail);
  }
});
