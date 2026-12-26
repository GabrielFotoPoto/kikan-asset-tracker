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

// Logique d'affichage du domaine Parc (Materiel, Besoins, Renouvellements, Previsions) : fonctions pures, testees par
// parc.test.js. Les regles metier restent au serveur ; ici, seulement des libelles et des mises en forme.
import { formaterDate, formaterJour } from "./format.js";
import { t } from "./i18n.js";
import { statut } from "./statuts.js";
import { versSaisieLocale } from "./support.js";

// Les statuts affecte et rendu viennent de la remise et de la restitution, jamais d'une saisie manuelle.
const SAISISSABLES = ["stock", "reforme"];

// Statuts proposes dans le formulaire d'un materiel : [code, libelle]. Un materiel affecte ou non restitue garde son
// statut (fige) ; un materiel rendu peut le rester ou passer en stock ou reforme.
export function choixStatutMateriel(statutActuel) {
  const codes = statutFige(statutActuel) ? [statutActuel]
    : statutActuel === "rendu" ? ["rendu", ...SAISISSABLES] : SAISISSABLES;
  return codes.map((c) => [c, statut("materiel", c).libelle]);
}

export const statutFige = (code) => code === "affecte" || code === "non_restitue";

// Nom court d'un materiel : marque et modele, sinon son type.
export const nomMateriel = (a) => [a.marque, a.modele].filter(Boolean).join(" ") || a.type || t("materiel.defaut");

// Identifiant lisible d'un materiel : id interne, sinon numero de serie, sinon numero technique.
export const identifiantMateriel = (a) => a.identifiant_interne || a.numero_serie || t("materiel.numero_id", { id: a.id });

// Mention d'un retour en stock (materiel deja remis puis restitue) ; null sans retour.
// Date proposee a l'ouverture d'un report : dans trois mois, au jour local (valeur d'un champ date).
export const dansTroisMois = (maintenant = new Date()) => {
  const d = new Date(maintenant);
  d.setMonth(d.getMonth() + 3);
  return versSaisieLocale(d.toISOString()).slice(0, 10);
};

export const mentionRetour = (date) => (date ? t("materiel.retour_stock", { date: formaterJour(date) }) : null);

// Situation d'une echeance de renouvellement : texte et ton du badge (le texte porte l'information, la couleur la renforce).
const TON_SITUATION = { en_retard: "danger", ce_mois: "attention", a_venir: "info" };
export function situationEcheance({ jours, situation }) {
  const libelle = jours < 0 ? t("materiel.echeance.depassee", { jours: -jours })
    : jours === 0 ? t("materiel.echeance.aujourdhui")
      : t("materiel.echeance.dans_jours", { jours });
  return { libelle, ton: TON_SITUATION[situation] || "neutre" };
}

// Horizons de la page Renouvellements (controle segmente) : [mois, libelle court], 0 = echeances depassees seulement.
export const HORIZONS = [[0, "Dépassées"], [1, "1 mois"], [3, "3 mois"], [6, "6 mois"], [12, "12 mois"]];
export const horizonsRenouvellement = ({ defaut = 3, max = 24 } = {}) => {
  const valeurs = new Set([0, 1, 3, 6, 12]);
  if (defaut > 0) valeurs.add(defaut);
  if (max > 12 && max !== 24) valeurs.add(max);
  return [...valeurs].filter((m) => m === 0 || m <= max).sort((a, b) => a - b)
    .map((m) => [m, m === 0 ? t("materiel.horizon.depassees") : t("materiel.horizon.mois", { n: m })]);
};

// Largeur d'une barre du graphique Par mois, en pourcentage du mois le plus charge : entre 0 et 100, au moins 1 % pour
// un montant non nul (la barre reste visible), 0 pour un montant nul ou un maximum invalide.
export function largeurBarre(montant, maximum) {
  if (!(montant > 0) || !(maximum > 0)) return 0;
  return Math.min(100, Math.max(1, Math.round((montant / maximum) * 1000) / 10));
}
