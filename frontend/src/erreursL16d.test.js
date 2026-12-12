/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google).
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

test("L16d : en francais detail inchange ; en anglais chaque code L16d affiche le texte en-GB", () => {
  const cas = [
    ["Entité ou application introuvable", "entite_ou_application_introuvable", /entity or application not found/i],
    ["Aucun accès à retirer", "revue_aucun_acces_a_retirer", /no access to remove/i],
    ["Au plus 200 accès par lot", "revue_lot_retrait_trop_grand", /batch size limit exceeded/i],
    [
      "3 accès restent à traiter : toutes les lignes doivent être décidées avant la clôture.",
      "revue_acces_restants_a_traiter",
      /unreviewed access items remain.*decided before closing/i,
    ],
    ["situation modifiee", "confirmation_situation_modifiee", /situation changed/i],
    ["hors perimetre", "confirmation_hors_perimetre", /outside your scope/i],
  ];

  for (const [detailFr, code, motifEn] of cas) {
    definirLangue("fr");
    assert.equal(errorText(exCode(detailFr, code)), detailFr);

    definirLangue("en");
    const texteEn = errorText(exCode(detailFr, code));
    assert.notEqual(texteEn, detailFr, `code non traduit : ${code}`);
    assert.match(texteEn, motifEn, `traduction inattendue pour ${code}: ${texteEn}`);
    assert.doesNotMatch(texteEn, /[\u2013\u2014]/, `tiret long interdit dans ${code}`);
  }
});
