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
import { CRITICITE_TICKET_LABELS, SECURITE_TICKET_LABELS, STATUT_SALARIE_LABELS, STATUT_TICKET_LABELS } from "./format.js";

export const TONS = ["neutre", "info", "ok", "attention", "danger"];

const STATUTS = {
  materiel: {
    stock: ["En stock", "ok"],
    affecte: ["Affecté", "info"],
    rendu: ["Rendu", "neutre"],
    reforme: ["Réformé", "neutre"],
    non_restitue: ["Non restitué", "danger"],
  },
  besoin: {
    demande: ["Demande", "info"],
    en_preparation: ["En préparation", "attention"],
    satisfait: ["Satisfait", "ok"],
    annule: ["Annulé", "neutre"],
  },
  salarie: {
    prevu: [STATUT_SALARIE_LABELS.prevu, "info"],
    actif: [STATUT_SALARIE_LABELS.actif, "ok"],
    en_depart: [STATUT_SALARIE_LABELS.en_depart, "attention"],
    sorti: [STATUT_SALARIE_LABELS.sorti, "neutre"],
  },
  ticket: {
    nouveau: [STATUT_TICKET_LABELS.nouveau, "info"],
    en_cours: [STATUT_TICKET_LABELS.en_cours, "info"],
    en_attente: [STATUT_TICKET_LABELS.en_attente, "attention"],
    resolu: [STATUT_TICKET_LABELS.resolu, "ok"],
    ferme: [STATUT_TICKET_LABELS.ferme, "neutre"],
    annule: [STATUT_TICKET_LABELS.annule, "neutre"],
  },
  // Support : criticite (le ton ne fait que renforcer le mot) et niveau de securite d'un ticket.
  ticket_criticite: {
    faible: [CRITICITE_TICKET_LABELS.faible, "neutre"],
    moyenne: [CRITICITE_TICKET_LABELS.moyenne, "attention"],
    haute: [CRITICITE_TICKET_LABELS.haute, "danger"],
    critique: [CRITICITE_TICKET_LABELS.critique, "danger"],
  },
  ticket_securite: {
    aucun: [SECURITE_TICKET_LABELS.aucun, "neutre"],
    signale: [SECURITE_TICKET_LABELS.signale, "danger"],
    incident: [SECURITE_TICKET_LABELS.incident, "danger"],
    sans_suite: [SECURITE_TICKET_LABELS.sans_suite, "neutre"],
  },
  // Revue des acces : etat d'une campagne et decision sur un acces.
  revue: {
    en_cours: ["En cours", "info"],
    cloturee: ["Clôturée", "ok"],
  },
  // Cycle de vie : une remise reste en cours tant que du matériel n'est pas revenu ; une charte active est jointe aux remises.
  remise: {
    en_cours: ["En cours", "info"],
    restitue: ["Restituée", "neutre"],
  },
  charte: {
    active: ["Active", "ok"],
    archivee: ["Archivée", "neutre"],
  },
  decision_revue: {
    a_traiter: ["À traiter", "attention"],
    maintenu: ["Maintenu", "ok"],
    a_retirer: ["À retirer", "danger"],
  },
};

// Codes d'un domaine, dans l'ordre de declaration (listes de filtres).
export const codesStatut = (domaine) => Object.keys(STATUTS[domaine] || {});

// { libelle, ton } d'un statut ; un code inconnu reste lisible tel quel, en ton neutre.
export function statut(domaine, code) {
  const connu = STATUTS[domaine]?.[code];
  if (connu) return { libelle: connu[0], ton: connu[1] };
  return { libelle: code ? String(code) : "-", ton: "neutre" };
}
