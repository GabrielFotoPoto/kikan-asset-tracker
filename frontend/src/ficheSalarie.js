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

import { formaterDate } from "./format.js";
import { t } from "./i18n.js";

import { voitServiceEtDates } from "./lectureMinimisee.js";

// Formulaire de modification d'un salarie. La liste GET /users ne porte que les champs affiches (le serveur n'y met ni
// l'e-mail ni l'acronyme) : le formulaire se remplit toujours depuis la fiche
// complete GET /users/{id}, sinon l'enregistrement (PUT, qui remplace la fiche) effacerait les champs absents de la liste.
export function formulaireSalarie(fiche) {
  return {
    matricule: fiche.matricule || "", acronyme: fiche.acronyme || "", nom: fiche.nom, prenom: fiche.prenom,
    entite_id: fiche.entite_id ?? "", service: fiche.service || "", code_poste: fiche.code_poste || "",
    email: fiche.email || "", statut: fiche.statut, date_arrivee: fiche.date_arrivee || "", date_sortie: fiche.date_sortie || "",
  };
}

export const CHAMPS_FORMULAIRE = ["matricule", "acronyme", "nom", "prenom", "entite_id", "service", "code_poste", "email",
  "statut", "date_arrivee", "date_sortie"];
// Vrai si la fiche recue porte tous les champs que le formulaire renvoie au serveur : garde-fou avant d'ouvrir l'edition.
export function ficheComplete(fiche) {
  return Boolean(fiche) && CHAMPS_FORMULAIRE.every((k) => k in fiche);
}

// Chargement de la fiche a modifier : seule la derniere demande compte. Deux clics rapides sur « Modifier » lancent deux
// lectures dont les reponses peuvent arriver dans le desordre ; une reponse perimee (demande suivante ou abandon) est ignoree,
// sinon le formulaire afficherait un salarie et enregistrerait sur un autre.
// Resultat de charger(id) : { etat: "ok", fiche } | { etat: "incomplete" } | { etat: "erreur", erreur } | { etat: "perimee" }.
export function chargeurDeFiche(lire) {
  let derniere = 0;
  return {
    async charger(id) {
      const demande = ++derniere;
      let resultat;
      try {
        const fiche = await lire(id);
        resultat = ficheComplete(fiche) ? { etat: "ok", fiche } : { etat: "incomplete" };
      } catch (erreur) {
        resultat = { etat: "erreur", erreur };
      }
      return demande === derniere ? resultat : { etat: "perimee" };
    },
    abandonner() {
      derniere += 1;
    },
  };
}

// Panneau de detail : l'informatique lit l'e-mail et l'acronyme, absents de la liste, dans la fiche GET /users/{id}. En cas
// d'echec, aucun champ n'est rendu : un tiret laisserait croire que le salarie n'en a pas.
// Resultat : { etat: "ok" | "incomplete" | "erreur", champs, erreur? }.
export async function lireContactFiche(lire, id) {
  try {
    const fiche = await lire(id);
    if (!("acronyme" in fiche && "email" in fiche)) return { etat: "incomplete", champs: {} };
    return { etat: "ok", champs: { acronyme: fiche.acronyme, email: fiche.email } };
  } catch (erreur) {
    return { etat: "erreur", erreur, champs: {} };
  }
}

// ---- Fiche 360° d'un salarie (lot D3, maquette v4 Nuit) ----
// Onglets ouverts a chaque role : un onglet non permis n'existe pas dans la page. Lot D3, PR 2 : Accès et Parcours
// pour rh et informatique, Tickets pour l'informatique seulement (les tickets de sécurité restent hors de portée
// de tout autre rôle ; la RH n'a pas Tickets).

const CLES_ONGLETS = {
  resume: "comptes.fiche.onglet_resume",
  materiel: "comptes.fiche.onglet_materiel",
  acces: "comptes.fiche.onglet_acces",
  parcours: "comptes.fiche.onglet_parcours",
  tickets: "comptes.fiche.onglet_tickets",
};

export function ongletsFiche(role) {
  const onglets = ["resume", "materiel"];
  if (role === "rh" || role === "informatique") onglets.push("acces", "parcours");
  if (role === "informatique") onglets.push("tickets");
  return onglets;
}

// Route du parcours d'un salarie selon son etat : arrivee pour un « prevu », depart sinon (actif : parcours de depart
// en attente). Routes existantes, deja servies au role : GET /arrivee/{id} et GET /parcours/depart/{id}.
export function routeParcoursFiche(u) {
  return u.statut === "prevu" ? `/arrivee/${u.id}` : `/parcours/depart/${u.id}`;
}

export function libelleOngletFiche(cle) {
  return CLES_ONGLETS[cle] ? t(CLES_ONGLETS[cle]) : cle;
}

// Action principale de la fiche, selon l'etat du salarie et le role (maquette v4). Le role lecture n'en a aucune.
// Retourne { libelle, type: "lien", to } | { libelle, type: "modifier" } | null.

export function actionPrincipaleFiche(u, role) {
  if (role !== "informatique" && role !== "rh") return null;
  if (u.statut === "prevu") return { libelle: t("comptes.fiche.action_arrivee"), type: "lien", to: `/arrivee/${u.id}` };
  if (u.statut === "en_depart") return { libelle: t("comptes.fiche.action_depart"), type: "lien", to: `/depart/${u.id}` };
  if (u.statut === "sorti") return null;
  if (role === "informatique") return { libelle: t("comptes.fiche.action_remettre"), type: "lien", to: `/remises?user=${u.id}` };
  return { libelle: t("comptes.fiche.action_modifier"), type: "modifier" };
}

// Lignes du Résumé de la fiche : [libelle, valeur, identifiant ?]. Uniquement les champs que l'API renvoie deja a ce
// role (backend/app/vue_salarie.py) : courriel et acronyme pour l'informatique seulement, lus dans sa fiche (la RH les
// retrouve dans « Modifier ») ; service, poste et dates d'arrivée et de sortie pour rh et informatique ; le role
// lecture n'a que de quoi reconnaitre le salarie et son statut. Un champ absent de la ligne n'est pas affiché.

// Ligne « Première connexion » du Résumé : absente si l'API ne donne pas l'etat (autre role, aucun annuaire actif), si la
// fiche est deja liee, ou si la regle ne la concerne pas.
export function premiereConnexionFiche(u) {
  const etat = u.premiere_liaison;
  if (etat?.a_valider) return { texte: t("comptes.fiche.premiere_a_valider"), aValider: true };
  if (etat?.jusqu_au) return { texte: t("comptes.fiche.premiere_permise", { date: formaterDate(etat.jusqu_au) }), aValider: false };
  return null;
}

export function lignesResumeFiche(u, { role, entite = "", poste = "" } = {}) {
  const informatique = role === "informatique";
  const detaille = voitServiceEtDates(role);
  return [
    [t("comptes.fiche.champ_matricule"), u.matricule || "-", true],
    ...(informatique && "acronyme" in u ? [[t("comptes.fiche.champ_acronyme"), u.acronyme || "-", true]] : []),
    ...(informatique && "email" in u ? [[t("comptes.fiche.champ_email"), u.email || "-", false]] : []),
    [t("comptes.fiche.champ_entite"), entite || "-", false],
    ...(detaille ? [
      [t("comptes.fiche.champ_service"), u.service || "-", false],
      [t("comptes.fiche.champ_poste"), poste || "-", false],
      [t("comptes.fiche.champ_arrivee"), formaterDate(u.date_arrivee), false],
      [t("comptes.fiche.champ_sortie"), formaterDate(u.date_sortie), false],
    ] : []),
    ...(detaille && "derniere_activite" in u
      ? [[t("comptes.fiche.champ_derniere_activite"), u.derniere_activite ? formaterDate(u.derniere_activite) : t("comptes.personnes.pas_encore"), false]]
      : []),
  ];
}
