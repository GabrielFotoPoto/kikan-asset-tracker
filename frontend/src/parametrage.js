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

import { t } from "./i18n.js";
import { THEME_PAR_DEFAUT, sectionsDuTheme, themeDeSection } from "./parametrageThemes.js";

const CLES_SECTIONS = [
  "types", "categories-besoin", "services", "postes", "couts", "marques",
  "tickets", "revue-acces", "mail", "accueil", "integrations", "evenements-sortants",
  "apparence", "pdf", "auth", "etat", "previsions",
];

// Sections du parametrage : cle (parametre d'adresse ?onglet=, vise par la palette et les liens) et libelle dans la langue active.
export const SECTIONS_PARAMETRAGE = CLES_SECTIONS.map((cle) => {
  const ligne = [cle];
  Object.defineProperty(ligne, 1, { get: () => t(`parametrage.section.${cle}`), enumerable: true });
  ligne.length = 2;
  return ligne;
});

export const SECTION_PAR_DEFAUT = "types";

// Vue de l'ecran d'apres l'adresse : theme (?theme=, onglets du haut) et section (?onglet=, liste de gauche). Une cle
// de section connue l'emporte et impose son theme ; ?theme= seul ouvre la premiere section du theme ; le retour d'un test
// de connexion Microsoft 365 (?sso_test=) ouvre Authentification ; une cle inconnue ou absente ouvre la premiere section.
export function vueDeAdresse(recherche) {
  const params = new URLSearchParams(recherche || "");
  if (params.get("sso_test")) return { theme: themeDeSection("auth"), section: "auth" };
  const onglet = params.get("onglet");
  if (CLES_SECTIONS.includes(onglet)) return { theme: themeDeSection(onglet), section: onglet };
  const theme = params.get("theme");
  if (sectionsDuTheme(theme).length) return { theme, section: sectionsDuTheme(theme)[0] };
  return { theme: themeDeSection(SECTION_PAR_DEFAUT), section: SECTION_PAR_DEFAUT };
}

export const themeDeAdresse = (recherche) => vueDeAdresse(recherche).theme;
export const sectionDeAdresse = (recherche) => vueDeAdresse(recherche).section;

export const libelleSection = (cle) => (CLES_SECTIONS.includes(cle) ? t(`parametrage.section.${cle}`) : "");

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

// Saisie du reglage des sortis recents : entier strict dans les bornes affichees, sinon null.
export function joursSortisRecentsValides(saisie, min, max) {
  const texte = String(saisie ?? "").trim();
  if (!/^\d+$/.test(texte)) return null;
  const valeur = Number(texte);
  return valeur >= min && valeur <= max ? valeur : null;
}

// Etat d'un jeton d'API : la revocation l'emporte sur l'expiration.
export function etatJeton(jeton) {
  if (!jeton.actif) return { libelle: t("parametrage.jeton.revoque"), ton: "danger" };
  if (jeton.expire) return { libelle: t("parametrage.jeton.expire"), ton: "danger" };
  return { libelle: t("parametrage.jeton.actif"), ton: "ok" };
}

// Mode et usage d'un jeton en badge : le mot porte l'information, le ton la renforce.
export const tonMode = (strict) => (strict ? "ok" : "attention");
export const tonUsage = (usage) => (usage === "assistant" ? "info" : "neutre");

function tableGlpi(prefixe, tons) {
  return Object.fromEntries(Object.entries(tons).map(([code, ton]) => {
    const paire = [undefined, ton];
    Object.defineProperty(paire, 0, { get: () => t(`${prefixe}.${code}`), enumerable: true });
    return [code, paire];
  }));
}

// Connecteur GLPI : etat de chaque ligne d'apercu (import, export), libelle dans la langue active et ton.
export const ETATS_IMPORT_GLPI = tableGlpi("parametrage.glpi.import", {
  nouveau: "ok",
  correspondance: "neutre",
  homonyme: "danger",
  deja_lie: "neutre",
  sans_serie: "danger",
  incomplet: "danger",
});
export const ETATS_EXPORT_GLPI = tableGlpi("parametrage.glpi.export", {
  a_creer: "ok",
  existe_dans_glpi: "neutre",
  deja_lie: "neutre",
  type_non_suivi: "neutre",
  sans_serie: "danger",
  conflit: "danger",
  lien_perdu: "danger",
});

// { libelle, ton } d'un etat GLPI ; un code inconnu reste lisible tel quel.
export function etatGlpi(table, code) {
  const connu = Object.hasOwn(table, code) ? table[code] : null;
  return connu ? { libelle: connu[0], ton: connu[1] } : { libelle: String(code ?? "-"), ton: "neutre" };
}

// Resume d'une execution GLPI (« cree : 3 ; lie : 1 ») ; vide si rien n'a ete fait.
export const texteResume = (resume) => Object.entries(resume || {}).map(([k, v]) => `${k.replace("_", " : ")} = ${v}`).join(" ; ");

// Demande d'ajout de poste en badge : libelle de postes.js (STATUTS_DEMANDE), ton par statut.
const TONS_DEMANDE = { en_attente: "attention", acceptee: "ok", refusee: "danger", annulee: "neutre" };
export const tonDemande = (code) => TONS_DEMANDE[code] || "neutre";
