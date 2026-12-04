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

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { ligneChaine, ligneHorloge } from "./scellement.js";

describe("ligneChaine", () => {
  it("absente : texte simple, sans alerte", () => {
    assert.deepEqual(ligneChaine({ etat: "absente", certificats: 0, emetteurs: [], message: null }), { texte: "absente", alerte: false });
  });

  it("valide : presente avec le nombre de certificats", () => {
    assert.deepEqual(ligneChaine({ etat: "valide", certificats: 2, emetteurs: ["AC À", "AC R"], message: null }),
      { texte: "présente (2 certificats)", alerte: false });
  });

  it("valide avec un seul certificat : singulier", () => {
    assert.equal(ligneChaine({ etat: "valide", certificats: 1 }).texte, "présente (1 certificat)");
  });

  it("invalide : alerte avec le motif", () => {
    assert.deepEqual(ligneChaine({ etat: "invalide", certificats: 0, message: "AC emettrice absente de la chaîne" }),
      { etiquette: "invalide", texte: "AC emettrice absente de la chaîne", alerte: true });
  });

  it("invalide sans motif : alerte quand meme", () => {
    const l = ligneChaine({ etat: "invalide" });
    assert.equal(l.alerte, true);
    assert.equal(l.texte, "motif non précisé");
  });

  it("etat inconnu : traite comme une alerte, jamais comme valide", () => {
    assert.equal(ligneChaine({ etat: "autre" }).alerte, true);
  });

  it("champ absent (API plus ancienne) : pas de ligne", () => {
    assert.equal(ligneChaine(undefined), null);
    assert.equal(ligneChaine(null), null);
  });
});

describe("ligneHorloge", () => {
  const base = { ecart_ms: null, seuil_ms: 1000, mesure_le: null, serveurs: [] };

  it("champ absent : aucune ligne", () => {
    assert.equal(ligneHorloge(undefined), null);
  });

  it("desactive : texte simple, sans alerte", () => {
    const l = ligneHorloge({ ...base, statut: "desactive" });
    assert.equal(l.alerte, false);
    assert.match(l.texte, /désactivé : aucun paquet n.est envoyé/);
    assert.doesNotMatch(l.texte, /pool public/);
  });

  it("en attente de la premiere mesure : sans alerte", () => {
    assert.equal(ligneHorloge({ ...base, statut: "en_attente" }).alerte, false);
  });

  it("ok : ecart, seuil et date de mesure, sans alerte", () => {
    const l = ligneHorloge({ statut: "ok", ecart_ms: -12, seuil_ms: 1000, mesure_le: "2026-12-04T10:05:00+00:00",
      serveurs: [{ hote: "ntp.exemple.test", ecart_ms: -12, erreur: null }] });
    assert.equal(l.alerte, false);
    assert.equal(l.texte, "écart de -12 ms, sous le seuil de 1000 ms - mesuré le 2026-12-04 10:05 UTC");
    assert.deepEqual(l.serveurs, ["ntp.exemple.test : -12 ms"]);
  });

  it("derive : alerte avec etiquette", () => {
    const l = ligneHorloge({ ...base, statut: "derive", ecart_ms: 2500 });
    assert.equal(l.alerte, true);
    assert.equal(l.etiquette, "dérive");
  });

  it("injoignable : alerte et motif de chaque serveur", () => {
    const l = ligneHorloge({ ...base, statut: "injoignable", serveurs: [{ hote: "ntp.exemple.test", ecart_ms: null, erreur: "pas de réponse" }] });
    assert.equal(l.alerte, true);
    assert.deepEqual(l.serveurs, ["ntp.exemple.test : pas de réponse"]);
  });

  it("statut inconnu : alerte, jamais ok", () => {
    assert.equal(ligneHorloge({ ...base, statut: "autre" }).alerte, true);
  });
});

describe("ligneHorloge : pool public par defaut", () => {
  const base = { ecart_ms: null, seuil_ms: 1000, mesure_le: null, serveurs: [], pool_public: true };

  it("en attente, ok, derive, injoignable : le pool public et la visibilite de l'IP sont annonces", () => {
    for (const statut of ["en_attente", "ok", "derive", "injoignable"]) {
      const l = ligneHorloge({ ...base, statut, ecart_ms: 5 });
      assert.match(l.texte, /pool public par défaut utilisé : l'adresse IP du serveur lui est visible/, statut);
    }
  });

  it("serveurs choisis par l'organisme : aucune mention du pool public", () => {
    assert.doesNotMatch(ligneHorloge({ ...base, statut: "ok", ecart_ms: 5, pool_public: false }).texte, /pool public/);
  });
});
