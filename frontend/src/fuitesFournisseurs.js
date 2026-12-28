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

// Regles pures de la veille fuites fournisseurs (lot FB.4) : testees par node --test sans JSX.
import { t } from "./i18n.js";

export const NIVEAUX_FUITE = ["confirmed", "confirmed_provider", "credible", "potential_provider", "non_confirme"];

const CODES_ACTIONS = new Set([
  "contacter_fournisseur",
  "verifier_donnees",
  "renouveler_acces",
  "prevenir_hameconnage",
  "saisir_dpo",
]);

export function nomTropCourt(nom, aliasList = []) {
  const valeurs = [nom, ...(Array.isArray(aliasList) ? aliasList : [])];
  return valeurs.some((v) => {
    const s = String(v || "").trim();
    return s.length > 0 && s.length <= 3;
  });
}

export function suggestionsRestantes(total, affichees) {
  const tVal = Number(total) || 0;
  const aVal = Number(affichees) || 0;
  return tVal > aVal ? tVal - aVal : 0;
}

export function etatBandeauxVeille(veille) {
  if (!veille || typeof veille !== "object") return null;
  const ignorees = typeof veille.ignorees === "number" && veille.ignorees >= 0 ? veille.ignorees : 0;
  const entreesIllisibles = typeof veille.entrees_illisibles === "number" && veille.entrees_illisibles > 0
    ? veille.entrees_illisibles : 0;
  return {
    desactivee: !veille.active,
    alertePanne: Boolean(veille.alerte_panne || veille.erreur),
    erreur: veille.erreur || null,
    derniereErreurLe: veille.derniere_erreur_le || null,
    entreesManquees: Boolean(veille.entrees_manquees),
    entreesManqueesDepuis: veille.entrees_manquees_depuis || null,
    entreesManqueesDetecteLe: veille.entrees_manquees_detecte_le || null,
    derniereLecture: veille.derniere_lecture || null,
    intervalleHeures: veille.intervalle_heures ?? 6,
    ignorees,
    entreesIllisibles,
    sourceUrl: veille.source_url || "",
  };
}

export function parserAlias(texte) {
  const vus = new Set();
  const resultat = [];
  for (const morceau of String(texte || "").split(/[,;\r\n]/)) {
    const propre = morceau.trim();
    if (!propre) continue;
    const cle = propre.toLowerCase();
    if (vus.has(cle)) continue;
    vus.add(cle);
    resultat.push(propre);
  }
  return resultat;
}

export function libelleActionTicket(code) {
  const c = String(code || "").trim();
  if (!c) return "";
  return CODES_ACTIONS.has(c) ? t(`fuites.ticket.action.${c}`) : c;
}

export function messageCreationTicket(reponse) {
  const ticketId = reponse?.ticket_id;
  const dejaCree = Boolean(reponse?.deja_cree);
  return {
    ticketId,
    dejaCree,
    texte: dejaCree ? t("fuites.propositions.ticket_existant") : t("fuites.propositions.ticket_cree"),
  };
}

export function sansReglagesInchanges(enregistre, saisie) {
  if (!enregistre || !saisie) return {};
  const diff = {};
  for (const [cle, valeur] of Object.entries(saisie)) {
    if (valeur !== enregistre[cle]) diff[cle] = valeur;
  }
  return diff;
}
