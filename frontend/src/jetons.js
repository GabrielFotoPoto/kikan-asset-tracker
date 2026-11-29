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
