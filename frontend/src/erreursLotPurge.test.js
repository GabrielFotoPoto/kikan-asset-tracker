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

import { afterEach, test } from "node:test";
import assert from "node:assert/strict";

import { errorText } from "./api.js";
import { LANGUE_DEFAUT, definirLangue } from "./i18n.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

const exCode = (detail, code) => new Error(JSON.stringify({ detail, code }));

test("journal occupe en cours de lot purge : traduit en anglais avec le nombre exact", () => {
  const cas = [
    [
      "Journal d'audit occupé : 3 document(s) déjà supprimé(s), relancez pour la suite",
      "journal_occupe_lot_supprimes",
      /audit log busy.*already deleted: 3/i,
    ],
    [
      "Journal d'audit occupé : 2 document(s) déjà restauré(s), relancez pour la suite",
      "journal_occupe_lot_restaures",
      /audit log busy.*already restored: 2/i,
    ],
  ];
  for (const [detailFr, code, motifEn] of cas) {
    definirLangue("fr");
    assert.equal(errorText(exCode(detailFr, code)), detailFr);

    definirLangue("en");
    const texteEn = errorText(exCode(detailFr, code));
    assert.notEqual(texteEn, detailFr);
    assert.match(texteEn, motifEn);
    assert.doesNotMatch(texteEn, /occup|relancez|[\u2013\u2014]/i);
  }
});
