/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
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
 * along with this program. If not, see <https://www.gnu.org/licenses/>.
 */

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { LANGUE_DEFAUT, definirLangue, t } from "./i18n.js";

const ICI = dirname(fileURLToPath(import.meta.url));
const lit = (chemin) => readFileSync(join(ICI, chemin), "utf-8");

test("A25 : carte Tickets expose le nombre max par ticket (1 à 20), FR et EN", () => {
  const source = lit("pages/parametres/ThemeSupport.jsx");
  assert.match(source, /pj_max_par_ticket\s*\?\?\s*5/);
  assert.match(source, /champ_pj_nombre/);
  assert.match(source, /min="1" max="20"/);
  try {
    definirLangue("fr");
    assert.equal(t("parametrage.tickets.champ_pj_nombre"), "Nombre max de pièces jointes par ticket (1 à 20)");
    definirLangue("en");
    assert.match(t("parametrage.tickets.champ_pj_nombre"), /Maximum.*attachments per ticket/i);
    assert.match(t("tickets.fiche.pj_titre", { n: 0, max: 8 }), /8/);
  } finally {
    definirLangue(LANGUE_DEFAUT);
  }
});

test("A25 : l'en-tête des pièces jointes lit le maximum du ticket, plus la constante 5", () => {
  const fiche = lit("components/FicheTicket.jsx");
  assert.match(fiche, /maxPiecesJointes\(ticket\)/);
  assert.doesNotMatch(fiche, /PIECES_JOINTES_MAX/);
});
