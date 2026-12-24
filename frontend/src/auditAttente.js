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
 */

import { t, tn } from "./i18n.js";

// Le serveur date en UTC (`2027-01-12T09:12:00Z`) : lu tel quel, sans conversion dans le fuseau du poste.
const DATE_UTC = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}:\d{2}):\d{2}(?:\.\d+)?Z$/;

// Toute autre valeur rend null : mieux vaut une phrase sans date qu'une heure faussement dite UTC ou une page en erreur.
function dateUtc(valeur) {
  const lue = DATE_UTC.exec(valeur ?? "");
  if (!lue) return null;
  const [, annee, mois, jour, heure] = lue;
  return { date: `${jour}/${mois}/${annee}`, heure: `${heure} UTC` };
}

function bandeauPertes({ perdues, derniere_perte: dernierePerte, en_attente: enAttente }) {
  const date = dateUtc(dernierePerte);
  return {
    cle: "perdues", ton: "danger", role: "alert",
    titre: tn("exploitation.attente.perdues_titre", perdues),
    texte: date ? tn("exploitation.attente.perdues_texte", perdues, date) : tn("exploitation.attente.perdues_texte_sans_date", perdues),
    aFaire: t("exploitation.attente.perdues_a_faire"),
    // Au-dela de zero, le nombre en attente est dit par son propre bandeau : une seule fois a l'ecran.
    note: enAttente > 0 ? null : t("exploitation.attente.aucune_en_attente"),
  };
}

function bandeauAlterees({ alterees }) {
  return {
    cle: "alterees", ton: "danger", role: "alert",
    titre: tn("exploitation.attente.alterees_titre", alterees),
    texte: tn("exploitation.attente.alterees_texte", alterees),
    aFaire: t("exploitation.attente.alterees_a_faire"),
    note: null,
  };
}

function bandeauAttente({ en_attente: enAttente, plus_ancienne: plusAncienne }) {
  const date = dateUtc(plusAncienne);
  const phraseDate = date && tn("exploitation.attente.attente_date", enAttente, date);
  return {
    cle: "attente", ton: "info", role: "status",
    titre: tn("exploitation.attente.attente_titre", enAttente),
    texte: [phraseDate, tn("exploitation.attente.attente_texte", enAttente)].filter(Boolean).join(" "),
    aFaire: t("exploitation.attente.attente_a_faire"),
    note: null,
  };
}

/** Bandeaux de la file d'attente du journal (`attente` de GET /audit/integrite), un par cause, les plus graves d'abord. */
export function alertesAttente(attente) {
  if (!attente) return [];
  return [
    attente.perdues > 0 && bandeauPertes(attente),
    attente.alterees > 0 && bandeauAlterees(attente),
    attente.en_attente > 0 && bandeauAttente(attente),
  ].filter(Boolean);
}
