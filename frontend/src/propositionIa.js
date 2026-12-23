/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

// Ce que montre la carte « Proposition de l'IA locale » d'un ticket. Les valeurs proposees viennent du texte d'un mail :
// elles ne sont que du texte, et le serveur reste seul juge de ce qui s'applique.
import { libelleCriticiteTicket } from "./format.js";
import { estFinal } from "./support.js";

const AFFICHE = {
  nature_code: (ticket, p) => [ticket.nature_libelle, p.nature_libelle],
  criticite: (ticket, p) => [libelleCriticiteTicket(ticket.criticite), libelleCriticiteTicket(p.criticite)],
  titre: (ticket, p) => [ticket.titre, p.titre],
};

// Sur un correctif suivi, choisir la criticite enregistre l'importance qui fixe l'echeance : egale a l'actuelle, elle n'est
// pas encore « en place » tant que cette importance n'est pas celle proposee.
const dejaEnPlace = (ticket, champ, propose) =>
  ticket[champ] === propose && !(champ === "criticite" && ticket.correctif && ticket.correctif.importance_choisie !== propose);

export function champsProposes(ticket) {
  const p = ticket.proposition_ia;
  return Object.entries(AFFICHE)
    .filter(([champ]) => p[champ] && !dejaEnPlace(ticket, champ, p[champ]))
    .map(([champ, lire]) => {
      const [actuel, propose] = lire(ticket, p);
      return { champ, actuel, propose };
    });
}

// Le message qui suit la raison ajoute son point : celui d'une raison venue du serveur serait double.
export const raisonSansPoint = (raison) => raison.replace(/[.\s]+$/, "");

export function securiteProposee(ticket) {
  const p = ticket.proposition_ia;
  return p.nature_securite_code && p.nature_securite_code !== ticket.nature_code ? p.nature_securite_libelle : null;
}

// "a_verifier", "indisponible", "appliquee", "ecartee" ou null (aucune carte). Une decision prise reste visible sur un
// ticket clos ; rien n'y est plus a verifier.
export function etatProposition(ticket) {
  const statut = ticket.proposition_ia?.statut;
  if (statut === "appliquee" || statut === "ecartee") return statut;
  if (!statut || estFinal(ticket.statut)) return null;
  if (statut === "indisponible") return statut;
  return champsProposes(ticket).length > 0 || securiteProposee(ticket) ? "a_verifier" : null;
}

export const valeursVues = (ticket, champs) => Object.fromEntries(champs.map((champ) => [champ, ticket[champ] ?? null]));

export function titreRetablissable(ticket) {
  const p = ticket.proposition_ia;
  return !estFinal(ticket.statut) && p.champs_appliques.includes("titre") && ticket.titre === p.titre;
}
