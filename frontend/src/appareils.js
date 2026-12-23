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

// Appareils d'un ticket de correctif : calculs purs de l'ecran. Le serveur refait tous les controles.

// Memes separateurs que le serveur (correctifs_appareils._SEPARATEURS).
const SEPARATEURS = /[\n\r\t,;]+/;

// Jour de Paris (AAAA-MM-JJ) d'un instant ; le serveur rend ses horodatages en UTC sans fuseau.
export const jourParis = (instant = new Date()) => new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Paris" })
  .format(typeof instant === "string" ? new Date(`${instant}Z`) : instant);

export const nomAppareil = (a) => a.libelle || a.materiel?.identifiant_interne || a.materiel?.numero_serie || "";

// Identifiants colles rapportes aux lignes du ticket : sert a annoncer les nombres avant validation.
export function lignesColees(appareils, texte) {
  const connus = new Map();
  const ajouter = (valeur, id) => {
    const cle = valeur?.toLowerCase();
    if (cle && !connus.has(cle)) connus.set(cle, id);
  };
  for (const champ of ["identifiant_interne", "numero_serie"]) appareils.forEach((a) => ajouter(a.materiel?.[champ], a.id));
  appareils.forEach((a) => ajouter(a.libelle, a.id));

  const ids = new Set();
  const inconnus = [];
  for (const brut of (texte || "").split(SEPARATEURS).map((v) => v.trim()).filter(Boolean)) {
    if (connus.has(brut.toLowerCase())) ids.add(connus.get(brut.toLowerCase()));
    else inconnus.push(brut);
  }
  return { ids, inconnus };
}

export const nombreCorriges = (appareils, echecs) => appareils.filter((a) => a.etat === "a_faire" && !echecs.has(a.id)).length;

// Materiels du parc correspondant au filtre et pas encore sur le ticket. Sans aucun critere : rien (pas tout le parc par megarde).
export function materielsFiltres(materiels, filtre, appareils) {
  const criteres = Object.entries(filtre).filter(([, valeur]) => valeur);
  if (!criteres.length) return [];
  const deja = new Set(appareils.map((a) => a.asset_id));
  return materiels.filter((m) => !deja.has(m.id) && criteres.every(([champ, valeur]) => m[champ] === valeur));
}
