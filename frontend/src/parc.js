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
import { formaterDate } from "./format.js";
import { statut } from "./statuts.js";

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
export const nomMateriel = (a) => [a.marque, a.modele].filter(Boolean).join(" ") || a.type || "Matériel";

// Identifiant lisible d'un materiel : id interne, sinon numero de serie, sinon numero technique.
export const identifiantMateriel = (a) => a.identifiant_interne || a.numero_serie || `n° ${a.id}`;

// Mention d'un retour en stock (materiel deja remis puis restitue) ; null sans retour.
export const mentionRetour = (date) => (date ? `Déjà remis, retour du ${formaterDate(String(date).slice(0, 10))}` : null);

// Situation d'une echeance de renouvellement : texte et ton du badge (le texte porte l'information, la couleur la renforce).
const TON_SITUATION = { en_retard: "danger", ce_mois: "attention", a_venir: "info" };
export function situationEcheance({ jours, situation }) {
  const libelle = jours < 0 ? `Dépassée de ${-jours} j` : jours === 0 ? "Aujourd'hui" : `Dans ${jours} j`;
  return { libelle, ton: TON_SITUATION[situation] || "neutre" };
}

// Horizons de la page Renouvellements (controle segmente) : [mois, libelle court], 0 = echeances depassees seulement.
export const HORIZONS = [[0, "Dépassées"], [1, "1 mois"], [3, "3 mois"], [6, "6 mois"], [12, "12 mois"]];

// Largeur d'une barre du graphique Par mois, en pourcentage du mois le plus charge : entre 0 et 100, au moins 1 % pour
// un montant non nul (la barre reste visible), 0 pour un montant nul ou un maximum invalide.
export function largeurBarre(montant, maximum) {
  if (!(montant > 0) || !(maximum > 0)) return 0;
  return Math.min(100, Math.max(1, Math.round((montant / maximum) * 1000) / 10));
}
