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

// Motifs des attributs HTML `pattern`. Le navigateur les compile avec le drapeau `v` des expressions regulieres
// (Chrome 114 et suivants) : un motif invalide dans ce mode est ignore avec un simple avertissement en console, et le
// champ n'est plus controle que par le serveur. Dans une classe de caracteres, le mode `v` exige d'echapper
// ( ) [ ] { } / - \ | : d'ou String.raw et `\-`. Chaque motif est teste par motifs.test.js.

// Identifiant court du systeme d'origine d'un jeton d'API : meme regle que le serveur
// (TokenIn.source, backend/app/routers/integrations.py : ^[a-z][a-z0-9_-]{1,29}$).
export const MOTIF_SOURCE_JETON = String.raw`[a-z][a-z0-9_\-]{1,29}`;
