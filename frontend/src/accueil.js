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
import { t, tn } from "./i18n.js";

export const TITRE_ACCUEIL = "Aujourd'hui";
export const TITRE_DOCUMENT_ACCUEIL = "Aujourd'hui - Kikan";
export const titreAccueil = () => t("accueil.titre");
export const titreDocumentAccueil = () => t("accueil.titre_document");

const entier = (v) => (typeof v === "number" && Number.isFinite(v) && v > 0 ? Math.trunc(v) : 0);

// Actions frequentes proposees sous le champ central selon le role. Chaque destination correspond a une action
// reellement autorisee par le serveur pour ce role ; un role en lecture seule (ou inconnu) ne recoit aucune action.
const ACTIONS_PAR_ROLE = {
  informatique: [
    { cle: "arrivee", cleLibelle: "accueil.action.arrivee", vers: "/utilisateurs" },
    { cle: "ticket", cleLibelle: "accueil.action.ticket", vers: "/tickets?nouveau=1" },
    { cle: "remise", cleLibelle: "accueil.action.remise", vers: "/remises" },
    { cle: "depart", cleLibelle: "accueil.action.depart", vers: "/sorties" },
  ],
  rh: [
    { cle: "arrivee", cleLibelle: "accueil.action.arrivee", vers: "/utilisateurs" },
    { cle: "besoin", cleLibelle: "accueil.action.besoin", vers: "/besoins" },
    { cle: "depart", cleLibelle: "accueil.action.depart", vers: "/sorties" },
    { cle: "revue", cleLibelle: "accueil.action.revue", vers: "/revues" },
  ],
};

export function actionsFrequentesAccueil(role) {
  const liste = ACTIONS_PAR_ROLE[role];
  return liste ? liste.map(({ cle, cleLibelle, vers }) => ({ cle, libelle: t(cleLibelle), vers })) : [];
}

// Cartes d'attention actives (valeur strictement positive) selon le role. Un tableau vide declenche « Tout est a jour ».
export function cartesAttentionAccueil(role, compteurs = {}) {
  const validations = entier(compteurs.validations);
  const tickets = entier(compteurs.tickets);
  const besoins = entier(compteurs.besoins);
  const retard = entier(compteurs.retard);
  const anomalies = entier(compteurs.anomalies);
  const enDepart = entier(compteurs.enDepart);
  const avis = entier(compteurs.avis);
  const veilleJours = entier(compteurs.veilleJours);

  if (role === "informatique") {
    const cartes = [];
    if (validations > 0) {
      cartes.push({
        cle: "valider",
        n: validations,
        label: t("accueil.attention.valider.label"),
        court: tn("accueil.attention.valider.court", validations),
        aide: t("accueil.attention.valider.aide"),
        action: t("accueil.attention.valider.action"),
        vers: "/a-valider",
        ton: "info",
      });
    }
    if (tickets > 0) {
      cartes.push({
        cle: "tickets",
        n: tickets,
        label: t("accueil.attention.tickets.label"),
        court: tn("accueil.attention.tickets.court", tickets),
        aide: t("accueil.attention.tickets.aide"),
        action: t("accueil.attention.tickets.action"),
        vers: "/tickets",
        ton: "danger",
      });
    }
    if (avis > 0) {
      cartes.push({
        cle: "avis",
        n: avis,
        label: t("accueil.attention.avis.label"),
        court: tn("accueil.attention.avis.court", avis),
        aide: t("accueil.attention.avis.aide"),
        action: t("accueil.attention.avis.action"),
        vers: "/tickets?vue=avis",
        ton: "info",
      });
    }
    if (veilleJours > 0) {
      cartes.push({
        cle: "veille",
        n: veilleJours,
        valeur: tn("accueil.attention.veille.jours", veilleJours),
        label: t("accueil.attention.veille.label"),
        court: t("accueil.attention.veille.court"),
        aide: t("accueil.attention.veille.aide"),
        action: t("accueil.attention.veille.action"),
        vers: "/tickets?vue=avis",
        ton: "attention",
      });
    }
    if (besoins > 0) {
      cartes.push({
        cle: "besoins",
        n: besoins,
        label: t("accueil.attention.besoins.label"),
        court: tn("accueil.attention.besoins.court", besoins),
        aide: t("accueil.attention.besoins.aide"),
        action: t("accueil.attention.besoins.action"),
        vers: "/besoins",
        ton: "info",
      });
    }
    if (retard > 0) {
      cartes.push({
        cle: "retard",
        n: retard,
        label: t("accueil.attention.retard.label"),
        court: tn("accueil.attention.retard.court", retard),
        aide: t("accueil.attention.retard.aide"),
        action: t("accueil.attention.retard.action"),
        vers: "/materiel?vue=renouvellements",
        ton: "attention",
      });
    }
    if (anomalies > 0) {
      cartes.push({
        cle: "anomalies",
        n: anomalies,
        label: t("accueil.attention.anomalies.label"),
        court: tn("accueil.attention.anomalies.court", anomalies),
        aide: t("accueil.attention.anomalies.aide"),
        action: t("accueil.attention.anomalies.action"),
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
        label: t("accueil.attention.valider.label"),
        court: tn("accueil.attention.valider.court", validations),
        aide: t("accueil.attention.valider.aide"),
        action: t("accueil.attention.valider.action"),
        vers: "/a-valider",
        ton: "info",
      });
    }
    if (enDepart > 0) {
      cartes.push({
        cle: "departs",
        n: enDepart,
        label: t("accueil.attention.departs.label"),
        court: tn("accueil.attention.departs.court", enDepart),
        aide: t("accueil.attention.departs.aide"),
        action: t("accueil.attention.departs.action"),
        vers: "/sorties",
        ton: "attention",
      });
    }
    if (anomalies > 0) {
      cartes.push({
        cle: "anomalies",
        n: anomalies,
        label: t("accueil.attention.anomalies.label"),
        court: tn("accueil.attention.anomalies.court", anomalies),
        aide: t("accueil.attention.anomalies.aide"),
        action: t("accueil.attention.anomalies.action"),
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
        label: t("accueil.attention.besoins.label"),
        court: tn("accueil.attention.besoins_lecture.court", besoins),
        aide: t("accueil.attention.besoins_lecture.aide"),
        action: t("accueil.attention.consulter"),
        vers: "/besoins",
        ton: "info",
      });
    }
    if (anomalies > 0) {
      cartes.push({
        cle: "anomalies",
        n: anomalies,
        label: t("accueil.attention.anomalies.label"),
        court: tn("accueil.attention.anomalies.court", anomalies),
        aide: t("accueil.attention.anomalies_lecture.aide"),
        action: t("accueil.attention.consulter"),
        vers: "/revues",
        ton: "danger",
      });
    }
    return cartes;
  }

  return [];
}

// Assemble une liste dans la langue active : "a", "a et b", "a, b et c".
export function listerEnFrancais(elements) {
  const propres = (Array.isArray(elements) ? elements : []).filter(Boolean);
  if (propres.length === 0) return "";
  if (propres.length === 1) return propres[0];
  return t("accueil.liste_et", { debut: propres.slice(0, -1).join(", "), fin: propres[propres.length - 1] });
}

// Phrase de resume produite par regles fixes (aucune IA). Vide pendant le chargement ou en cas d'indisponibilite.
export function phraseResumeAccueil(role, attentions = [], { etat = "pret" } = {}) {
  if (etat !== "pret") return "";
  const liste = Array.isArray(attentions) ? attentions : [];
  if (role === "lecture") {
    if (!liste.length) return t("accueil.resume.lecture_a_jour");
    return t("accueil.resume.lecture_aucune_action");
  }
  if (!liste.length) {
    return t("accueil.resume.tout_a_jour");
  }
  if (liste.length === 1) {
    return t("accueil.resume.un_point", { element: liste[0].court });
  }
  return t("accueil.resume.plusieurs_points", { n: liste.length, liste: listerEnFrancais(liste.map((c) => c.court)) });
}

export function titreSectionAttention(role) {
  return role === "lecture" ? t("accueil.attention.section_consulter") : t("accueil.attention.section_traiter");
}

export function texteToutEstAJour(role) {
  if (role === "lecture") {
    return {
      titre: t("accueil.tout_a_jour.titre"),
      phrase: t("accueil.tout_a_jour.phrase_lecture"),
    };
  }
  return {
    titre: t("accueil.tout_a_jour.titre"),
    phrase: t("accueil.tout_a_jour.phrase"),
  };
}
