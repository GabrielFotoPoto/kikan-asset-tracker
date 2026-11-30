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

// Logique d'affichage du domaine Personnes (Utilisateurs, Entités, Accès applicatifs, Revue des accès) : fonctions pures,
// testees par personnes.test.js. Les droits et les regles metier restent au serveur ; ici, seulement des libelles, la
// recherche locale et le choix de ce qu'un ecran montre a chaque role (minimisation).
import { formaterDate } from "./format.js";
import { statut } from "./statuts.js";

// Nom affiche d'un salarie : prenom puis nom.
export const nomSalarie = (u) => [u.prenom, u.nom].filter(Boolean).join(" ") || `Salarié n° ${u.id}`;

// Recherche locale des salaries : une seule regle, partagee avec les tests de rechercheSalaries.js.
export { filtrerSalaries } from "./rechercheSalaries.js";

// Le depart (en depart, sorti) se declare depuis la page Sorties : ces statuts sont figes dans la fiche.
const SAISISSABLES = ["prevu", "actif"];
export const salarieVerrouille = (code) => code === "en_depart" || code === "sorti";

// Statuts proposes dans la fiche : [code, libelle].
export function choixStatutSalarie(code) {
  const codes = salarieVerrouille(code) ? [code] : SAISISSABLES;
  return codes.map((c) => [c, statut("salarie", c).libelle]);
}

// Actions de l'inspecteur d'un salarie. ecrit : le role peut modifier les salaries (RH, informatique) ; informatique : le
// role informatique. Le serveur reste seul juge : ceci evite seulement d'offrir un bouton qui serait refuse.
export function actionsSalarie(u, { ecrit, informatique }) {
  const present = u.statut === "prevu" || u.statut === "actif";
  return {
    modifier: ecrit,
    parcours: ecrit && present,
    besoins: ecrit,
    renouveler: informatique && u.statut === "actif",
    comptePortail: informatique && u.statut === "actif",
    supprimer: informatique,
  };
}

// Lignes de la fiche d'un salarie dans l'inspecteur : [libelle, valeur, identifiant ?]. Les roles qui ne modifient pas les
// salaries voient les memes informations qu'avant dans la liste (ni e-mail, ni acronyme, ni date de sortie).
// GET /users ne porte l'e-mail et l'acronyme que pour l'informatique : un champ absent de la ligne n'est pas affiche (un
// tiret laisserait croire qu'il est vide) ; les RH le retrouvent dans le formulaire de modification (fiche complete).
export function ficheSalarie(u, { ecrit, entite, poste }) {
  const lignes = [
    ["Matricule", u.matricule || "-", true],
    ...(ecrit && "acronyme" in u ? [["Acronyme", u.acronyme || "-", true]] : []),
    ...(ecrit && "email" in u ? [["E-mail", u.email || "-", false]] : []),
    ["Filiale / entité", entite || "-", false],
    ["Service", u.service || "-", false],
    ["Poste", poste || "-", false],
    ["Arrivée", formaterDate(u.date_arrivee), false],
    ...(ecrit ? [["Sortie", formaterDate(u.date_sortie), false]] : []),
  ];
  return lignes;
}

// Ton de la charte pour une pastille calculee par revuePeriode.js (classe d'avant : badge ok, warn, bad, info).
const TONS_CLASSE = { ok: "ok", warn: "attention", bad: "danger", info: "info" };
export function tonDeClasse(classe) {
  const mot = String(classe || "").split(/\s+/).find((m) => m in TONS_CLASSE);
  return mot ? TONS_CLASSE[mot] : "neutre";
}

// Libelle d'une entite dans une liste de choix : code puis nom.
export const libelleEntite = (x) => `${x.code} - ${x.nom}`;
