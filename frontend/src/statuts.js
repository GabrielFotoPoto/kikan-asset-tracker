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

// Statuts affiches en badge (composant BadgeStatut) : un libelle lisible et un ton de la charte. Le ton n'est qu'un
// renfort visuel : le libelle porte toujours l'information (WCAG 1.4.1).
import { t } from "./i18n.js";

export const TONS = ["neutre", "info", "ok", "attention", "danger"];

const STATUTS = {
  materiel: {
    stock: ["materiel.statut.materiel.stock", "ok"],
    affecte: ["materiel.statut.materiel.affecte", "info"],
    rendu: ["materiel.statut.materiel.rendu", "neutre"],
    reforme: ["materiel.statut.materiel.reforme", "neutre"],
    non_restitue: ["materiel.statut.materiel.non_restitue", "danger"],
  },
  besoin: {
    demande: ["materiel.statut.besoin.demande", "info"],
    en_preparation: ["materiel.statut.besoin.en_preparation", "attention"],
    satisfait: ["materiel.statut.besoin.satisfait", "ok"],
    annule: ["materiel.statut.besoin.annule", "neutre"],
  },
  salarie: {
    prevu: ["materiel.statut.salarie.prevu", "info"],
    actif: ["materiel.statut.salarie.actif", "ok"],
    en_depart: ["materiel.statut.salarie.en_depart", "attention"],
    sorti: ["materiel.statut.salarie.sorti", "neutre"],
  },
  ticket: {
    nouveau: ["materiel.statut.ticket.nouveau", "info"],
    en_cours: ["materiel.statut.ticket.en_cours", "info"],
    en_attente: ["materiel.statut.ticket.en_attente", "attention"],
    resolu: ["materiel.statut.ticket.resolu", "ok"],
    ferme: ["materiel.statut.ticket.ferme", "neutre"],
    annule: ["materiel.statut.ticket.annule", "neutre"],
  },
  // Support : criticite (le ton ne fait que renforcer le mot) et niveau de securite d'un ticket.
  ticket_criticite: {
    faible: ["materiel.statut.ticket_criticite.faible", "neutre"],
    moyenne: ["materiel.statut.ticket_criticite.moyenne", "attention"],
    haute: ["materiel.statut.ticket_criticite.haute", "danger"],
    critique: ["materiel.statut.ticket_criticite.critique", "danger"],
  },
  ticket_securite: {
    aucun: ["materiel.statut.ticket_securite.aucun", "neutre"],
    signale: ["materiel.statut.ticket_securite.signale", "danger"],
    incident: ["materiel.statut.ticket_securite.incident", "danger"],
    sans_suite: ["materiel.statut.ticket_securite.sans_suite", "neutre"],
  },
  // Revue des acces : etat d'une campagne et decision sur un acces.
  revue: {
    en_cours: ["materiel.statut.revue.en_cours", "info"],
    cloturee: ["materiel.statut.revue.cloturee", "ok"],
  },
  // Cycle de vie : une remise reste en cours tant que du matériel n'est pas revenu ; une charte active est jointe aux remises.
  remise: {
    en_cours: ["materiel.statut.remise.en_cours", "info"],
    restitue: ["materiel.statut.remise.restitue", "neutre"],
  },
  charte: {
    active: ["materiel.statut.charte.active", "ok"],
    archivee: ["materiel.statut.charte.archivee", "neutre"],
  },
  decision_revue: {
    a_traiter: ["materiel.statut.decision_revue.a_traiter", "attention"],
    maintenu: ["materiel.statut.decision_revue.maintenu", "ok"],
    a_retirer: ["materiel.statut.decision_revue.a_retirer", "danger"],
  },
};

// Codes d'un domaine, dans l'ordre de declaration (listes de filtres).
export const codesStatut = (domaine) => Object.keys(STATUTS[domaine] || {});

// { libelle, ton } d'un statut ; un code inconnu reste lisible tel quel, en ton neutre.
export function statut(domaine, code) {
  const connu = STATUTS[domaine]?.[code];
  if (connu) return { libelle: t(connu[0]), ton: connu[1] };
  return { libelle: code ? String(code) : "-", ton: "neutre" };
}
