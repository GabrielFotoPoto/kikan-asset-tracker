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

export const JOURS_SORTIS_RECENTS = 90;
const MS_PAR_JOUR = 86400000;

const cmpNom = (a, b) =>
  String(a.nom || "").localeCompare(String(b.nom || ""), "fr")
  || String(a.prenom || "").localeCompare(String(b.prenom || ""), "fr");

function dateUtcMs(val) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(val || "").trim());
  if (!m) return null;
  const [, an, mois, jour] = m.map(Number);
  const ms = Date.UTC(an, mois - 1, jour);
  const v = new Date(ms);
  if (v.getUTCFullYear() !== an || v.getUTCMonth() !== mois - 1 || v.getUTCDate() !== jour) return null;
  return ms;
}

/**
 * Indique si un salarie au statut "sorti" a une date de sortie connue et vieille d'au plus `jours` jours (90 par defaut).
 */
export function estSortiRecent(u, { jours = JOURS_SORTIS_RECENTS, aujourdhui = new Date() } = {}) {
  if (!u || u.statut !== "sorti") return false;
  const sortieMs = dateUtcMs(u.date_sortie);
  if (sortieMs === null) return false;
  const refMs = Date.UTC(aujourdhui.getUTCFullYear(), aujourdhui.getUTCMonth(), aujourdhui.getUTCDate());
  return (refMs - sortieMs) / MS_PAR_JOUR <= jours;
}

/**
 * Filtre et trie les "Departs a suivre" du tableau de bord :
 * - par defaut (statut = "en_depart") : salaries en_depart uniquement, par date_sortie croissante (sans date en fin) ;
 * - statut = "sorti" : salaries sorti avec date_sortie d'au plus joursRecents jours (90), par date_sortie decroissante ;
 * - statut = "tous" : en_depart d'abord, puis sortis recents.
 * parDate faux (role lecture, qui ne recoit pas la date de sortie) : tri par nom puis prenom.
 */
export function trierDeparts(users, {
  parDate = true, statut = "en_depart", joursRecents = JOURS_SORTIS_RECENTS, aujourdhui = new Date(),
} = {}) {
  const garde = (u) => {
    if (statut === "en_depart") return u.statut === "en_depart";
    if (statut === "sorti") return estSortiRecent(u, { jours: joursRecents, aujourdhui });
    if (statut === "tous") return u.statut === "en_depart" || estSortiRecent(u, { jours: joursRecents, aujourdhui });
    return false;
  };
  return (users || [])
    .filter(garde)
    .sort((a, b) => {
      if (a.statut !== b.statut) return a.statut === "en_depart" ? -1 : 1;
      if (!parDate) return cmpNom(a, b);
      const da = a.date_sortie || "";
      const db = b.date_sortie || "";
      if (da !== db) {
        if (!da) return 1;
        if (!db) return -1;
        return a.statut === "en_depart" ? da.localeCompare(db) : db.localeCompare(da);
      }
      return cmpNom(a, b);
    });
}

/**
 * Separe les departs du tableau de bord en deux listes : enDepart et sortisRecents (fenetre de 90 jours).
 * Pour le role lecture (parDate = false, sans date de sortie), sortisRecents reste vide.
 */
export function separerDeparts(users, { parDate = true, joursRecents = JOURS_SORTIS_RECENTS, aujourdhui = new Date() } = {}) {
  return {
    enDepart: trierDeparts(users, { parDate, statut: "en_depart" }),
    sortisRecents: parDate ? trierDeparts(users, { parDate: true, statut: "sorti", joursRecents, aujourdhui }) : [],
  };
}

