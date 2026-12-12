/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

// Lot L25e (#539) : traduction anglaise de Pagination.jsx et des 3 codes d'erreur URL GLPI.
import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { errorText } from "./api.js";
import { LANGUE_DEFAUT, definirLangue, t } from "./i18n.js";
import fr from "./i18n/fr.js";
import en from "./i18n/en.js";
import { libelleTotalPagination } from "./tableau.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

const sansCommentaires = (source) => source.split("\n").filter((ligne) => !/^\s*(\/\/|\*)/.test(ligne)).join("\n");
const clesUtilisees = (source) => [...sansCommentaires(source).matchAll(/\btn?\(\s*"([^"]+)"/g)].map((m) => m[1]);

describe("Pagination.jsx : i18n fr / en (lot L25e)", () => {
  it("en francais : rendu identique a aujourd'hui (defaut et objet personnalise)", () => {
    assert.equal(libelleTotalPagination(1), "sur 1 résultat");
    assert.equal(libelleTotalPagination(77), "sur 77 résultats");
    assert.equal(libelleTotalPagination(1, "matériel", "matériels"), "sur 1 matériel");
    assert.equal(libelleTotalPagination(12, "matériel", "matériels"), "sur 12 matériels");
    assert.equal(t("cadre.pagination.lignes_par_page"), "Lignes par page");
    assert.equal(t("cadre.pagination.precedent"), "Précédent");
    assert.equal(t("cadre.pagination.suivant"), "Suivant");
    assert.equal(t("cadre.pagination.page", { n: 3 }), "Page 3");
  });

  it("en anglais : aucun mot francais ('sur', 'résultat', 'Lignes par page', 'Précédent', 'Suivant')", () => {
    definirLangue("en");
    assert.equal(libelleTotalPagination(1), "of 1 result");
    assert.equal(libelleTotalPagination(77), "of 77 results");
    assert.equal(libelleTotalPagination(1, "item", "items"), "of 1 item");
    assert.equal(libelleTotalPagination(12, "item", "items"), "of 12 items");
    assert.equal(t("cadre.pagination.lignes_par_page"), "Rows per page");
    assert.equal(t("cadre.pagination.precedent"), "Previous");
    assert.equal(t("cadre.pagination.suivant"), "Next");
    assert.equal(t("cadre.pagination.page", { n: 3 }), "Page 3");
  });

  it("Pagination.jsx n'utilise plus compter() ni de libelles francais en dur", () => {
    const source = sansCommentaires(readFileSync(fileURLToPath(new URL("./components/Pagination.jsx", import.meta.url)), "utf-8"));
    assert.doesNotMatch(source, /\bcompter\b/);
    assert.doesNotMatch(source, />\s*sur\s*\{/);
    assert.doesNotMatch(source, /"résultat"/);
    assert.doesNotMatch(source, /Lignes par page|Précédent|Suivant/);
    const cles = clesUtilisees(source);
    assert.ok(cles.length >= 4, "Pagination.jsx doit passer par t()");
    for (const cle of cles) {
      assert.ok(cle in fr, `cle absente de fr : ${cle}`);
      assert.ok(cle in en, `cle absente de en : ${cle}`);
    }
  });
});

describe("codes d'erreur URL GLPI en anglais (lot L25e)", () => {
  const cas = [
    ["glpi_adresse_invalide", "Adresse invalide : http(s)://serveur attendu", "Invalid URL: expected http:// or https://server"],
    ["glpi_adresse_identifiants_parametres_interdits", "L'adresse ne doit contenir ni identifiants ni paramètres", "The URL must not contain credentials or parameters"],
    ["glpi_https_exige_production", "HTTPS est exige en production (les jetons ne doivent pas circuler en clair)", "HTTPS is required in production (tokens must not be sent in clear text)"],
  ];

  it("traduise les 3 codes GLPI en anglais via errorText et garde le francais identique", () => {
    for (const [code, detailFr, detailEn] of cas) {
      definirLangue("fr");
      assert.equal(errorText(new Error(JSON.stringify({ detail: detailFr, code }))), detailFr);
      definirLangue("en");
      assert.equal(errorText(new Error(JSON.stringify({ detail: detailFr, code }))), detailEn);
    }
  });
});
