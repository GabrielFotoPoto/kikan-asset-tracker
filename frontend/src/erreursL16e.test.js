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

test("L16e (critere 3) : fr identique octet pour octet, en traduit en en-GB", () => {
  const cas = [
    ["Quota atteint (5 pièces jointes maximum)", "piece_jointe_quota_atteint", /attachment limit/i],
    ["Quota atteint (8 pièces jointes maximum)", "piece_jointe_quota_atteint", /attachment limit/i],
    ["Fichier trop volumineux (max 10 Mio)", "piece_jointe_trop_volumineuse", /file too large/i],
    ["Format de fichier interdit (.exe)", "piece_jointe_format_interdit", /file format not allowed/i],
    ["titre obligatoire", "champ_obligatoire", /required field/i],
    ["Transition interdite : ferme -> en_cours", "ticket_transition_interdite", /status change.*not allowed/i],
    ["Délai cible 'critique' hors bornes (1 à 720 h)", "ticket_delai_cible_hors_bornes", /target time.*out of range/i],
    ["Aucun champ à modifier", "aucun_champ_a_modifier", /no fields to change/i],
  ];
  for (const [detailFr, code, motifEn] of cas) {
    definirLangue("fr");
    assert.equal(errorText(exCode(detailFr, code)), detailFr);
    definirLangue("en");
    const texteEn = errorText(exCode(detailFr, code));
    assert.notEqual(texteEn, detailFr, `code non traduit : ${code}`);
    assert.match(texteEn, motifEn);
    assert.doesNotMatch(texteEn, /[\u2013\u2014]/);
  }
});
