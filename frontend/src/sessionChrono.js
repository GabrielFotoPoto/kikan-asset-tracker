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

// Logique pure de l'avertissement de fin de session (lot P5-e) : le temps restant vient du serveur (GET /auth/session), jamais
// de l'horloge du navigateur ni du cookie HttpOnly. Aucune prolongation ici : elle ne part que d'un clic (AvertissementSession.jsx).

import { localeActive } from "./i18n.js";

export const CLE_SESSION_EXPIREE = "kikan_session_expiree";
const LECTURE_MAX_MS = 5 * 60 * 1000;

// "attente" : rien a montrer ; "avertir" : boite d'avertissement ; "terminee" : plus de session.
export function phaseSession(etat) {
  if (etat.restant_s <= 0) return "terminee";
  return etat.restant_s <= etat.avertir_avant_s ? "avertir" : "attente";
}

// Prochaine lecture du serveur : au moment de l'avertissement, et au plus 5 minutes plus tard (veille de l'ordinateur,
// prolongation faite dans un autre onglet). Pendant l'avertissement, a l'echeance.
export function delaiAvantProchaineLectureMs(etat) {
  if (phaseSession(etat) === "attente") return Math.min((etat.restant_s - etat.avertir_avant_s) * 1000, LECTURE_MAX_MS);
  return Math.max(etat.restant_s, 0) * 1000;
}

// Attente avant de relire la session apres un echec (reseau coupe, erreur 5xx) : 2 s, doublee a chaque echec, bornee a 30 s,
// pour que la boite ne reste jamais figee sur un temps depasse.
export function delaiReessaiMs(echecs) {
  const n = Number.isFinite(echecs) && echecs > 0 ? Math.floor(echecs) : 1;
  return Math.min(2000 * 2 ** (n - 1), 30_000);
}

export function decompte(secondes) {
  const s = Math.max(0, Math.floor(secondes));
  return s >= 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s} s`;
}

export function heureFin(maintenant, restantS) {
  return new Date(maintenant.getTime() + restantS * 1000).toLocaleTimeString(localeActive(), { hour: "2-digit", minute: "2-digit" });
}

// Message « Session expiree » sur l'ecran de connexion : indicateur propre a l'onglet, lu une seule fois, sans donnee personnelle.
export function marquerSessionExpiree(stockage = globalThis.sessionStorage) {
  try { stockage.setItem(CLE_SESSION_EXPIREE, "1"); } catch { /* stockage indisponible : on perd seulement le message */ }
}

export function consommerSessionExpiree(stockage = globalThis.sessionStorage) {
  try {
    const marque = stockage.getItem(CLE_SESSION_EXPIREE) === "1";
    stockage.removeItem(CLE_SESSION_EXPIREE);
    return marque;
  } catch { return false; }
}
