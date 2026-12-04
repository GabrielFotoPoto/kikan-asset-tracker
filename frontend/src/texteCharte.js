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

// Texte extrait de la charte (RGAA 1.1 et 1.8) : textes d'interface et noms accessibles des pages (fonctions pures).
// Le texte est une aide a la lecture : le document signe reste le PDF de la charte.

export const TITRE_BLOC = "Texte de la charte (aide à la lecture)";

export const PHRASE_AIDE = "Ce texte est extrait automatiquement du document pour en faciliter la lecture. "
  + "Le document signé est le PDF de la charte, affiché en pages ci-dessus ; en cas de différence, c'est lui qui fait foi. "
  + "Le texte extrait peut contenir du texte masqué (invisible à l'écran) ou omettre du texte visible.";

const MESSAGE_ABSENT = "Le texte n'est pas disponible : ce document ne contient pas de texte sélectionnable. Lisez les pages en images.";
const MESSAGE_ILLISIBLE = "Le texte n'est pas lisible : l'encodage des caractères de ce document est défectueux. Lisez les pages en images.";
const MESSAGE_PAGE_VIDE = "Cette page ne contient pas de texte lisible, consultez l'image de la page.";
export const MESSAGE_TRONQUE = "Texte tronqué : lisez les pages en images.";

const vide = (texte) => !String(texte || "").trim();

// Nom accessible d'une image de page. Avant le chargement du texte, ou si la page n'en a pas, il reste le nom court :
// pas de renvoi vers une zone qui ne contiendrait rien pour cette page.
export function altPage(numero, total, texte) {
  const nom = `Charte, page ${numero} sur ${total}`;
  const page = texte && ["complet", "partiel"].includes(texte.statut) ? texte.pages.find((p) => p.page === numero) : null;
  return page && !vide(page.texte) ? `${nom}. Texte de cette page : voir la zone « Texte de la charte » sous les pages.` : nom;
}

// Message qui remplace tout le texte (statut absent ou illisible) ; null sinon.
export function messageStatut(texte) {
  if (texte.statut === "absent") return MESSAGE_ABSENT;
  if (texte.statut === "illisible") return MESSAGE_ILLISIBLE;
  return null;
}

export const messagePage = (page) => (vide(page.texte) ? MESSAGE_PAGE_VIDE : null);

export const repereTexte = (numero, total) => `Page ${numero} sur ${total}`;

export const empreinteCourte = (sha256) => (sha256 ? String(sha256).slice(0, 12) : "");
