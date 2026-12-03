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
import { filtrerSalaries } from "./rechercheSalaries.js";
import { statut } from "./statuts.js";

// Nom affiche d'un salarie : prenom puis nom.
export const nomSalarie = (u) => [u.prenom, u.nom].filter(Boolean).join(" ") || `Salarié n° ${u.id}`;

// Recherche locale des salaries : une seule regle, partagee avec les tests de rechercheSalaries.js.
export { filtrerSalaries };

// Colonnes triables de la liste Utilisateurs : [cle, libelle]. "nom_tri" (nom puis prenom) et "filiale" sont calculees par
// la page. Sans le service, le poste et la date d'arrivee, le role lecture ne trie que sur ce qu'il recoit ; la colonne
// derniere_activite n'existe que pour informatique et rh quand le serveur la renvoie. Une valeur de tri retiree reste
// dans l'adresse mais est ignoree (useTableau).
const COLONNES_SALARIES = [["matricule", "Matricule"], ["nom_tri", "Nom"], ["filiale", "Filiale"], ["service", "Service"],
  ["poste", "Poste"], ["statut", "Statut"], ["date_arrivee", "Arrivée"], ["derniere_activite", "Dernière activité Kikan"]];
const COLONNES_DETAILLEES = new Set(["service", "poste", "date_arrivee"]);
export const colonnesTriSalaries = (detaille, avecActivite = false) => COLONNES_SALARIES.filter(([c]) => {
  if (c === "derniere_activite") return Boolean(detaille && avecActivite);
  return detaille || !COLONNES_DETAILLEES.has(c);
});

export const INFO_DERNIERE_ACTIVITE = "Date du dernier événement Kikan, sans contenu";

export function formaterDerniereActivite(valeur) {
  if (valeur === null || valeur === undefined || valeur === "") return "Pas encore";
  return formaterDate(valeur);
}

function pourcentage(n, total) {
  return total > 0 ? Math.round((n / total) * 100) : 0;
}

// Synthese des effectifs par statut pour les 3 tuiles cliquables de la liste Salaries.
// Les dates de prochaine arrivee et de prochain depart ne sont exposees que lorsque detaille est vrai (minimisation).
export function statsStatutsSalaries(items, { detaille = false } = {}) {
  const liste = items || [];
  let actifs = 0;
  let prevus = 0;
  let enDepart = 0;
  let sortis = 0;
  const arrivees = [];
  const departs = [];
  for (const u of liste) {
    if (u.statut === "actif") actifs++;
    else if (u.statut === "prevu") {
      prevus++;
      if (detaille && u.date_arrivee) arrivees.push(u.date_arrivee);
    } else if (u.statut === "en_depart") {
      enDepart++;
      if (detaille && u.date_sortie) departs.push(u.date_sortie);
    } else if (u.statut === "sorti") sortis++;
  }
  arrivees.sort();
  departs.sort();
  const presents = actifs + prevus + enDepart;
  const prochaineArrivee = arrivees[0] || null;
  const prochainDepart = departs[0] || null;
  return {
    actifs,
    prevus,
    enDepart,
    sortis,
    presents,
    prochaineArrivee,
    prochainDepart,
    tuiles: [
      {
        code: "actif",
        libelle: "Actifs",
        valeur: actifs,
        denominateur: presents,
        pct: pourcentage(actifs, presents),
        ton: "brand",
        aide: presents > 0 ? "présents dans votre périmètre" : "aucun salarié présent",
      },
      {
        code: "prevu",
        libelle: "Arrivées prévues",
        valeur: prevus,
        denominateur: presents,
        pct: pourcentage(prevus, presents),
        ton: "brand",
        aide: detaille && prochaineArrivee
          ? `prochaine le ${formaterDate(prochaineArrivee)}`
          : prevus > 0 && !detaille ? "dans votre périmètre" : "aucune à venir",
      },
      {
        code: "en_depart",
        libelle: "Départs à suivre",
        valeur: enDepart,
        denominateur: presents,
        pct: pourcentage(enDepart, presents),
        ton: "accent",
        aide: detaille && prochainDepart
          ? `prochain le ${formaterDate(prochainDepart)}`
          : enDepart > 0 && !detaille ? "dans votre périmètre" : "aucun à venir",
      },
    ],
  };
}

// Filtre combine de la liste Salaries : exclusion des sortis par defaut, statut, entite, service (si detaille), puis recherche locale.
export function filtrerListeSalaries(lignes, { q = "", statut = "", entiteId = "", service = "", afficherSortis = false, detaille = false } = {}) {
  let res = (lignes || []).filter((u) => afficherSortis || statut === "sorti" || u.statut !== "sorti");
  if (statut) res = res.filter((u) => u.statut === statut);
  if (entiteId !== "" && entiteId !== null && entiteId !== undefined) {
    res = res.filter((u) => String(u.entite_id ?? "") === String(entiteId));
  }
  if (service && detaille) res = res.filter((u) => (u.service || "") === service);
  return filtrerSalaries(res, q);
}

// Puces supprimables des filtres actifs. Sur ecran etroit, la barre rapide d'entites est masquee : l'entite choisie
// compte alors dans la pastille du bouton Filtres et s'affiche en puce supprimable.
export function pucesFiltresSalaries({ entiteId = "", service = "", afficherSortis = false, entites = [], detaille = false, estEtroit = false } = {}) {
  const puces = [];
  if (estEtroit && entiteId !== "" && entiteId !== null && entiteId !== undefined) {
    const nom = entites.find((e) => String(e.id) === String(entiteId))?.nom || String(entiteId);
    puces.push({ cle: "entite", libelle: `Entité : ${nom}` });
  }
  if (detaille && service) puces.push({ cle: "service", libelle: `Service : ${service}` });
  if (afficherSortis) puces.push({ cle: "sortis", libelle: "Sortis inclus" });
  return puces;
}

export function nombreFiltresActifs(opts) {
  return pucesFiltresSalaries(opts).length;
}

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

