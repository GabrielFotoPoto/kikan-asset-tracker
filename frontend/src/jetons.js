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

// Jetons de l'API d'integration : droits proposes a la creation et mode (strict ou souple) face aux valeurs hors referentiel.
// Le serveur controle seul les droits et le mode ; ces textes ne font qu'expliquer le choix a l'administrateur.

export const DROITS_API = [
  ["assets_lecture", "Lire le materiel"], ["assets_ecriture", "Ecrire le materiel"],
  ["users_lecture", "Lire les salaries"], ["users_ecriture", "Ecrire les salaries"],
  ["tickets_lecture", "Lire les tickets (droit sensible : textes libres)"],
  ["tickets_ecriture", "Ecrire les tickets"],
  ["tickets_interne", "Lire et ecrire les notes internes"],
  ["referentiels_lecture", "Lire les referentiels (services, types de materiel, categories de besoin, natures de ticket, entites du perimetre, postes)",
    "Lire les referentiels"],
  ["postes_demande", "Demander l'ajout d'un poste (la liste ne change qu'apres validation par l'informatique)", "Demander un poste"],
];

// Un outil lit les valeurs autorisees avant d'ecrire : le droit de lecture des referentiels est propose d'emblee.
export const DROITS_PAR_DEFAUT = ["assets_lecture", "assets_ecriture", "referentiels_lecture"];

export const AIDE_REFERENTIELS = "Coche par defaut : un outil lit les valeurs autorisees avant d'ecrire. Aucune donnee personnelle.";

export const MODES = {
  strict: {
    titre: "Strict (recommande)",
    aide: "Une valeur absente des listes (service, type de materiel) est refusee : la liste ne change jamais.",
  },
  souple: {
    titre: "Souple",
    aide: "Une valeur inconnue est ajoutee a la liste (comportement des jetons crees avant cette version).",
  },
};

export const AIDE_MODIFICATION = "Le mode reste modifiable apres la creation, depuis la liste des jetons.";

export const cleMode = (strict) => (strict ? "strict" : "souple");

// Libelle court dans la liste quand il existe (troisieme element), sinon celui du formulaire.
export const libelleDroits = (droits) => droits.map((d) => {
  const droit = DROITS_API.find(([k]) => k === d);
  return droit ? droit[2] || droit[1] : d;
}).join(", ");

// Texte de la fenetre de confirmation avant de changer le mode d'un jeton existant.
export function confirmationMode(nom, versStrict) {
  if (versStrict) {
    return {
      title: `Passer le jeton « ${nom} » en mode strict ?`,
      message: `${MODES.strict.aide} L'outil qui utilise ce jeton verra refusees les valeurs qu'il ajoutait jusqu'ici aux listes.`,
      confirmLabel: "Passer en strict",
      danger: false,
    };
  }
  return {
    title: `Passer le jeton « ${nom} » en mode souple ?`,
    message: `${MODES.souple.aide} L'outil qui utilise ce jeton pourra donc creer des services et des types de materiel sans controle.`,
    confirmLabel: "Passer en souple",
    danger: true,
  };
}

// Usage d'un jeton (lot 0c) : un outil ecrit directement ; un assistant agit pour une personne connectee et toute ecriture
// attend son clic dans Kikan. Outil -> assistant possible, jamais l'inverse ; mode souple interdit a un assistant.
export const USAGES = {
  outil: { titre: "Outil automatique (import, inventaire)", aide: "ecrit directement, dans ses droits et son perimetre." },
  assistant: {
    titre: "Assistant qui agit pour une personne connectee",
    aide: "toute ecriture attend la validation de cette personne dans Kikan.",
  },
};

export const ROLES_DELEGANTS = [["rh", "Role RH"], ["informatique", "Role informatique"]];

export const AIDE_ASSISTANT = "L'assistant ne voit et ne propose que ce que le jeton et la personne ont le droit de faire, dans leurs deux "
  + "perimetres. Confirmation valable 5 minutes, delegation 30 minutes au plus (fixes, non reglables). Un jeton ne peut jamais valider.";

export const SOUPLE_INTERDIT = "impossible pour un assistant";

export const AIDE_SENS_UNIQUE = "Un jeton « outil » peut passer en « assistant » ; l'inverse est impossible (creer un nouveau jeton). "
  + "Les jetons existants restent « outil ».";

// Libelle d'un droit selon l'usage : les ecritures de salaries et de materiel d'un assistant passent par la validation humaine
// (seules operations confirmables du lot 0c ; voir CONFIRMABLES dans backend/app/confirmation_regles.py).
// Toute autre ecriture directe est refusee a un assistant par le serveur (apitoken.py).
const ECRITURES_CONFIRMEES = ["users_ecriture", "assets_ecriture"];
// Droits qu'un assistant ne peut jamais exercer : le serveur refuse ces ecritures (403 confirmation_requise).
const DROITS_IMPOSSIBLES_ASSISTANT = ["tickets_ecriture"];

export const droitImpossible = (cle, usage) => usage === "assistant" && DROITS_IMPOSSIBLES_ASSISTANT.includes(cle);

// Droits reellement exercables avec cet usage : ceux d'un assistant sans les droits impossibles.
export const droitsUtilisables = (droits, usage) => (droits || []).filter((d) => !droitImpossible(d, usage));

export function libelleDroit(cle, libelle, usage) {
  if (usage !== "assistant") return libelle;
  if (ECRITURES_CONFIRMEES.includes(cle)) return `${libelle} (sous validation humaine)`;
  return droitImpossible(cle, usage) ? `${libelle} (impossible pour un assistant)` : libelle;
}

// Passage du formulaire a un autre usage : un assistant perd les droits impossibles (case decochee et desactivee), le mode
// strict lui est impose et un outil n'a pas de roles delegants.
export function formulairePourUsage(form, usage) {
  const versAssistant = usage === "assistant";
  return {
    ...form, usage, droits: droitsUtilisables(form.droits, usage),
    strict: versAssistant ? true : form.strict, roles: versAssistant ? form.roles : [],
  };
}

// Bouton "Creer le jeton" : au moins un droit utilisable et, pour un assistant, au moins un role delegant.
export const creationPossible = (form) => droitsUtilisables(form.droits, form.usage).length > 0
  && (form.usage !== "assistant" || form.roles.length > 0);

export const CONVERSION_SANS_DROIT = "Ce jeton n'aurait plus aucun droit utilisable par un assistant (l'ecriture des tickets "
  + "lui est impossible) : creez plutot un nouveau jeton assistant.";

// Passage outil -> assistant d'un jeton existant : refuse s'il ne resterait aucun droit utilisable, sinon les droits
// impossibles sont signales (ils restent inoperants : le serveur refuse ces ecritures a un assistant).
export function bilanConversion(droits) {
  const utilisables = droitsUtilisables(droits, "assistant");
  const perdus = (droits || []).filter((d) => droitImpossible(d, "assistant"));
  return { possible: utilisables.length > 0, perdus };
}

export const libelleRoles = (roles) => (roles || []).map((r) => (r === "rh" ? "RH" : r)).join(", ");

// Fenetre de confirmation du passage outil -> assistant (sens unique).
export function confirmationUsage(nom, etaitSouple, droitsPerdus = []) {
  const perdus = droitsPerdus.length
    ? ` Droit inoperant pour un assistant, qui ne sera plus exerce : ${libelleDroits(droitsPerdus)}.` : "";
  return {
    title: `Exiger la validation humaine pour le jeton « ${nom} » ?`,
    message: `Le jeton devient un assistant : ${USAGES.assistant.aide} Ce passage est definitif (un assistant ne redevient jamais outil)`
      + (etaitSouple ? " et le mode strict est impose." : ".") + perdus,
    confirmLabel: "Exiger la validation humaine",
    danger: false,
  };
}
