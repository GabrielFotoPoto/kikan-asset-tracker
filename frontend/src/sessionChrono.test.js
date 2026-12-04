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

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  CLE_SESSION_EXPIREE,
  consommerSessionExpiree,
  decompte,
  delaiAvantProchaineLectureMs,
  delaiReessaiMs,
  heureFin,
  marquerSessionExpiree,
  phaseSession,
} from "./sessionChrono.js";

const etat = (restant, extra = {}) => ({ restant_s: restant, plafond_restant_s: 40000, duree_s: 14400, avertir_avant_s: 120, peut_prolonger: true, ...extra });

describe("phaseSession", () => {
  it("attend tant que le reste depasse le delai d'avertissement", () => {
    assert.equal(phaseSession(etat(121)), "attente");
  });
  it("avertit a 2 minutes de la fin, pas avant", () => {
    assert.equal(phaseSession(etat(120)), "avertir");
    assert.equal(phaseSession(etat(1)), "avertir");
  });
  it("est terminee quand il ne reste plus rien", () => {
    assert.equal(phaseSession(etat(0)), "terminee");
    assert.equal(phaseSession(etat(-3)), "terminee");
  });
});

describe("delaiAvantProchaineLectureMs", () => {
  it("vise le moment de l'avertissement", () => {
    assert.equal(delaiAvantProchaineLectureMs(etat(200)), 80_000);
  });
  it("relit au plus toutes les 5 minutes (horloge endormie, autre onglet)", () => {
    assert.equal(delaiAvantProchaineLectureMs(etat(14400)), 300_000);
  });
  it("pendant l'avertissement, relit a l'echeance pour constater la fin (ou une prolongation faite dans un autre onglet)", () => {
    assert.equal(delaiAvantProchaineLectureMs(etat(60)), 60_000);
  });
});

describe("decompte", () => {
  it("formate minutes et secondes en francais", () => {
    assert.equal(decompte(119), "1 min 59 s");
    assert.equal(decompte(60), "1 min 0 s");
    assert.equal(decompte(45), "45 s");
    assert.equal(decompte(0), "0 s");
    assert.equal(decompte(-5), "0 s");
  });
});

describe("heureFin", () => {
  it("donne HH:MM a partir de l'heure locale et du temps restant", () => {
    const maintenant = new Date(2026, 11, 4, 14, 30, 0);
    assert.equal(heureFin(maintenant, 125), "14:32");
    assert.equal(heureFin(maintenant, 5 * 3600), "19:30");
  });
});

describe("indicateur de session expiree", () => {
  const stockage = () => {
    const m = new Map();
    return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) };
  };
  it("se lit une seule fois", () => {
    const s = stockage();
    marquerSessionExpiree(s);
    assert.equal(s.getItem(CLE_SESSION_EXPIREE), "1");
    assert.equal(consommerSessionExpiree(s), true);
    assert.equal(consommerSessionExpiree(s), false);
  });
  it("ne plante pas sans stockage", () => {
    assert.equal(consommerSessionExpiree({ getItem() { throw new Error("refuse"); }, removeItem() { throw new Error("refuse"); } }), false);
  });
});

describe("delaiReessaiMs", () => {
  it("reessaie vite puis double l'attente, bornee a 30 secondes", () => {
    assert.deepEqual([1, 2, 3, 4, 5, 6, 20].map(delaiReessaiMs), [2000, 4000, 8000, 16000, 30000, 30000, 30000]);
  });
  it("tolere un compteur nul ou absurde", () => {
    assert.equal(delaiReessaiMs(0), 2000);
    assert.equal(delaiReessaiMs(-4), 2000);
    assert.equal(delaiReessaiMs(Number.NaN), 2000);
  });
});
