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
import enErreurs from "./i18n/en/erreurs.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

const exCode = (detail, code) => new Error(JSON.stringify({ detail, code }));

test("L16 (critere 11) : en francais le detail reste identique octet pour octet ; en anglais le code L16 est traduit (en-GB)", () => {
  const cas = [
    ["Actif 42 déjà affecté", "actif_deja_affecte", /equipment.*already assigned/i],
    ["Cette remise est déjà signée", "remise_deja_signee", /handover.*already signed/i],
    ["Ce besoin est pris en charge par l'informatique : il n'est plus modifiable par les RH", "besoin_pris_en_charge", /need.*IT.*HR/i],
    ["Ce poste existe déjà : Agent de quai (ZZ-QUAI)", "poste_existe_deja", /job role already exists/i],
    ["Application déjà présente : ERP-DEMO", "application_deja_presente", /application already exists/i],
    ["Cette parente créerait une boucle dans la hiérarchie des entités", "entite_boucle_hierarchie", /loop.*entity hierarchy/i],
    ["La période ne peut pas dépasser 60 mois", "previsions_periode_trop_longue", /configured maximum/i],
    ["Aucun matériel à restituer pour ce salarié", "restitution_aucun_materiel", /equipment to return.*employee/i],
    ["Le salarié doit avoir une adresse e-mail ou un matricule", "portail_email_ou_matricule_requis", /email.*employee ID/i],
    ["Numéro de série déjà utilisé : DEMO-SN-01", "numero_serie_deja_utilise", /serial number.*already in use/i],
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

test("L16 : aucun code d'erreur anglais ne contient de parametre non interpole ni de tiret long", () => {
  for (const [cle, valeur] of Object.entries(enErreurs)) {
    if (!cle.startsWith("erreurs.code.")) continue;
    // Un segment de chemin d'URL (ex. /users/{id}/...) cite dans un message de L15 n'est pas un parametre du dictionnaire.
    assert.doesNotMatch(valeur.replace(/\/\{\w+\}/g, ""), /\{\w+\}/, `parametre dans un code statique : ${cle}`);
    assert.doesNotMatch(valeur, /[\u2013\u2014]/, `tiret long dans ${cle}`);
  }
});
