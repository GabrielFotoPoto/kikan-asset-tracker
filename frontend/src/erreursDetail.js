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
};

// Suite du message traduit : detail technique tiré du detail serveur, ou "" si le format ne correspond pas.
export function suffixeDetailTechnique(code, detail) {
  if (typeof code !== "string" || !Object.hasOwn(FORMATS_DETAIL, code)) return "";
  const { motif, params } = FORMATS_DETAIL[code];
  const m = motif.exec(String(detail));
  if (!m) return "";
  return t(`erreurs.detail.${code}`, Object.fromEntries(params.map((nom, i) => [nom, m[i + 1]])));
}
