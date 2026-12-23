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

// Appareils d'un ticket de correctif : calculs purs de l'ecran. Le serveur refait tous les controles.

// Memes separateurs que le serveur (correctifs_appareils._SEPARATEURS).
const SEPARATEURS = /[\n\r\t,;]+/;

export const nomAppareil = (a) => a.libelle || a.materiel?.identifiant_interne || a.materiel?.numero_serie || "";

// Identifiants colles rapportes aux lignes du ticket : sert a annoncer les nombres avant validation.
export function lignesColees(appareils, texte) {
  const connus = new Map();
  const ajouter = (valeur, id) => {
    const cle = valeur?.toLowerCase();
    if (cle && !connus.has(cle)) connus.set(cle, id);
  };
  for (const champ of ["identifiant_interne", "numero_serie"]) appareils.forEach((a) => ajouter(a.materiel?.[champ], a.id));
  appareils.forEach((a) => ajouter(a.libelle, a.id));

  const ids = new Set();
  const inconnus = [];
  for (const brut of (texte || "").split(SEPARATEURS).map((v) => v.trim()).filter(Boolean)) {
    if (connus.has(brut.toLowerCase())) ids.add(connus.get(brut.toLowerCase()));
    else inconnus.push(brut);
  }
  return { ids, inconnus };
}

export const nombreCorriges = (appareils, echecs) => appareils.filter((a) => a.etat === "a_faire" && !a.antecedent && !echecs.has(a.id)).length;

// Materiels du parc correspondant au filtre et pas encore sur le ticket. Sans aucun critere : rien (pas tout le parc par megarde).
export function materielsFiltres(materiels, filtre, appareils) {
  const criteres = Object.entries(filtre).filter(([, valeur]) => valeur);
  if (!criteres.length) return [];
  const deja = new Set(appareils.map((a) => a.asset_id));
  return materiels.filter((m) => !deja.has(m.id) && criteres.every(([champ, valeur]) => m[champ] === valeur));
}

// Meme file et memes passages que le serveur (correctifs_traitement), qui refait tous les controles.
export const FILE = ["en_echec", "regression", "relance", "a_la_main"];
export const SOLDES = ["corrige", "non_concerne", "exception"];
export const CAUSES = ["agent_hors_ligne", "poste_eteint", "erreur_installation", "non_pris_en_charge", "autre"];
const CAUSES_RELANCABLES = ["agent_hors_ligne", "poste_eteint"];

export const enRegression = (a) => [a.etat, a.cause, a.antecedent].includes("regression");

// Boutons d'un clic : ce qui exige une cause et une action passe par le formulaire.
export function actionsRapides(a) {
  if (a.etat === "a_faire") return [...(a.antecedent ? [] : ["corrige"]), ...(enRegression(a) ? [] : ["echec"])];
  return ["en_echec", "regression", "relance"].includes(a.etat) ? ["prendre"] : [];
}

export function resultatsPossibles(a, cause) {
  if (a.pris_par_un_autre) return [];
  if (a.etat === "corrige") return enRegression(a) ? ["regression"] : ["en_echec", "regression"];
  if (SOLDES.includes(a.etat)) return [];
  if (enRegression(a)) return ["corrige", "regression", "exception"];
  const relancable = ["en_echec", "a_la_main"].includes(a.etat) && !a.relance_le && CAUSES_RELANCABLES.includes(cause);
  return [...(relancable ? ["relance"] : []), "corrige", "en_echec", "regression", "exception", "non_concerne"];
}

export function champsAttendus(a, etat) {
  const dansLaFile = FILE.includes(a.etat);
  return {
    cause: (dansLaFile || (etat === "corrige" && Boolean(a.antecedent))) && !enRegression(a) && etat !== "regression",
    action: etat === "corrige" || (etat === "en_echec" && dansLaFile),
    motif: etat === "exception" || etat === "non_concerne",
    revue: etat === "exception",
  };
}

export function demandeResultat(a, etat, saisie) {
  const champs = champsAttendus(a, etat);
  return {
    etat,
    date_resultat: saisie.date_resultat,
    ...(champs.cause && { cause: saisie.cause }),
    ...(champs.action && { action: saisie.action }),
    ...(champs.motif && { motif: saisie.motif }),
    ...(champs.revue && { date_revue: saisie.date_revue }),
  };
}

// Meme regle que le serveur (correctifs._ecrire) : sert a l'annoncer avant l'enregistrement.
export function resoutLeTicket(fiche, saisie, statut) {
  return saisie.applicabilite === "non_concerne" && fiche.applicabilite !== "non_concerne" && statut !== "resolu";
}

// Meme refus que le serveur : ni l'appareil pris par un autre, ni celui qui a deja echoue.
export const retirable = (a) => !a.pris_par_un_autre && !a.antecedent;

export function laissesDeCote(laisses) {
  const raisons = Object.entries(laisses).filter(([, nombre]) => nombre > 0);
  return { total: raisons.reduce((somme, [, nombre]) => somme + nombre, 0), raisons };
}
