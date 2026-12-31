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

// Logique pure de l'encadre "Propositions de la source EDR (a valider)" sur un ticket de correctif (lot E3b).

export const PAR_PAGE_DEFAUT = 50;

export const MOTIFS_TRONCATURE_CONNUS = [
  "avis_certfr_tronque",
  "caracteres_produit_avis",
  "produits_avis",
  "logiciels_distincts",
  "duree_evaluation",
  "comparaisons_produits",
];

export const MOTIFS_IGNORE_CONNUS = [
  "deja_sur_ticket",
  "ambiguite",
  "non_disponible",
  "non_evaluee",
];

export function estPropositionCochable(proposition) {
  if (!proposition) return false;
  return !proposition.deja_sur_ticket && proposition.statut_kikan !== "ambiguite";
}

export function idsCochablesVisibles(propositions) {
  if (!Array.isArray(propositions)) return [];
  return propositions.filter(estPropositionCochable).map((p) => p.machine_edr_id);
}

export function tousVisiblesCoches(propositions, selection) {
  const cochables = idsCochablesVisibles(propositions);
  if (!cochables.length || !(selection instanceof Set)) return false;
  return cochables.every((id) => selection.has(id));
}

export function basculerSelectionVisible(propositions, selection) {
  const suivant = new Set(selection instanceof Set ? selection : []);
  const cochables = idsCochablesVisibles(propositions);
  if (!cochables.length) return suivant;
  const toutCoche = cochables.every((id) => suivant.has(id));
  for (const id of cochables) {
    if (toutCoche) suivant.delete(id);
    else suivant.add(id);
  }
  return suivant;
}

export function basculerSelectionLigne(selection, machineEdrId) {
  const suivant = new Set(selection instanceof Set ? selection : []);
  if (suivant.has(machineEdrId)) suivant.delete(machineEdrId);
  else suivant.add(machineEdrId);
  return suivant;
}

export function resumerIgnores(ignores) {
  if (!Array.isArray(ignores) || !ignores.length) return [];
  const comptes = new Map();
  for (const item of ignores) {
    const motif = item?.motif || "non_disponible";
    comptes.set(motif, (comptes.get(motif) || 0) + 1);
  }
  return Array.from(comptes.entries()).map(([motif, nombre]) => ({ motif, nombre }));
}

export function totalPourFiltre(donnees, niveau) {
  if (!donnees) return 0;
  if (niveau === "concerne_cve") return Number(donnees.nb_concerne_cve || 0);
  if (niveau === "a_verifier_produit") return Number(donnees.nb_a_verifier_produit || 0);
  return Number(donnees.total_propositions || 0);
}

export function plageAffichage(page, parPage, total) {
  if (!total || total <= 0) return { debut: 0, fin: 0 };
  const p = Math.max(1, Number(page || 1));
  const pp = Math.max(1, Number(parPage || PAR_PAGE_DEFAUT));
  const debut = (p - 1) * pp + 1;
  const fin = Math.min(total, p * pp);
  return { debut: Math.min(debut, total), fin };
}

export function construireUrlPropositions(ticketId, { page = 1, parPage = PAR_PAGE_DEFAUT, niveau = "" } = {}) {
  const params = new URLSearchParams();
  params.set("page", String(page));
  params.set("par_page", String(parPage));
  if (niveau === "concerne_cve" || niveau === "a_verifier_produit") {
    params.set("niveau", niveau);
  }
  return `/tickets/${ticketId}/correctif/propositions-edr?${params.toString()}`;
}

export function reinitialiserErreurAjoutSiSucces(errAjout, succes) {
  return succes ? null : errAjout;
}

export function estPremierChargementPropositions(donnees, etat) {
  return donnees === null && etat === "chargement";
}

export function cleVidePropositionsEdr(donnees, niveau) {
  if (niveau === "concerne_cve" && donnees?.etat_cves === "non_lue") {
    return "tickets.edr.vide_cves_non_lues";
  }
  if (niveau === "a_verifier_produit" && donnees?.etat_logiciels === "non_lue") {
    return "tickets.edr.vide_logiciels_non_lus";
  }
  return "tickets.edr.vide";
}
