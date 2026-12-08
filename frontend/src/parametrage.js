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

// Domaine Pilotage et administration (lot 5 de la charte), ecran Parametrage en « reglages » : sections, lecture de
// l'adresse, libelles et tons des etats affiches. Logique d'affichage pure, testee (parametrage.test.js).

import { THEME_PAR_DEFAUT, sectionsDuTheme, themeDeSection } from "./parametrageThemes.js";

// Sections du parametrage : cle (parametre d'adresse ?onglet=, vise par la palette et les liens) et libelle.
export const SECTIONS_PARAMETRAGE = [
  ["types", "Types d'actifs"],
  ["categories-besoin", "Catégories de besoin"],
  ["services", "Services"],
  ["postes", "Postes"],
  ["couts", "Coûts de remplacement"],
  ["marques", "Marques et modèles"],
  ["tickets", "Tickets"],
  ["revue-acces", "Revue des accès"],
  ["mail", "E-mails"],
  ["integrations", "Intégrations"],
  ["evenements-sortants", "Événements sortants"],
  ["apparence", "Apparence"],
  ["pdf", "Modèle de PDF"],
  ["auth", "Authentification"],
  ["etat", "État du scellement"],
];

export const SECTION_PAR_DEFAUT = "types";

// Vue de l'ecran d'apres l'adresse : theme (?theme=, onglets du haut) et section (?onglet=, liste de gauche). Une cle
// de section connue l'emporte et impose son theme ; ?theme= seul ouvre la premiere section du theme ; le retour d'un test
// de connexion Microsoft 365 (?sso_test=) ouvre Authentification ; une cle inconnue ou absente ouvre la premiere section.
export function vueDeAdresse(recherche) {
  const params = new URLSearchParams(recherche || "");
  if (params.get("sso_test")) return { theme: themeDeSection("auth"), section: "auth" };
  const onglet = params.get("onglet");
  if (SECTIONS_PARAMETRAGE.some(([k]) => k === onglet)) return { theme: themeDeSection(onglet), section: onglet };
  const theme = params.get("theme");
  if (sectionsDuTheme(theme).length) return { theme, section: sectionsDuTheme(theme)[0] };
  return { theme: themeDeSection(SECTION_PAR_DEFAUT), section: SECTION_PAR_DEFAUT };
}

export const themeDeAdresse = (recherche) => vueDeAdresse(recherche).theme;
export const sectionDeAdresse = (recherche) => vueDeAdresse(recherche).section;

export const libelleSection = (cle) => SECTIONS_PARAMETRAGE.find(([k]) => k === cle)?.[1] || "";

export const adresseSection = (cle) => `/parametres?theme=${encodeURIComponent(themeDeSection(cle) || THEME_PAR_DEFAUT)}&onglet=${encodeURIComponent(cle)}`;
export const adresseTheme = (theme) => `/parametres?theme=${encodeURIComponent(theme)}`;

// Etat « Enregistre » / « Modifications non enregistrees » d'une carte de reglages : l'empreinte est celle des valeurs
// du dernier enregistrement ; la carte est modifiee des que les valeurs courantes en different.
export const empreinte = (valeurs) => JSON.stringify(valeurs);

export const estModifie = (reference, valeurs) => reference !== null && reference !== undefined && empreinte(valeurs) !== reference;

// Une carte de reglages ne porte qu'une partie des cles d'un reglage commun (les quatre cartes d'E-mails). Enregistrer
// envoie le reglage complet (base : la derniere vue du serveur) avec les seules cles de la carte prises dans le
// brouillon ; annuler et la reprise apres enregistrement ne touchent qu'a ces memes cles. Les brouillons des autres
// cartes restent donc intacts.
export const clesDe = (valeurs, cles) => Object.fromEntries(cles.map((k) => [k, valeurs[k]]));

export const fusionnerCles = (base, valeurs, cles) => ({ ...base, ...clesDe(valeurs, cles) });

// Etat d'un jeton d'API : la revocation l'emporte sur l'expiration.
export function etatJeton(jeton) {
  if (!jeton.actif) return { libelle: "révoqué", ton: "danger" };
  if (jeton.expire) return { libelle: "expiré", ton: "danger" };
  return { libelle: "actif", ton: "ok" };
}

// Mode et usage d'un jeton en badge : le mot porte l'information, le ton la renforce.
export const tonMode = (strict) => (strict ? "ok" : "attention");
export const tonUsage = (usage) => (usage === "assistant" ? "info" : "neutre");

// Connecteur GLPI : etat de chaque ligne d'apercu (import, export), libelle et ton.
export const ETATS_IMPORT_GLPI = {
  nouveau: ["Nouveau", "ok"],
  correspondance: ["Existe dans Kikan (sera lié)", "neutre"],
  homonyme: ["Homonyme dans Kikan", "danger"],
  deja_lie: ["Déjà lié", "neutre"],
  sans_serie: ["Sans numéro de série", "danger"],
  incomplet: ["Nom ou prénom manquant", "danger"],
};
export const ETATS_EXPORT_GLPI = {
  a_creer: ["À créer dans GLPI", "ok"],
  existe_dans_glpi: ["Existe dans GLPI (sera lié)", "neutre"],
  deja_lie: ["Déjà dans GLPI", "neutre"],
  type_non_suivi: ["Type non suivi", "neutre"],
  sans_serie: ["Sans numéro de série", "danger"],
  conflit: ["Déjà lié à une autre fiche", "danger"],
  lien_perdu: ["Lien perdu (introuvable dans GLPI)", "danger"],
};

// { libelle, ton } d'un etat GLPI ; un code inconnu reste lisible tel quel.
export function etatGlpi(table, code) {
  const connu = table[code];
  return connu ? { libelle: connu[0], ton: connu[1] } : { libelle: String(code ?? "-"), ton: "neutre" };
}

// Resume d'une execution GLPI (« cree : 3 ; lie : 1 ») ; vide si rien n'a ete fait.
export const texteResume = (resume) => Object.entries(resume || {}).map(([k, v]) => `${k.replace("_", " : ")} = ${v}`).join(" ; ");

// Demande d'ajout de poste en badge : libelle de postes.js (STATUTS_DEMANDE), ton par statut.
const TONS_DEMANDE = { en_attente: "attention", acceptee: "ok", refusee: "danger", annulee: "neutre" };
export const tonDemande = (code) => TONS_DEMANDE[code] || "neutre";
