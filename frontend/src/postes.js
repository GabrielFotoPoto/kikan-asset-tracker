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

// Postes (lot 0b-2) : regles d'affichage et de saisie, memes regles que le serveur (backend/app/postes.py), qui reste seul juge.
import { sansAccent } from "./glpiSelection.js";

export const MAX_CODE = 30;
export const MAX_LIBELLE = 100;
export const MAX_ALIAS = 50;
export const MAX_NB_ALIAS = 20;

// Cle de comparaison : sans accents, sans casse, espaces reduits.
export const cle = (v) => sansAccent(v).split(/\s+/).filter(Boolean).join(" ");

// Code propose depuis le libelle : majuscules sans accents, mots relies par "-", 30 caracteres au plus.
export function proposerCode(libelle) {
  const code = sansAccent(libelle).toUpperCase().replace(/[^A-Z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  return code.slice(0, MAX_CODE).replace(/-+$/, "");
}

export const codeValide = (code) => /^[A-Z0-9][A-Z0-9-]{0,29}$/.test(code || "");

// Alias saisis separes par des virgules : espaces reduits, vides et doublons (sans accents ni casse) retires.
export function lireAlias(texte) {
  const vus = new Set();
  const alias = [];
  for (const brut of String(texte || "").split(",")) {
    const a = brut.split(/\s+/).filter(Boolean).join(" ");
    if (a && !vus.has(cle(a))) {
      vus.add(cle(a));
      alias.push(a);
    }
  }
  return alias;
}

export const ecrireAlias = (alias) => (alias || []).join(", ");

// Recherche sur code, libelle et alias (sans accents ni casse) ; les postes desactives seulement sur demande.
export function filtrerPostes(postes, recherche, avecDesactives) {
  const q = cle(recherche);
  return (postes || []).filter((p) => (avecDesactives || p.actif)
    && (!q || [p.code, p.libelle, ...(p.alias || [])].some((v) => cle(v).includes(q))));
}

// Texte de la confirmation d'un changement de code : nombre de salaries concernes et devenir de l'ancien code.
export function messageChangementCode({ ancien, nouveau, salaries }) {
  const qui = salaries === 0 ? "Aucun salarié n'est rattaché à ce poste."
    : salaries === 1 ? "1 salarié rattaché sera mis à jour."
      : `${salaries} salariés rattachés seront mis à jour.`;
  return `Le code ${ancien} deviendra ${nouveau}. ${qui} L'ancien code restera reconnu comme alias `
    + "(API, imports, script AD) ; les outils qui l'utilisent devront passer au nouveau code.";
}

// Fiche salarie : choix proposes (postes actifs filtres, sans accents ni casse) ; le poste actuel reste affiche
// meme s'il a ete desactive depuis, pour ne pas l'effacer en enregistrant la fiche.
export function optionsPoste(postes, filtre, codeActuel) {
  const q = cle(filtre);
  const actifs = (postes || []).filter((p) => p.actif
    && (!q || p.code === codeActuel || [p.code, p.libelle, ...(p.alias || [])].some((v) => cle(v).includes(q))));
  const actuel = (postes || []).find((p) => p.code === codeActuel);
  const options = actifs.map((p) => ({ code: p.code, libelle: p.libelle }));
  if (codeActuel && !actifs.some((p) => p.code === codeActuel)) {
    options.unshift({ code: codeActuel, libelle: actuel ? `${actuel.libelle} (désactivé)` : codeActuel });
  }
  return options;
}

// Libelle a afficher pour un code de poste (liste des salaries) : "-" si aucun, "(desactive)" si le poste l'est.
export function libellePoste(postes, code) {
  if (!code) return "-";
  const p = (postes || []).find((x) => x.code === code);
  if (!p) return code;
  return p.actif ? p.libelle : `${p.libelle} (désactivé)`;
}

// --- Demandes d'ajout de poste ---

export const MAX_MOTIF = 200;
export const AVERTISSEMENT_MOTIF = "Ne pas indiquer de nom de salarié ni aucune information personnelle : "
  + "décrivez le besoin (nouvelle activité, nouveau site...), pas la personne.";
export const STATUTS_DEMANDE = { en_attente: "en attente", acceptee: "acceptée", refusee: "refusée", annulee: "annulée" };

// Le demandeur peut retirer sa demande tant qu'elle n'est pas traitee (elle ne compte alors plus dans son plafond).
export const annulable = (demande) => demande?.statut === "en_attente";

// Poste actif qui porte deja ce libelle (libelle, code ou alias, sans accents ni casse) : la demande serait refusee (409).
export function posteExistant(postes, libelle) {
  const q = cle(libelle);
  if (!q) return null;
  return (postes || []).find((p) => p.actif && [p.code, p.libelle, ...(p.alias || [])].some((v) => cle(v) === q)) || null;
}

// Demande en attente du meme libelle parmi celles connues de l'ecran (les siennes, ou toutes pour l'informatique).
export const demandeEnAttente = (demandes, libelle) =>
  (demandes || []).find((d) => d.statut === "en_attente" && cle(d.libelle_propose) === cle(libelle)) || null;

export const compteurMotif = (texte) => `${(texte || "").length} / ${MAX_MOTIF}`;

// --- Import CSV ---

export const EXEMPLE_CSV = "code;libelle;alias\nCOMPTABLE;Comptable;Comptable général\nCONDUCTEUR-ENGINS;Conducteur d'engins;Cariste";

// Texte d'une ligne du rapport d'import (simulation ou import reel).
export function resultatImport(ligne) {
  if (ligne.resultat === "a_creer") return "à créer";
  if (ligne.resultat === "cree") return "créé";
  if (ligne.resultat === "ignore") return "déjà présent, ignoré";
  return `refusé : ${ligne.message || "ligne invalide"}`;
}

// Nombre de postes que l'import reel creerait (bouton « Importer N poste(s) »).
export const aCreer = (rapport) => (rapport && rapport.simulation ? rapport.resume.a_creer || 0 : 0);
