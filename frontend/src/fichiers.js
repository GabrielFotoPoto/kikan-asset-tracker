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

// Fichiers CSV echanges avec le serveur. Un CSV d'Excel peut etre en Windows-1252 : le navigateur ne doit pas le decoder
// (File.text() lit toujours en UTF-8 et remplace les accents par U+FFFD). On transmet ses octets, le serveur les decode.

// BOM UTF-8 en tete d'un CSV enregistre sur le poste : Excel l'ouvre alors en UTF-8 (accents intacts). Ecrit par son code :
// le caractere lui-meme est invisible dans le source.
export const BOM_UTF8 = String.fromCharCode(0xfeff);

const TRANCHE = 0x8000; // String.fromCharCode accepte un nombre limite d'arguments

// Octets d'un fichier (ArrayBuffer ou Uint8Array) en base64, pour les envoyer tels quels dans un corps JSON.
export function octetsEnBase64(octets) {
  const vue = octets instanceof Uint8Array ? octets : new Uint8Array(octets);
  let binaire = "";
  for (let i = 0; i < vue.length; i += TRANCHE) {
    binaire += String.fromCharCode(...vue.subarray(i, i + TRANCHE));
  }
  return btoa(binaire);
}

// Nom propose par le serveur dans Content-Disposition : le nom exact (filename*=UTF-8''..., accents compris) prime sur le repli
// ASCII (filename="..."), comme dans un navigateur. Null si l'en-tete n'en donne aucun.
export function nomServi(entete) {
  const texte = entete || "";
  const exact = /filename\*=UTF-8''([^;\s]+)/i.exec(texte)?.[1];
  if (exact) {
    try {
      return decodeURIComponent(exact);
    } catch {
      // encodage invalide : on garde le repli ASCII
    }
  }
  return /filename="([^"]+)"/.exec(texte)?.[1] || null;
}
