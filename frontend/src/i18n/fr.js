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
// Dictionnaire francais : langue par defaut et langue de repli. Cles plates "domaine.element".
// Parametres : {nom}. Pluriel : paire "cle.one" / "cle.other" avec {n} (voir tn() dans ../i18n.js).
// Toute cle ajoutee ici doit l'etre aussi dans en.js (test de parite : i18n.test.js).
export default {
  "connexion.se_connecter": "Se connecter",
  "connexion.en_cours": "Connexion...",
  "connexion.secours": "Connexion de secours (mot de passe)",
  "commun.resultats.one": "{n} résultat",
  "commun.resultats.other": "{n} résultats",
};
