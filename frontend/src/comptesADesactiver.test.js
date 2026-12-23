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

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { phraseCompteADesactiver, tonDuBandeau } from "./comptesADesactiver.js";
import { LANGUE_DEFAUT, definirLangue } from "./i18n.js";

const ligne = (champs) => ({ prenom: "Camille", nom: "Exemple", username: "camille.exemple", role: "informatique",
  date_sortie: "2027-01-15", niveau: "information", ...champs });

afterEach(() => definirLangue(LANGUE_DEFAUT));

describe("bandeau des comptes a desactiver (textes de la maquette)", () => {
  it("information avant la date, avertissement ensuite", () => {
    assert.equal(phraseCompteADesactiver(ligne({})),
      "Départ de Camille Exemple le 15/01/2027 : son compte Kikan « camille.exemple » (informatique) est actif. Pensez à le désactiver à son départ.");
    assert.equal(phraseCompteADesactiver(ligne({ niveau: "avertissement", role: "rh" })),
      "Départ de Camille Exemple le 15/01/2027 : son compte Kikan « camille.exemple » (RH) est encore actif. Désactivez-le dans Comptes.");
  });

  it("sans date de sortie", () => {
    assert.equal(phraseCompteADesactiver(ligne({ niveau: "avertissement", date_sortie: null, role: "lecture" })),
      "Départ de Camille Exemple : son compte Kikan « camille.exemple » (lecture) est encore actif. Désactivez-le dans Comptes.");
  });

  it("anglais", () => {
    definirLangue("en");
    const phrase = phraseCompteADesactiver(ligne({ niveau: "avertissement", role: "rh" }));
    assert.match(phrase, /^Departure of Camille Exemple on .+: their Kikan account "camille\.exemple" \(HR\) is still active\. Disable it in Accounts\.$/);
  });

  it("un seul avertissement colore toute la boite", () => {
    assert.equal(tonDuBandeau([ligne({})]), "k-encadre");
    assert.equal(tonDuBandeau([ligne({}), ligne({ niveau: "avertissement" })]), "k-encadre attention");
  });
});
