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

export const IDENTIFIANTS_REFUSES = "Identifiant ou mot de passe incorrect.";

// Message d'un echec de connexion. Le serveur repond le meme 401 pour un compte inconnu, un mot de passe faux ou un
// compte desactive : l'ecran affiche donc un seul message, qui ne revele jamais si le compte existe.
export function messageConnexion(status, texteServeur) {
  if (status === 401) return t("cadre.connexion.identifiants_refuses");
  return texteServeur;
}
