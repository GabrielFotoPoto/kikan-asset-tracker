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

// Regles fixes de l'ecran d'accueil « Aujourd'hui » (refonte Nuit, lot C1) : actions frequentes par role (refus par
// defaut), cartes d'attention non nulles, phrase de resume deterministe (aucune IA) et etat « Tout est a jour ».
// Module pur sans JSX pour etre verifie directement par node --test.
import { compter } from "./format.js";

export const TITRE_ACCUEIL = "Aujourd'hui";
export const TITRE_DOCUMENT_ACCUEIL = "Aujourd'hui - Kikan";

const entier = (v) => (typeof v === "number" && Number.isFinite(v) && v > 0 ? Math.trunc(v) : 0);

// Actions frequentes proposees sous le champ central selon le role. Chaque destination correspond a une action
// reellement autorisee par le serveur pour ce role ; un role en lecture seule (ou inconnu) ne recoit aucune action.
const ACTIONS_PAR_ROLE = {
  informatique: [
    { cle: "arrivee", libelle: "Préparer une arrivée", vers: "/utilisateurs" },
    { cle: "ticket", libelle: "Ouvrir un ticket", vers: "/tickets?nouveau=1" },
    { cle: "remise", libelle: "Remettre du matériel", vers: "/remises" },
    { cle: "depart", libelle: "Déclarer un départ", vers: "/sorties" },
  ],
  rh: [
    { cle: "arrivee", libelle: "Préparer une arrivée", vers: "/utilisateurs" },
    { cle: "besoin", libelle: "Saisir un besoin", vers: "/besoins" },
    { cle: "depart", libelle: "Déclarer un départ", vers: "/sorties" },
    { cle: "revue", libelle: "Examiner les accès", vers: "/revues" },
  ],
};

export function actionsFrequentesAccueil(role) {
  const liste = ACTIONS_PAR_ROLE[role];
  return liste ? liste.map((a) => ({ ...a })) : [];
}

// Cartes d'attention actives (valeur strictement positive) selon le role. Un tableau vide declenche « Tout est a jour ».
export function cartesAttentionAccueil(role, compteurs = {}) {
  const validations = entier(compteurs.validations);
  const tickets = entier(compteurs.tickets);
  const besoins = entier(compteurs.besoins);
  const retard = entier(compteurs.retard);
  const anomalies = entier(compteurs.anomalies);
  const enDepart = entier(compteurs.enDepart);

  if (role === "informatique") {
    const cartes = [];
    if (validations > 0) {
      cartes.push({
        cle: "valider",
        n: validations,
        label: "À valider",
        court: compter(validations, "validation"),
        aide: "Confirmations proposées par l'assistant en attente de décision",
        action: "Examiner",
        vers: "/a-valider",
        ton: "info",
      });
    }
    if (tickets > 0) {
      cartes.push({
        cle: "tickets",
        n: tickets,
        label: "Nouveaux tickets",
        court: compter(tickets, "nouveau ticket", "nouveaux tickets"),
        aide: "Tickets ouverts en attente de prise en charge",
        action: "Traiter les tickets",
        vers: "/tickets",
        ton: "danger",
      });
    }
    if (besoins > 0) {
      cartes.push({
        cle: "besoins",
        n: besoins,
        label: "Besoins à préparer",
        court: compter(besoins, "besoin à préparer", "besoins à préparer"),
        aide: "Souhaits RH en attente de matériel",
        action: "Préparer",
        vers: "/besoins",
        ton: "info",
      });
    }
    if (retard > 0) {
      cartes.push({
        cle: "retard",
        n: retard,
        label: "Renouvellements en retard",
        court: compter(retard, "renouvellement en retard", "renouvellements en retard"),
        aide: "Échéances dépassées, à arbitrer",
        action: "Voir les échéances",
        vers: "/materiel?vue=renouvellements",
        ton: "attention",
      });
    }
    if (anomalies > 0) {
      cartes.push({
        cle: "anomalies",
        n: anomalies,
        label: "Anomalies d'accès",
        court: compter(anomalies, "anomalie d'accès", "anomalies d'accès"),
        aide: "À traiter dans la revue des accès",
        action: "Ouvrir la revue",
        vers: "/revues",
        ton: "danger",
      });
    }
    return cartes;
  }

  if (role === "rh") {
    const cartes = [];
    if (validations > 0) {
      cartes.push({
        cle: "valider",
        n: validations,
        label: "À valider",
        court: compter(validations, "validation"),
        aide: "Confirmations proposées par l'assistant en attente de décision",
        action: "Examiner",
        vers: "/a-valider",
        ton: "info",
      });
    }
    if (enDepart > 0) {
      cartes.push({
        cle: "departs",
        n: enDepart,
        label: "Départs à suivre",
        court: compter(enDepart, "départ à suivre", "départs à suivre"),
        aide: "Salariés en cours de départ sur votre périmètre",
        action: "Suivre les départs",
        vers: "/sorties",
        ton: "attention",
      });
    }
    if (anomalies > 0) {
      cartes.push({
        cle: "anomalies",
        n: anomalies,
        label: "Anomalies d'accès",
        court: compter(anomalies, "anomalie d'accès", "anomalies d'accès"),
        aide: "À traiter dans la revue des accès",
        action: "Ouvrir la revue",
        vers: "/revues",
        ton: "danger",
      });
    }
    return cartes;
  }

  if (role === "lecture") {
    const cartes = [];
    if (besoins > 0) {
      cartes.push({
        cle: "besoins",
        n: besoins,
        label: "Besoins à préparer",
        court: compter(besoins, "besoin en cours", "besoins en cours"),
        aide: "Souhaits RH en attente de matériel (lecture seule)",
        action: "Consulter",
        vers: "/besoins",
        ton: "info",
      });
    }
    if (anomalies > 0) {
      cartes.push({
        cle: "anomalies",
        n: anomalies,
        label: "Anomalies d'accès",
        court: compter(anomalies, "anomalie d'accès", "anomalies d'accès"),
        aide: "Anomalies relevées sur votre périmètre (lecture seule)",
        action: "Consulter",
        vers: "/revues",
        ton: "danger",
      });
    }
    return cartes;
  }

  return [];
}

// Assemble une liste en francais : "a", "a et b", "a, b et c".
export function listerEnFrancais(elements) {
  const propres = (Array.isArray(elements) ? elements : []).filter(Boolean);
  if (propres.length === 0) return "";
  if (propres.length === 1) return propres[0];
  return `${propres.slice(0, -1).join(", ")} et ${propres[propres.length - 1]}`;
}

// Phrase de resume produite par regles fixes (aucune IA). Vide pendant le chargement ou en cas d'indisponibilite.
export function phraseResumeAccueil(role, attentions = [], { etat = "pret" } = {}) {
  if (etat !== "pret") return "";
  const liste = Array.isArray(attentions) ? attentions : [];
  if (role === "lecture") {
    if (!liste.length) return "Vous consultez Kikan en lecture seule : tout est à jour sur votre périmètre.";
    return "Vous consultez Kikan en lecture seule : aucune action n'est attendue de votre part.";
  }
  if (!liste.length) {
    return "Tout est à jour sur votre périmètre. Vous pouvez préparer la suite sans urgence.";
  }
  if (liste.length === 1) {
    return `Un point demande votre attention : ${liste[0].court}.`;
  }
  return `${liste.length} points demandent votre attention : ${listerEnFrancais(liste.map((c) => c.court))}.`;
}

export function titreSectionAttention(role) {
  return role === "lecture" ? "Pour consulter" : "À traiter";
}

export function texteToutEstAJour(role) {
  if (role === "lecture") {
    return {
      titre: "Tout est à jour",
      phrase: "Aucun point à signaler sur votre périmètre. Les cartes réapparaissent dès qu'un élément mérite votre consultation.",
    };
  }
  return {
    titre: "Tout est à jour",
    phrase: "Aucun point en attente sur votre périmètre. Les cartes réapparaissent dès qu'un élément demande votre attention.",
  };
}
