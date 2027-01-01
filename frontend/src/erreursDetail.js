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

import { t } from "./i18n.js";

// Messages LDAP/SSO dynamiques (lot L25a de #539), reserves aux administrateurs informatique : le serveur renvoie un code
// statique et le detail francais complet. En anglais l'ecran affiche le message traduit puis le detail technique (hote,
// erreur renvoyee), comme en francais. Le code reste sans valeur : les valeurs sont relues dans le detail, au format
// exact fixe par le serveur (backend/app/codes/ldap_admin.py et sso.py, memes motifs).
const FORMATS_DETAIL = {
  ldap_hote_refuse: { motif: /^Hote LDAP refusé \((.*)\) : (.*)$/s, params: ["hote", "erreur"] },
  ldap_annuaire_injoignable: { motif: /^Annuaire LDAP injoignable ou refusé \((.*)\)$/s, params: ["erreur"] },
  ldap_configuration_incomplete_champs: { motif: /^Configuration LDAP incomplète : (.*)$/s, params: ["champs"] },
  sso_microsoft_injoignable: {
    motif: /^Microsoft injoignable ou configuration refusée \((.*?) : (.*)\)$/s, params: ["code", "erreur"],
  },
  sso_test_impossible: { motif: /^Test impossible \((.*)\)$/s, params: ["code"] },
  sso_configuration_incomplete_champs: { motif: /^Configuration incomplète : (.*)$/s, params: ["champs"] },
  sso_activation_impossible: { motif: /^Activation impossible : (.*)$/s, params: ["raisons"] },
  ticket_resolution_appareils_restants_nombre: { motif: /^Appareils restant à traiter : (\d+)\./, params: ["nombre"] },
  journal_occupe_lot_supprimes: {
    motif: /^Journal d'audit occupé : (\d+) document\(s\) déjà supprimé\(s\), relancez pour la suite$/,
    params: ["nombre"],
  },
  journal_occupe_lot_restaures: {
    motif: /^Journal d'audit occupé : (\d+) document\(s\) déjà restauré\(s\), relancez pour la suite$/,
    params: ["nombre"],
  },
  edr_import_plafond_cves_par_machine: {
    motif: /^Plafond de CVE par machine atteint \((\d+)\) : augmentez-le dans Paramétrage > Intégrations > Source EDR \(ou via PUT \/v1\/edr\/reglages\)\.$/,
    params: ["limite"],
  },
  edr_import_plafond_cves_total: {
    motif: /^Plafond total de CVE atteint \((\d+)\) : augmentez-le dans Paramétrage > Intégrations > Source EDR \(ou via PUT \/v1\/edr\/reglages\)\.$/,
    params: ["limite"],
  },
  edr_import_plafond_logiciels_par_machine: {
    motif: /^Plafond de logiciels par machine atteint \((\d+)\) : augmentez-le dans Paramétrage > Intégrations > Source EDR \(ou via PUT \/v1\/edr\/reglages\)\.$/,
    params: ["limite"],
  },
};

// Codes d'erreur d'import CSV EDR qui portent un numero de ligne en fin de detail serveur ("(ligne N).").
const CODES_LIGNE_EDR = new Set([
  "edr_import_trop_de_colonnes",
  "edr_import_trop_de_lignes",
  "edr_import_trop_de_machines",
  "edr_import_cellule_trop_longue",
  "edr_import_formule_interdite",
  "edr_import_id_manquant",
  "edr_import_caractere_controle",
  "edr_import_id_trop_long",
  "edr_import_nom_hote_trop_long",
  "edr_import_date_invalide",
  "edr_import_date_futur",
  "edr_import_machine_conflit",
  "edr_import_trop_de_cves",
  "edr_import_trop_de_logiciels",
]);
const MOTIF_LIGNE_EDR = /\(ligne (\d+)\)\.$/;

// Suite du message traduit : detail technique tiré du detail serveur, ou "" si le format ne correspond pas.
export function suffixeDetailTechnique(code, detail) {
  if (typeof code !== "string") return "";
  if (CODES_LIGNE_EDR.has(code)) {
    const m = MOTIF_LIGNE_EDR.exec(String(detail));
    return m ? t("erreurs.detail.edr_import_ligne", { ligne: m[1] }) : "";
  }
  if (!Object.hasOwn(FORMATS_DETAIL, code)) return "";
  const { motif, params } = FORMATS_DETAIL[code];
  const m = motif.exec(String(detail));
  if (!m) return "";
  return t(`erreurs.detail.${code}`, Object.fromEntries(params.map((nom, i) => [nom, m[i + 1]])));
}
