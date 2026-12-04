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

// Aide a la lecture de la charte (lot P5-1, #166) : fonctions pures du bloc « Texte de la charte » de PolicyViewer.

export const PHRASE_AIDE_LECTURE =
  "Ce texte est extrait automatiquement du document pour en faciliter la lecture. " +
  "Le document signé est le PDF de la charte, affiché en pages ci-dessus ; en cas de différence, c'est lui qui fait foi.";

export const PHRASE_TRONQUE = "Texte tronqué : lisez les pages en images ci-dessus.";

export const PHRASE_PAGE_SANS_TEXTE =
  "Cette page ne contient pas de texte lisible, consultez l'image de la page.";

// Nom accessible d'une image de page : enrichi quand le texte de la page est disponible.
export function altPageCharte(rang, total, texte) {
  const court = `Charte, page ${rang} sur ${total}`;
  if (!texte || texte.statut === "absent" || texte.statut === "illisible") return court;
  if ((texte.pages_sans_texte || []).includes(rang)) return court;
  return `${court}. Texte de cette page : voir la zone « Texte de la charte » sous les pages.`;
}

// Message affiché à la place du texte quand le document n'a pas de texte exploitable (null sinon).
export function messageStatutTexte(statut) {
  if (statut === "absent") {
    return "Ce document ne contient pas de texte lisible : consultez les pages en images ci-dessus.";
  }
  if (statut === "illisible") {
    return "Le texte de ce document n'a pas pu être extrait correctement : consultez les pages en images ci-dessus.";
  }
  return null;
}
