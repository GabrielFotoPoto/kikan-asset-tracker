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
import { formaterDate, libelleStatutSalarie } from "./format.js";
import { statut } from "./statuts.js";

// Nom affiche d'un salarie : prenom puis nom.
export const nomSalarie = (u) => [u.prenom, u.nom].filter(Boolean).join(" ") || `Salarié n° ${u.id}`;

// Recherche locale des salaries : une seule regle, partagee avec les tests de rechercheSalaries.js.
export { filtrerSalaries } from "./rechercheSalaries.js";

// Colonnes triables de la liste Utilisateurs : [cle, libelle]. "nom_tri" (nom puis prenom) et "filiale" sont calculees par
// la page. Sans le service, le poste et la date d'arrivee, le role lecture ne trie que sur ce qu'il recoit ; une valeur
// de tri retiree reste dans l'adresse mais est ignoree (useTableau).
const COLONNES_SALARIES = [["matricule", "Matricule"], ["nom_tri", "Nom"], ["filiale", "Filiale"], ["service", "Service"],
  ["poste", "Poste"], ["statut", "Statut"], ["date_arrivee", "Arrivée"], ["derniere_activite", "Dernière activité Kikan"]];
const COLONNES_DETAILLEES = new Set(["service", "poste", "date_arrivee", "derniere_activite"]);
// activite : la liste porte le champ derniere_activite (roles informatique et RH, lot D1) ; sinon ni colonne ni tri.
export const colonnesTriSalaries = (detaille, activite = false) =>
  COLONNES_SALARIES.filter(([c]) => (detaille || !COLONNES_DETAILLEES.has(c)) && (activite || c !== "derniere_activite"));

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
// salaries voient les memes informations que dans la liste (ni e-mail, ni acronyme, ni date de sortie). detaille : le role
// recoit le service, le poste et la date d'arrivee (voitServiceEtDates, lectureMinimisee.js) ; sinon ces lignes n'existent pas.
// GET /users ne porte l'e-mail et l'acronyme que pour l'informatique : un champ absent de la ligne n'est pas affiche (un
// tiret laisserait croire qu'il est vide) ; les RH le retrouvent dans le formulaire de modification (fiche complete).
export function ficheSalarie(u, { ecrit, detaille, entite, poste }) {
  return [
    ["Matricule", u.matricule || "-", true],
    ...(ecrit && "acronyme" in u ? [["Acronyme", u.acronyme || "-", true]] : []),
    ...(ecrit && "email" in u ? [["E-mail", u.email || "-", false]] : []),
    ["Filiale / entité", entite || "-", false],
    ...(detaille ? [
      ["Service", u.service || "-", false],
      ["Poste", poste || "-", false],
      ["Arrivée", formaterDate(u.date_arrivee), false],
    ] : []),
    ...(ecrit && detaille ? [["Sortie", formaterDate(u.date_sortie), false]] : []),
  ];
}

// Ton de la charte pour une pastille calculee par revuePeriode.js (classe d'avant : badge ok, warn, bad, info).
const TONS_CLASSE = { ok: "ok", warn: "attention", bad: "danger", info: "info" };
export function tonDeClasse(classe) {
  const mot = String(classe || "").split(/\s+/).find((m) => m in TONS_CLASSE);
  return mot ? TONS_CLASSE[mot] : "neutre";
}

// Libelle d'une entite dans une liste de choix : code puis nom.
export const libelleEntite = (x) => `${x.code} - ${x.nom}`;

// Filtres de la liste des salaries, apres la recherche : le statut vient des tuiles de synthese (statuts presents), les
// sortis sont exclus tant que sortis n'est pas coché, l'entite et le service filtrent sur place (la liste entiere du
// perimetre est deja chargee, le terme ne part jamais dans une adresse). Un filtre que le role ne peut pas voir (le
// service pour le role lecture) est ignore : un element non permis n'existe pas dans la page.
export function filtrerListeSalaries(items, { statut = "", entite = "", service = "", sortis = false } = {}) {
  return (items || []).filter((u) => {
    if (statut && u.statut !== statut) return false;
    if (!statut && !sortis && u.statut === "sorti") return false;
    if (entite && String(u.entite_id ?? "") !== String(entite)) return false;
    if (service && (u.service || "") !== service) return false;
    return true;
  });
}

// Puces des filtres actifs de la liste des salaries (retirables d'un clic) : [cle, libelle]. La recherche n'y figure
// pas : elle reste dans son champ, toujours visible et effacable sur place.
export function filtresSalariesActifs({ statut = "", entite = "", service = "", sortis = false } = {}, entites = []) {
  return [
    statut && { cle: "statut", texte: `Statut : ${libelleStatutSalarie(statut)}` },
    entite && { cle: "entite", texte: `Entité : ${entites.find((e) => String(e.id) === String(entite))?.nom || entite}` },
    service && { cle: "service", texte: `Service : ${service}` },
    sortis && { cle: "sortis", texte: "Sortis inclus" },
  ].filter(Boolean);
}

// Tuiles de synthese par statut de la liste des salaries (Nuit, lot D2) : trois statuts presents, le nombre de chacun
// sur le denominateur des presents (les sortis exclus), la part en pourcent pour l'anneau, et une phrase d'aide.
// detaille : le role recoit les dates de la fiche (voitServiceEtDates) ; sinon la phrase ne promet aucune date que le
// serveur ne renvoie pas.
export function tuilesSalaries(items, detaille) {
  const presents = (items || []).filter((u) => u.statut !== "sorti");
  const par = (code) => presents.filter((u) => u.statut === code);
  const proche = (code, champ) => par(code).map((u) => u[champ]).filter(Boolean).sort()[0];
  const arrivee = proche("prevu", "date_arrivee");
  const depart = proche("en_depart", "date_sortie");
  const total = presents.length;
  const part = (n) => (total ? Math.round((n / total) * 100) : 0);
  const nb = { actif: par("actif").length, prevu: par("prevu").length, en_depart: par("en_depart").length };
  return [
    { statut: "actif", libelle: "Actifs", n: nb.actif, sur: total, pct: part(nb.actif), ton: "brand", aide: "présents dans votre périmètre" },
    { statut: "prevu", libelle: "Arrivées prévues", n: nb.prevu, sur: total, pct: part(nb.prevu), ton: "brand",
      aide: detaille ? (arrivee ? `prochaine le ${formaterDate(arrivee)}` : "aucune à venir") : "arrivées à venir" },
    { statut: "en_depart", libelle: "Départs à suivre", n: nb.en_depart, sur: total, pct: part(nb.en_depart), ton: "accent",
      aide: detaille ? (depart ? `prochain le ${formaterDate(depart)}` : "aucun à venir") : "départs en cours" },
  ];
}

// Derniere activite d'un salarie, en relatif court sur la date locale du dernier evenement Kikan (jour, jamais l'heure
// ni le contenu de l'evenement) : sert a repérer les fiches dormantes. null ou champ absent : pas encore d'evenement.
export function relatifDerniereActivite(val, reference = new Date()) {
  if (!val) return "";
  const jour = new Date(`${String(val).slice(0, 10)}T00:00:00`);
  if (Number.isNaN(jour.getTime())) return "";
  const ref = new Date(reference.getFullYear(), reference.getMonth(), reference.getDate());
  const jours = Math.round((ref - jour) / 86400000);
  if (jours <= 0) return "aujourd'hui";
  if (jours === 1) return "hier";
  if (jours < 14) return `il y a ${jours} j`;
  if (jours < 60) return `il y a ${Math.round(jours / 7)} sem.`;
  return `il y a ${Math.round(jours / 30)} mois`;
}
