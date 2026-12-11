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

import { t } from "./i18n.js";

// Texte extrait de la charte (RGAA 1.1 et 1.8) : textes d'interface et noms accessibles des pages (fonctions pures).
// Le texte est une aide a la lecture : le document signe reste le PDF de la charte.

export const titreBloc = () => t("chartes.viewer.titre_bloc");
export const phraseAide = () => t("chartes.viewer.phrase_aide");
export const messageTronque = () => t("chartes.viewer.message_tronque");

export const TITRE_BLOC = titreBloc();
export const PHRASE_AIDE = phraseAide();
export const MESSAGE_TRONQUE = messageTronque();

const vide = (texte) => !String(texte || "").trim();

// Nom accessible d'une image de page. Avant le chargement du texte, ou si la page n'en a pas, il reste le nom court :
// pas de renvoi vers une zone qui ne contiendrait rien pour cette page.
export function altPage(numero, total, texte) {
  const page = texte && ["complet", "partiel"].includes(texte.statut) ? texte.pages.find((p) => p.page === numero) : null;
  return page && !vide(page.texte)
    ? t("chartes.viewer.alt_page_avec_texte", { numero, total })
    : t("chartes.viewer.alt_page", { numero, total });
}

// Message qui remplace tout le texte (statut absent ou illisible) ; null sinon.
export function messageStatut(texte) {
  if (texte.statut === "absent") return t("chartes.viewer.message_absent");
  if (texte.statut === "illisible") return t("chartes.viewer.message_illisible");
  return null;
}

export const messagePage = (page) => (vide(page.texte) ? t("chartes.viewer.message_page_vide") : null);

export const repereTexte = (numero, total) => t("chartes.viewer.repere_texte", { numero, total });

export const empreinteCourte = (sha256) => (sha256 ? String(sha256).slice(0, 12) : "");
