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

// Lot listes B (T1) : pagination des listes de tickets (Mes tickets et Tickets informatique).
// Couvre les helpers purs, la parite i18n FR/EN et les invariants d'appel API (pas de q en URL).
import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { LANGUE_DEFAUT, definirLangue, t } from "./i18n.js";
import fr from "./i18n/fr.js";
import en from "./i18n/en.js";
import {
  corpsRechercheTickets,
  dernierePageDepassee,
  pageValide,
  urlListeTickets,
} from "./support.js";
import { libelleTotalPagination, pagination } from "./tableau.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

const lireSource = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

describe("pagination des tickets : helpers purs (lot listes B)", () => {
  it("pageValide ramene les valeurs invalides ou negatives a 1", () => {
    assert.equal(pageValide(1), 1);
    assert.equal(pageValide(3), 3);
    assert.equal(pageValide(2.8), 2);
    assert.equal(pageValide(0), 1);
    assert.equal(pageValide(-5), 1);
    assert.equal(pageValide(NaN), 1);
    assert.equal(pageValide(undefined), 1);
  });

  it("urlListeTickets construit GET /tickets?limit=20&offset=20 pour la page 2", () => {
    assert.equal(urlListeTickets({ limit: 20, offset: 0 }), "/tickets?limit=20&offset=0");
    assert.equal(urlListeTickets({ limit: 20, offset: 20 }), "/tickets?limit=20&offset=20");
    assert.equal(urlListeTickets({ limit: 50, offset: 100 }), "/tickets?limit=50&offset=100");
  });

  it("corpsRechercheTickets transmet limit, offset et q dans le corps de POST /tickets/recherche", () => {
    assert.deepEqual(
      corpsRechercheTickets({ statut: "nouveau", q: "  Durand  ", limit: 20, offset: 20 }),
      { statut: "nouveau", q: "Durand", limit: 20, offset: 20 },
    );
    assert.deepEqual(
      corpsRechercheTickets({ limit: 20, offset: 0 }),
      { limit: 20, offset: 0 },
    );
  });

  it("dernierePageDepassee ramene ?page=99 a la derniere page sans liste vide", () => {
    assert.equal(dernierePageDepassee(120, 99, 20), 6);
    assert.equal(dernierePageDepassee(120, 6, 20), null);
    assert.equal(dernierePageDepassee(120, 1, 20), null);
    assert.equal(dernierePageDepassee(0, 99, 20), null);
    assert.equal(dernierePageDepassee(21, 5, 20), 2);
  });

  it("calcul de la plage affichee pour 120 tickets (20 par page)", () => {
    const p1 = pagination(120, 1, 20);
    assert.deepEqual(p1, { total: 120, pages: 6, page: 1, de: 1, a: 20 });
    assert.equal(`${p1.de}-${p1.a} ${libelleTotalPagination(p1.total, t("tickets.pagination.ticket.one"), t("tickets.pagination.ticket.other"))}`,
      "1-20 sur 120 tickets");
    const p6 = pagination(120, 99, 20);
    assert.deepEqual(p6, { total: 120, pages: 6, page: 6, de: 101, a: 120 });
  });
});

describe("pagination des tickets : i18n FR / EN et integration dans les pages", () => {
  it("cles i18n presentes en FR et EN", () => {
    for (const cle of ["tickets.pagination.ticket.one", "tickets.pagination.ticket.other"]) {
      assert.ok(cle in fr, `cle absente de fr : ${cle}`);
      assert.ok(cle in en, `cle absente de en : ${cle}`);
    }
    assert.equal(libelleTotalPagination(120, t("tickets.pagination.ticket.one"), t("tickets.pagination.ticket.other")), "sur 120 tickets");
    definirLangue("en");
    assert.equal(libelleTotalPagination(1, t("tickets.pagination.ticket.one"), t("tickets.pagination.ticket.other")), "of 1 ticket");
    assert.equal(libelleTotalPagination(120, t("tickets.pagination.ticket.one"), t("tickets.pagination.ticket.other")), "of 120 tickets");
  });

  it("MesTickets.jsx et Tickets.jsx utilisent Pagination, useTableau et les helpers de pagination", () => {
    const mesTickets = lireSource("./pages/MesTickets.jsx");
    const tickets = lireSource("./pages/Tickets.jsx");
    assert.match(mesTickets, /<Pagination\b/);
    assert.match(mesTickets, /\buseTableau\b/);
    assert.match(mesTickets, /\burlListeTickets\b/);
    assert.match(tickets, /<Pagination\b/);
    assert.match(tickets, /\buseTableau\b/);
    assert.match(tickets, /\bcorpsRechercheTickets\b/);
    // RGPD : aucun parametre q dans l'adresse dans Tickets.jsx
    assert.doesNotMatch(tickets, /searchParams\.get\(\s*["']q["']\s*\)/);
    assert.doesNotMatch(tickets, /setParam\(\s*["']q["']/);
  });

  it("MesTickets.jsx n'affiche aucun combobox (taille fixe a 20, sans selecteur de taille dans Pagination)", () => {
    const paginationSrc = lireSource("./components/Pagination.jsx");
    const mesTickets = lireSource("./pages/MesTickets.jsx");
    // Pagination n'affiche le selecteur de taille de page (<select>) que si onTaille est fourni
    assert.match(paginationSrc, /\{onTaille\s*&&\s*\(\s*<label className="pagination-taille">/);
    // MesTickets utilise la taille fixe TAILLE_DEFAUT (20) et ne passe pas onTaille a Pagination
    assert.match(mesTickets, /\bTAILLE_DEFAUT\b/);
    const balisePagination = mesTickets.match(/<Pagination\b[^>]*>/);
    assert.ok(balisePagination, "balise <Pagination> attendue dans MesTickets.jsx");
    assert.doesNotMatch(balisePagination[0], /\bonTaille\b/);
    // Aucun <select> ni role="combobox" dans la vue principale de MesTickets (avant la <Feuille> de creation)
    const avantFeuille = mesTickets.split("<Feuille")[0];
    assert.doesNotMatch(avantFeuille, /<select\b|element="select"|role="combobox"/);
  });
});
