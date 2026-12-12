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

// Message ecran du retrait depuis Anomalies (#558) : node --test frontend/src/retraitAnomalies.test.js.
import test from "node:test";
import assert from "node:assert/strict";
import { messageRetrait } from "./retraitAnomalies.js";

test("retraits seuls : decompte des retires, sans phrase de refus", () => {
  assert.equal(messageRetrait({ retires: [{ acces_id: 1 }, { acces_id: 2 }], refuses: [] }), "2 accès retirés.");
});

test("refus : decompte par motif renvoye par l'API, sans tout presenter comme deja retire", () => {
  const msg = messageRetrait({
    retires: [{ acces_id: 1 }],
    refuses: [
      { acces_id: 2, raison: "accès déjà retiré" },
      { acces_id: 3, raison: "accès actif sans anomalie" },
      { acces_id: 4, raison: "accès actif sans anomalie" },
    ],
  });
  assert.equal(msg, "1 accès retiré. 3 accès non retirés : accès déjà retiré (1), accès actif sans anomalie (2).");
});

test("motif absent : libelle neutre plutot qu'un motif invente", () => {
  assert.equal(messageRetrait({ retires: [], refuses: [{ acces_id: 9 }] }), "0 accès retiré. 1 accès non retiré : motif non précisé (1).");
});
