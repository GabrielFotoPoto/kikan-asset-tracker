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

test("L16c : en francais detail inchange octet pour octet ; en anglais traduction en-GB des codes L16c", () => {
  const cas = [
    ["Une entité du périmètre du jeton est requise", "entite_perimetre_jeton_requise", /entity.*token.*scope.*required/i],
    ["Entité hors périmètre du jeton", "entite_hors_perimetre_jeton", /entity outside.*token.*scope/i],
    ["Identifiant externe déjà utilisé", "id_externe_deja_utilise", /external identifier already in use/i],
    ["Le nom et le prénom ne peuvent pas être vides", "arrivee_nom_prenom_requis", /name.*cannot be empty/i],
    [
      "Un salarié porte déjà ce nom et ce prénom : envoyer homonyme = creer pour créer une autre fiche, ou lier la fiche existante par PUT /v1/users/{id_externe}",
      "arrivee_homonyme_detecte",
      /employee already has.*PUT \/v1\/users\/\{id_externe\}/i,
    ],
    [
      "E-mail ou matricule d'un salarié qui a un compte Kikan : à modifier dans l'interface, pas par l'API",
      "salarie_compte_identifiant_interface_uniquement",
      /Employee ID.*Kikan account.*API/i,
    ],
    [
      "Ce statut ne se change pas ici : le départ et la sortie suivent leur propre parcours",
      "arrivee_statut_parcours_dedie",
      /departures.*leavers/i,
    ],
    [
      "Caractères invisibles ou de contrôle refusés dans le CSV : ligne 4, caractère U+200B",
      "postes_import_caracteres_invisibles",
      /invisible or control characters.*CSV/i,
    ],
    ["situation modifiee", "confirmation_situation_modifiee", /situation changed/i],
    ["Compte informatique requis", "droits_insuffisants", /insufficient permissions/i],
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
