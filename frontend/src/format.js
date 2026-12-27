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

/**
 * Formatage des dates (JJ/MM/AAAA et JJ/MM/AAAA HH:MM) et libelles lisibles des statuts.
 */

import { parLocale } from "./i18n.js";

export const STATUT_TICKET_LABELS = {
  nouveau: "Nouveau",
  en_cours: "En cours",
  en_attente: "En attente",
  resolu: "Résolu",
  ferme: "Fermé",
  annule: "Annulé",
};

export const CRITICITE_TICKET_LABELS = {
  faible: "Faible",
  moyenne: "Moyenne",
  haute: "Haute",
  critique: "Critique",
};

export const SECURITE_TICKET_LABELS = {
  aucun: "Aucun",
  signale: "Signalé",
  incident: "Incident",
  sans_suite: "Sans suite",
};

// Suspicion posee par l'analyse d'un mail (valeurs du serveur : phishing, vol ; « ecartee » est un etat, pas une nature).
export const SUSPICION_TICKET_LABELS = {
  phishing: "Hameçonnage",
  vol: "Vol",
};

export const CANAL_TICKET_LABELS = {
  portail: "Portail",
  it: "IT",
  api: "API",
  email: "E-mail",
};

export const STATUT_SALARIE_LABELS = {
  prevu: "Prévu",
  actif: "Actif",
  en_depart: "En départ",
  sorti: "Sorti",
};

export function libelleStatutTicket(code) {
  return STATUT_TICKET_LABELS[code] || code || "-";
}

export function libelleCriticiteTicket(code) {
  return CRITICITE_TICKET_LABELS[code] || code || "-";
}

export function libelleSuspicion(code) {
  return SUSPICION_TICKET_LABELS[code] || code || "-";
}

export function libelleSecuriteTicket(code) {
  return SECURITE_TICKET_LABELS[code] || code || "-";
}

export function libelleCanalTicket(code) {
  return CANAL_TICKET_LABELS[code] || code || "-";
}

export function libelleStatutSalarie(code) {
  return STATUT_SALARIE_LABELS[code] || code || "-";
}

const pad2 = (n) => String(n).padStart(2, "0");

/**
 * Formate une date ISO (AAAA-MM-JJ) en JJ/MM/AAAA sans decalage de fuseau horaire.
 */
export function formaterDate(val, vide = "-") {
  if (!val) return vide;
  const s = String(val).trim();
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
  if (m) return `${m[3]}/${m[2]}/${m[1]}`;
  return formaterDateHeure(s, vide);
}

/**
 * Formate un horodatage ISO (UTC sans fuseau, espace ou T, ou avec fuseau) en JJ/MM/AAAA HH:MM.
 */
export function formaterDateHeure(val, vide = "-") {
  if (!val) return vide;
  const s = String(val).trim();
  if (!s) return vide;
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return formaterDate(s, vide);
  const normalized = s.includes(" ") && !s.includes("T") ? s.replace(" ", "T") : s;
  const withTz = /[zZ]|[+-]\d{2}:?\d{2}$/.test(normalized) ? normalized : `${normalized}Z`;
  const d = new Date(withTz);
  if (Number.isNaN(d.getTime())) return s;
  return `${pad2(d.getDate())}/${pad2(d.getMonth() + 1)}/${d.getFullYear()} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

/**
 * Jour (JJ/MM/AAAA) d'un horodatage du serveur, dans le fuseau du poste : le tronquer donnerait le jour UTC.
 */
export function formaterJour(val, vide = "-") {
  return formaterDateHeure(val, vide).slice(0, 10);
}

/**
 * Accorde un libelle en francais : singulier pour 0 et 1 (ou -1), pluriel a partir de 2.
 */
export function pluriel(n, singulier, plurielMot = `${singulier}s`) {
  return Math.abs(Number(n) || 0) >= 2 ? plurielMot : singulier;
}

/**
 * Formate un compteur suivi du nom accorde (ex. "0 resultat", "1 resultat", "77 resultats").
 */
export function compter(n, singulier, plurielMot = `${singulier}s`) {
  const nb = Number(n) || 0;
  return `${nb} ${pluriel(nb, singulier, plurielMot)}`;
}

/**
 * Formate une date en toutes lettres dans la langue de l'instance, avec majuscule initiale (ex. « Mercredi 2 decembre 2026 »).
 */
const formateurDateLongue = parLocale((locale) => new Intl.DateTimeFormat(locale, { weekday: "long", day: "numeric", month: "long", year: "numeric" }));
const formateurMontant = parLocale((locale) => new Intl.NumberFormat(locale, { style: "currency", currency: "EUR" }));
const formateurNombre = parLocale((locale) => new Intl.NumberFormat(locale));

export function formaterDateLongue(d = new Date()) {
  const brut = formateurDateLongue().format(d);
  return brut ? brut[0].toUpperCase() + brut.slice(1) : "";
}

/**
 * Formate un montant en euros selon la langue de l'instance (1 234,50 EUR en francais, 1,234.50 en anglais ; la devise ne change pas).
 */
export function formaterMontant(valeur) {
  return formateurMontant().format(valeur);
}

/**
 * Formate un entier selon la langue de l'instance (2 000 en francais, 2,000 en anglais).
 */
export function formaterNombre(valeur) {
  return formateurNombre().format(valeur);
}
