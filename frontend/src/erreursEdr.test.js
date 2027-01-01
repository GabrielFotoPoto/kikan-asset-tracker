/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini).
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

const ex = (detail, code) => new Error(JSON.stringify({ detail, code }));

const CAS_LIGNE_EDR = [
  [
    "Trop de colonnes dans le fichier CSV EDR (ligne 4).",
    "edr_import_trop_de_colonnes",
    "Too many columns in the EDR CSV file. (line 4)",
  ],
  [
    "Trop de lignes dans le fichier CSV EDR (ligne 200001).",
    "edr_import_trop_de_lignes",
    "Too many rows in the EDR CSV file. (line 200001)",
  ],
  [
    "Trop de machines dans le fichier CSV EDR (ligne 20001).",
    "edr_import_trop_de_machines",
    "Too many machines in the EDR CSV file. (line 20001)",
  ],
  [
    "Une cellule du fichier CSV EDR dépasse la taille maximale autorisée (ligne 7).",
    "edr_import_cellule_trop_longue",
    "A cell in the EDR CSV file exceeds the maximum allowed length. (line 7)",
  ],
  [
    "Cellule commençant par une formule interdite (=, +, - ou @) dans le fichier CSV EDR (ligne 12).",
    "edr_import_formule_interdite",
    "Cell starting with a forbidden formula (=, +, - or @) in the EDR CSV file. (line 12)",
  ],
  [
    "Identifiant id_edr ou nom_hote manquant dans le fichier CSV EDR (ligne 3).",
    "edr_import_id_manquant",
    "Missing id_edr or nom_hote in the EDR CSV file. (line 3)",
  ],
  [
    "Identifiant id_edr trop long dans le fichier CSV EDR (ligne 5).",
    "edr_import_id_trop_long",
    "id_edr exceeds maximum length in the EDR CSV file. (line 5)",
  ],
  [
    "Nom d'hôte trop long dans le fichier CSV EDR (ligne 6).",
    "edr_import_nom_hote_trop_long",
    "nom_hote exceeds maximum length in the EDR CSV file. (line 6)",
  ],
  [
    "Date derniere_vue_le illisible dans le fichier CSV EDR (ligne 8).",
    "edr_import_date_invalide",
    "Unreadable derniere_vue_le date in the EDR CSV file. (line 8)",
  ],
  [
    "Date derniere_vue_le dans le futur dans le fichier CSV EDR (ligne 9).",
    "edr_import_date_futur",
    "derniere_vue_le date is in the future in the EDR CSV file. (line 9)",
  ],
  [
    "Champs machine incohérents pour un même id_edr dans le fichier CSV EDR (ligne 10).",
    "edr_import_machine_conflit",
    "Conflicting machine fields for the same id_edr in the EDR CSV file. (line 10)",
  ],
  [
    "Trop de CVE dans le fichier CSV EDR (ligne 11).",
    "edr_import_trop_de_cves",
    "Too many CVEs in the EDR CSV file. (line 11)",
  ],
  [
    "Trop de logiciels dans le fichier CSV EDR (ligne 13).",
    "edr_import_trop_de_logiciels",
    "Too many software entries in the EDR CSV file. (line 13)",
  ],
  [
    "Caractère de contrôle interdit dans id_edr ou nom_hote dans le fichier CSV EDR (ligne 14).",
    "edr_import_caractere_controle",
    "Forbidden control character in id_edr or nom_hote in the EDR CSV file. (line 14)",
  ],
];

test("E2a : en anglais, les erreurs CSV EDR a numero de ligne gardent (line N) sans texte francais ni cellule", () => {
  definirLangue("en");
  for (const [detail, code, attendu] of CAS_LIGNE_EDR) {
    const texte = errorText(ex(detail, code));
    assert.equal(texte, attendu, code);
    assert.doesNotMatch(texte, /\bligne\b/i, code);
    assert.doesNotMatch(texte, /fichier|cellule|interdite|autoris/i, code);
  }
});

test("E2a : en anglais, une erreur EDR sans numero de ligne ne recoit pas de suffixe parasite", () => {
  definirLangue("en");
  assert.equal(
    errorText(ex("Trop de colonnes dans le fichier CSV EDR.", "edr_import_trop_de_colonnes")),
    "Too many columns in the EDR CSV file.",
  );
  assert.equal(
    errorText(ex("Cellule hostile =CMD(ligne 99) dans le fichier", "edr_import_formule_interdite")),
    "Cell starting with a forbidden formula (=, +, - or @) in the EDR CSV file.",
  );
});

test("E2a : en francais, le detail serveur accentue reste affiche tel quel", () => {
  definirLangue("fr");
  for (const [detail, code] of CAS_LIGNE_EDR) {
    assert.equal(errorText(ex(detail, code)), detail, code);
  }
});

const CAS_PLAFOND_PAR_MACHINE_EDR = [
  [
    "Plafond de CVE par machine atteint (500) : augmentez-le dans Paramétrage > Intégrations > Source EDR (ou via PUT /v1/edr/reglages).",
    "edr_import_plafond_cves_par_machine",
    "Per-machine CVE limit reached: increase it in Settings > Integrations > EDR source (or via PUT /v1/edr/reglages). (limit: 500)",
    "500",
  ],
  [
    "Plafond total de CVE atteint (200000) : augmentez-le dans Paramétrage > Intégrations > Source EDR (ou via PUT /v1/edr/reglages).",
    "edr_import_plafond_cves_total",
    "Total CVE limit reached: increase it in Settings > Integrations > EDR source (or via PUT /v1/edr/reglages). (limit: 200000)",
    "200000",
  ],
  [
    "Plafond de logiciels par machine atteint (1500) : augmentez-le dans Paramétrage > Intégrations > Source EDR (ou via PUT /v1/edr/reglages).",
    "edr_import_plafond_logiciels_par_machine",
    "Per-machine software limit reached: increase it in Settings > Integrations > EDR source (or via PUT /v1/edr/reglages). (limit: 1500)",
    "1500",
  ],
];

test("E2a : en anglais, les erreurs de plafond EDR par machine portent la valeur du plafond sans texte francais", () => {
  definirLangue("en");
  for (const [detail, code, attendu, limite] of CAS_PLAFOND_PAR_MACHINE_EDR) {
    const texte = errorText(ex(detail, code));
    assert.equal(texte, attendu, code);
    assert.match(texte, new RegExp(`\\b${limite}\\b`), code);
    assert.doesNotMatch(texte, /Plafond|Paramétrage|Intégrations|augmentez/i, code);
  }
});

test("E2a : en anglais, un detail inattendu sur un code de plafond par machine ne recoit pas de suffixe parasite", () => {
  definirLangue("en");
  assert.equal(
    errorText(ex("Message inattendu (999)", "edr_import_plafond_cves_par_machine")),
    "Per-machine CVE limit reached: increase it in Settings > Integrations > EDR source (or via PUT /v1/edr/reglages).",
  );
  assert.equal(
    errorText(ex("Message inattendu (999)", "edr_import_plafond_cves_total")),
    "Total CVE limit reached: increase it in Settings > Integrations > EDR source (or via PUT /v1/edr/reglages).",
  );
  assert.equal(
    errorText(ex("Message inattendu (999)", "edr_import_plafond_logiciels_par_machine")),
    "Per-machine software limit reached: increase it in Settings > Integrations > EDR source (or via PUT /v1/edr/reglages).",
  );
});

test("E2a : en francais, les erreurs de plafond EDR par machine gardent le detail serveur tel quel", () => {
  definirLangue("fr");
  for (const [detail, code] of CAS_PLAFOND_PAR_MACHINE_EDR) {
    assert.equal(errorText(ex(detail, code)), detail, code);
  }
});
