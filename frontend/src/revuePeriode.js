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
import { t, tn } from "./i18n.js";

const JOUR_MS = 86400000;
const PROCHE_JOURS = 30;

export function libellePeriode(mois) {
  return mois === 12 ? t("parametrage.periode.mois_an") : tn("parametrage.periode.mois", mois);
}

function jours(n) {
  return tn("parametrage.periode.jours", n);
}

/** Pastille d'etat : { classe, texte }. */
export function badgeEtat(etat, joursRestants) {
  switch (etat) {
    case "en_cours":
      return { classe: "badge info", texte: t("parametrage.periode.badge_en_cours") };
    case "aucune":
      return { classe: "badge bad", texte: t("parametrage.periode.badge_aucune") };
    case "en_retard":
      return { classe: "badge bad", texte: t("parametrage.periode.badge_en_retard", { jours: jours(-joursRestants) }) };
    case "bientot_due":
      return {
        classe: "badge warn",
        texte: joursRestants === 0 ? t("parametrage.periode.badge_aujourdhui") : t("parametrage.periode.badge_bientot", { jours: jours(joursRestants) }),
      };
    default:
      return {
        classe: "badge ok",
        texte: joursRestants <= PROCHE_JOURS ? t("parametrage.periode.badge_a_jour_dans", { jours: jours(joursRestants) }) : t("parametrage.periode.badge_a_jour"),
      };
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
      return {
        niveau: "info",
        texte: t("parametrage.periode.encadre_complete", { titre: enCours.titre, date: formaterDate(enCours.echeance_si_cloturee_aujourdhui) }),
      };
    }
    const suffixe = echeance ? t("parametrage.periode.encadre_du", { date: formaterDate(echeance) }) : "";
    return { niveau: "info", texte: t("parametrage.periode.encadre_partielle", { titre: enCours.titre, echeance: suffixe }) };
  }
  if (etat === "aucune") {
    return { niveau: "err", texte: t("parametrage.periode.encadre_aucune"), lancer: true };
  }
  if (etat === "en_retard") {
    return {
      niveau: "err",
      texte: t("parametrage.periode.encadre_retard", { date: formaterDate(echeance), jours: jours(-situation.jours_restants) }),
      lancer: true,
    };
  }
  if (etat === "bientot_due") {
    return { niveau: "warn", texte: t("parametrage.periode.encadre_bientot", { date: formaterDate(echeance) }) };
  }
  return null;
}

/** Avertissement de la fenetre de confirmation : { niveau: "warn" | "err", texte } ou null. */
export function avertissementChangement(ancienne, nouvelle, avant, apres) {
  if (nouvelle > ancienne) {
    const ecart = joursEntre(avant.echeance, apres.echeance);
    return {
      niveau: "warn",
      texte: t("parametrage.periode.avert_allonger", { ecart: ecart ? t("parametrage.periode.avert_de_jours", { jours: jours(ecart) }) : "" }),
    };
  }
  if (apres.etat === "en_retard") {
    return {
      niveau: "err",
      texte: t("parametrage.periode.avert_retard", { periode: libellePeriode(nouvelle), date: formaterDate(apres.echeance) }),
    };
  }
  return null;
}

/** Texte de l'echeance : la date, ou "des maintenant" s'il n'y a jamais eu de revue complete. */
export function texteEcheance(echeance) {
  return echeance ? formaterDate(echeance) : t("parametrage.periode.echeance_aucune");
}

// --- Etape 2 : periode propre a une application ---

const ETATS_DUS = ["en_retard", "bientot_due", "aucune"];

/** Libelle de la periode d'une application : sa periode propre, ou "Globale (N mois)". */
export function libellePeriodeApplication(propre, globale) {
  return propre ? libellePeriode(propre) : t("parametrage.periode.globale", { periode: libellePeriode(globale) });
}

/** Pastille d'etat d'une application : comme badgeEtat, "aucune" signifiant qu'aucune revue cloturee ne l'a couverte. */
export function badgeEtatApplication(etat, joursRestants) {
  return etat === "aucune" ? { classe: "badge bad", texte: t("parametrage.periode.badge_app_aucune") } : badgeEtat(etat, joursRestants);
}

/** Applications dont la revue est a lancer (avec des acces actifs, hors revue en cours) : leurs identifiants. */
export function applicationsDues(applications) {
  return (applications || []).filter((a) => a.acces_actifs && ETATS_DUS.includes(a.etat)).map((a) => a.application_id);
}

/** Valeur d'un choix de periode d'application : "globale" ou le nombre de mois, sous forme de texte (cle de l'apercu). */
export function cleChoix(periode) {
  return periode ? String(periode) : "globale";
}

/** Avertissement de la confirmation d'une periode d'application, sur les periodes effectives (globale resolue). */
export function avertissementApplication(vue, choix) {
  const avant = vue.apercu[cleChoix(vue.periode_mois)];
  const apres = vue.apercu[cleChoix(choix)];
  return avertissementChangement(avant.periode_mois, apres.periode_mois, avant, apres);
}
