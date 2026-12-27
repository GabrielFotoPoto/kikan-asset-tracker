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

import { t } from "./i18n.js";

export const LIMITE_DEPARTS_ACCUEIL = 50;

const entier = (v) => (typeof v === "number" && Number.isFinite(v) && v >= 0 ? Math.trunc(v) : 0);

/**
 * Pourcentage (0..100) d'un anneau de ratio du tableau de bord, calcule dans le navigateur a partir des nombres agreges.
 * Renvoie null quand le total est nul (aucun anneau affiche).
 */
export function pourcentageAnneau(part, total) {
  const den = entier(total);
  if (den <= 0) return null;
  const num = entier(part);
  return Math.min(100, Math.max(0, (num * 100) / den));
}

/**
 * Etat explicite du tableau de bord : "pret", "indisponible" ou "chargement".
 * Evite d'afficher des zeros ou "Aucun depart" tant que la reponse serveur n'est pas disponible.
 */
export function etatAccueil(donnees, erreur) {
  if (donnees && typeof donnees === "object") return "pret";
  if (erreur) return "indisponible";
  return "chargement";
}

/**
 * Normalise la reponse de GET /accueil pour le tableau de bord, sans jamais inventer les cles omises par le serveur
 * (notamment sortis_recents et sortis_recents_total absents pour le role lecture). Renvoie null tant que donnees est absent.
 */
export function normaliserAccueil(donnees, { avecDate = true } = {}) {
  if (!donnees || typeof donnees !== "object") return null;
  const u = donnees.utilisateurs || {};
  const a = donnees.actifs || {};
  const c = donnees.compteurs || {};
  const d = donnees.departs || {};
  const joursSortisRecents = avecDate && Number.isInteger(d.jours_sortis_recents) && d.jours_sortis_recents > 0
    ? d.jours_sortis_recents
    : null;
  const enDepart = Array.isArray(d.en_depart) ? d.en_depart : [];
  const enDepartTotal = typeof d.en_depart_total === "number" ? entier(d.en_depart_total) : enDepart.length;
  const sortisRecents = avecDate && Array.isArray(d.sortis_recents) ? d.sortis_recents : [];
  const sortisRecentsTotal = avecDate
    ? (typeof d.sortis_recents_total === "number" ? entier(d.sortis_recents_total) : sortisRecents.length)
    : 0;
  return {
    utilisateurs: {
      total: entier(u.total),
      enDepart: entier(u.en_depart),
    },
    actifs: {
      total: entier(a.total),
      affecte: entier(a.affecte),
      stock: entier(a.stock),
    },
    compteurs: {
      besoins: typeof c.besoins === "number" && Number.isFinite(c.besoins) ? c.besoins : undefined,
      anomalies: typeof c.anomalies === "number" && Number.isFinite(c.anomalies) ? c.anomalies : undefined,
      retard: typeof c.retard === "number" && Number.isFinite(c.retard) ? c.retard : undefined,
      arrivees: typeof c.arrivees === "number" && Number.isFinite(c.arrivees) ? c.arrivees : undefined,
      departs: typeof c.departs === "number" && Number.isFinite(c.departs) ? c.departs : undefined,
    },
    departs: {
      limite: typeof d.limite === "number" && d.limite > 0 ? Math.trunc(d.limite) : LIMITE_DEPARTS_ACCUEIL,
      joursSortisRecents,
      enDepart,
      enDepartTotal,
      sortisRecents,
      sortisRecentsTotal,
    },
  };
}

/**
 * Mention courte quand une liste de departs du tableau de bord est tronquee a la limite serveur (50 lignes).
 * Preciser l'ordre (ex. "du plus proche au plus lointain") leve toute ambiguite sur "premiers".
 * Renvoie null si toutes les lignes sont affichees (aucun changement de rendu).
 */
export function texteTroncatureDeparts(affiches, total, { ordre = "" } = {}) {
  const nbAffiches = entier(affiches);
  const nbTotal = entier(total);
  if (nbTotal <= nbAffiches) return null;
  return ordre
    ? t("parcours.departs.troncature_ordre", { affiches: nbAffiches, ordre, total: nbTotal })
    : t("parcours.departs.troncature", { affiches: nbAffiches, total: nbTotal });
}
