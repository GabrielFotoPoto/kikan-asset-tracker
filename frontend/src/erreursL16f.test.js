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

test("L16f : en francais le detail reste identique octet pour octet ; en anglais chaque code L16f est traduit (en-GB)", () => {
  const cas = [
    ["Déjà présent : DEMO-TYPE", "element_deja_present", /item already exists/i],
    ["Délai de clôture auto hors bornes (0 à 365 jours)", "ticket_cloture_auto_hors_bornes", /automatic closure delay.*out of range/i],
    ["Délai cible 'haute' hors bornes (1 à 720 h)", "ticket_delai_cible_hors_bornes", /target time.*out of range/i],
    ["Taille max PJ hors bornes (1 à 50 Mio)", "ticket_pj_taille_max_hors_bornes", /maximum attachment size.*out of range/i],
    ["Plafond global PJ hors bornes (100 à 102400 Mio)", "ticket_pj_plafond_global_hors_bornes", /overall attachment storage limit.*out of range/i],
    ["Langue inconnue : fr ou en", "langue_inconnue", /unknown language: fr or en/i],
    ["Champ titre trop long (maximum 120 caractères)", "modele_pdf_champ_trop_long", /PDF template field.*too long/i],
    ["Charte inaccessible sur le stockage : indisponible", "charte_stockage_inaccessible", /policy unavailable in storage/i],
    [
      "Le fichier d'origine est réservé à un assistant informatique (utilisez /fichier pour le PDF normalisé)",
      "charte_source_reservee_informatique",
      /original file.*IT assistant.*normalised PDF/i,
    ],
    ["Fichier inaccessible sur le stockage : indisponible", "fichier_stockage_inaccessible", /file unavailable in storage/i],
    ["Fichier trop volumineux (maximum 10 Mo)", "charte_fichier_trop_volumineux", /file is too large/i],
    ["Fichier illisible (base64 invalide)", "fichier_base64_invalide", /unreadable file.*invalid base64/i],
    ["Nom de fichier requis", "nom_fichier_requis", /filename required/i],
    ["Dépôt de la charte impossible : stockage plein", "charte_depot_impossible", /cannot upload policy/i],
    [
      "Renseignez l'e-mail de votre compte (page Comptes) : l'e-mail de test part à cette adresse",
      "mail_destinataire_compte_requis",
      /account's email address.*Accounts page.*test email/i,
    ],
  ];

  for (const [detailFr, code, motifEn] of cas) {
    definirLangue("fr");
    assert.equal(errorText(exCode(detailFr, code)), detailFr);

    definirLangue("en");
    const texteEn = errorText(exCode(detailFr, code));
    assert.notEqual(texteEn, detailFr, `code non traduit : ${code}`);
    assert.match(texteEn, motifEn, `traduction inattendue pour ${code}: ${texteEn}`);
    assert.doesNotMatch(texteEn, /\{\w+\}/, `parametre non interpole dans ${code}`);
    assert.doesNotMatch(texteEn, /[\u2013\u2014]/, `tiret long interdit dans ${code}`);
  }
});
