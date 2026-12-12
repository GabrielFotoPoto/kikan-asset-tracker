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

// Logique pure des parcours guides en etapes (arrivee et depart), sans dependance React.
import { formaterDate, formaterDateHeure } from "./format.js";
import { t } from "./i18n.js";

export const QUI_LIBELLES = {
  get rh() { return t("parcours.qui.rh"); },
  get informatique() { return t("parcours.qui.informatique"); },
  get rh_ou_informatique() { return t("parcours.qui.rh_ou_informatique"); },
};

export const ETAT_LIBELLES = {
  get fait() { return t("parcours.etat.fait"); },
  get courante() { return t("parcours.etat.courante"); },
  get en_cours() { return t("parcours.etat.courante"); },
  get a_venir() { return t("parcours.etat.a_venir"); },
  get a_faire() { return t("parcours.etat.a_venir"); },
  get sans_objet() { return t("parcours.etat.sans_objet"); },
};

export const MOTIFS_NON_RESTITUTION = [
  { code: "perte", get label() { return t("parcours.motif.perte"); } },
  { code: "vol", get label() { return t("parcours.motif.vol"); } },
  { code: "refus_de_restituer", get label() { return t("parcours.motif.refus_de_restituer"); } },
  { code: "salarie_injoignable", get label() { return t("parcours.motif.salarie_injoignable"); } },
  { code: "autre", get label() { return t("parcours.motif.autre"); } },
];

export function libelleMotif(code) {
  const m = MOTIFS_NON_RESTITUTION.find((x) => x.code === code);
  return m ? m.label : (code || "");
}

// Libelle d'etat lu par les lecteurs d'ecran (en complement de la puce aria-hidden et de la couleur).
export function libelleEtatEtape(etat, courante = false) {
  if (courante && etat !== "fait") return t("parcours.etat.courante");
  return ETAT_LIBELLES[etat] || String(etat || "");
}

// Qui peut agir : les etapes de l'informatique lui sont reservees ; celles des RH ou mixtes sont ouvertes aux RH et a l'informatique.
// Si le serveur fournit deja le booleen `autorise` dans `prochaine_action`, il fait foi.
export function peutAgir(actionOuQui, role) {
  if (actionOuQui && typeof actionOuQui === "object") {
    if (typeof actionOuQui.autorise === "boolean") return actionOuQui.autorise;
    return peutAgir(actionOuQui.qui, role);
  }
  if (!actionOuQui || !role) return false;
  return actionOuQui === "informatique"
    ? role === "informatique"
    : role === "rh" || role === "informatique";
}

// Declenche l'action de l'encart : priorite a action_id (action locale), sinon navigation vers une cible non vide.
export function declencherAction(action, { onAction, onNaviguer } = {}) {
  if (!action) return;
  if (action.action_id && typeof onAction === "function") {
    onAction(action.action_id);
  } else if (typeof action.vers === "string" && action.vers.length > 0 && typeof onNaviguer === "function") {
    onNaviguer(action.vers);
  }
}

// Etat de la pastille d'en-tete d'un parcours. `action` : prochaine action du serveur ; une action locale (action_id) encore a faire
// (cloture du depart) empeche d'afficher « termine ».
export function resumeParcours(etapes = [], etapeCourante = null, reserves = [], action = null) {
  const liste = Array.isArray(etapes) ? etapes : [];
  const indice = etapeCourante ? liste.findIndex((e) => e.cle === etapeCourante) : -1;
  if (indice >= 0) {
    return {
      termine: false,
      avecReserve: false,
      ton: "attention",
      texte: t("parcours.resume.etape", { index: indice + 1, total: liste.length, titre: liste[indice].titre }),
    };
  }
  if (action && action.action_id) {
    return { termine: false, avecReserve: false, ton: "attention", texte: t("parcours.resume.cloture_attente") };
  }
  const nbReserves = Array.isArray(reserves) ? reserves.length : 0;
  if (nbReserves > 0) {
    return {
      termine: true,
      avecReserve: true,
      ton: "attention",
      texte: t("parcours.resume.termine_reserve", { reserves: reserves.join(", ") }),
    };
  }
  return {
    termine: true,
    avecReserve: false,
    ton: "ok",
    texte: t("parcours.resume.termine"),
  };
}

// Les dates du serveur sont en UTC sans fuseau : on le precise pour l'afficher en heure locale.
export function formaterQuand(iso) {
  return formaterDateHeure(iso, "");
}

// Surtitre du parcours de depart : date de sortie et service, seulement s'ils sont recus. Le role lecture ne les recoit
// pas (GET /parcours/depart minimise) : sans cle, rien n'est affiche, surtout pas « Aucune date de sortie déclarée ».
export function surtitreDepart(s = {}) {
  return [
    "date_sortie" in s && (s.date_sortie ? t("parcours.depart.sortie_prevue", { date: formaterDate(s.date_sortie) }) : t("parcours.depart.aucune_date_sortie")),
    s.service,
  ].filter(Boolean);
}

// Etape en retard : nombre de jours (rh, informatique) ou simple drapeau (lecture, sans nombre de jours).
export const etapeEnRetard = (e = {}) => Boolean(e.retard_jours || e.en_retard);
