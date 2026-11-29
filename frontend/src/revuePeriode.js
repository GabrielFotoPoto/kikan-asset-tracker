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

/**
 * Revue periodique des droits d'acces (#238) : libelles et messages affiches a partir de l'etat calcule par le serveur
 * (GET /revues/periodique, GET /parametres/revue-acces). Aucun calcul de date ici : le serveur fait foi.
 */
import { formaterDate } from "./format.js";

const JOUR_MS = 86400000;
const PROCHE_JOURS = 30;

export function libellePeriode(mois) {
  return `${mois} mois${mois === 12 ? " (1 an)" : ""}`;
}

function jours(n) {
  return `${n} jour${n > 1 ? "s" : ""}`;
}

/** Pastille d'etat : { classe, texte }. */
export function badgeEtat(etat, joursRestants) {
  switch (etat) {
    case "en_cours":
      return { classe: "badge info", texte: "revue en cours" };
    case "aucune":
      return { classe: "badge bad", texte: "aucune revue complete" };
    case "en_retard":
      return { classe: "badge bad", texte: `en retard de ${jours(-joursRestants)}` };
    case "bientot_due":
      return { classe: "badge warn", texte: joursRestants === 0 ? "due aujourd'hui" : `bientot due (${jours(joursRestants)})` };
    default:
      return { classe: "badge ok", texte: joursRestants <= PROCHE_JOURS ? `a jour (dans ${jours(joursRestants)})` : "a jour" };
  }
}

/** Nombre de jours entre deux dates ISO (AAAA-MM-JJ) ; null si l'une manque. */
export function joursEntre(debut, fin) {
  if (!debut || !fin) return null;
  return Math.round((Date.parse(fin) - Date.parse(debut)) / JOUR_MS);
}

/** Message sous l'encadre "Revue periodique" de la page Revue : { niveau: "info" | "warn" | "err", texte, lancer } ou null. */
export function messageEncadre(situation) {
  const { etat, echeance, revue_en_cours: enCours } = situation;
  if (etat === "en_cours" && enCours) {
    if (enCours.complete) {
      return { niveau: "info", texte: `Revue « ${enCours.titre} » en cours (complete). Si elle est cloturee aujourd'hui, la prochaine echeance passera au ${formaterDate(enCours.echeance_si_cloturee_aujourdhui)}.` };
    }
    return { niveau: "info", texte: `Revue « ${enCours.titre} » en cours (partielle) : sa cloture ne repoussera pas l'echeance periodique${echeance ? ` du ${formaterDate(echeance)}` : ""}.` };
  }
  if (etat === "aucune") {
    return { niveau: "err", texte: "Aucune revue complete n'a encore ete cloturee : lancez une revue de toutes les entites et de toutes les applications.", lancer: true };
  }
  if (etat === "en_retard") {
    return { niveau: "err", texte: `La revue periodique est en retard depuis le ${formaterDate(echeance)} (${jours(-situation.jours_restants)}). Lancez une revue complete.`, lancer: true };
  }
  if (etat === "bientot_due") {
    return { niveau: "warn", texte: `La revue periodique est due le ${formaterDate(echeance)} : pensez a la lancer.` };
  }
  return null;
}

/** Avertissement de la fenetre de confirmation : { niveau: "warn" | "err", texte } ou null. */
export function avertissementChangement(ancienne, nouvelle, avant, apres) {
  if (nouvelle > ancienne) {
    const ecart = joursEntre(avant.echeance, apres.echeance);
    return {
      niveau: "warn",
      texte: `Allonger la periode retarde la prochaine revue${ecart ? ` de ${jours(ecart)}` : ""}. Verifiez que votre SMSI l'autorise. `
        + "Les autres comptes informatique en seront informes dans leur prochain recapitulatif.",
    };
  }
  if (apres.etat === "en_retard") {
    return {
      niveau: "err",
      texte: `Avec ${libellePeriode(nouvelle)}, la revue periodique sera en retard des l'enregistrement (echeance depassee depuis le ${formaterDate(apres.echeance)}). Un rappel partira au prochain envoi.`,
    };
  }
  return null;
}

/** Texte de l'echeance : la date, ou "des maintenant" s'il n'y a jamais eu de revue complete. */
export function texteEcheance(echeance) {
  return echeance ? formaterDate(echeance) : "des maintenant (aucune revue complete)";
}
