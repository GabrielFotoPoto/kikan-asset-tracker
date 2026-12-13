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

// Detection d'une nouvelle interface en ligne : on relit index.html (revalide a chaque visite, voir nginx.conf) et on
// compare ses fichiers a empreinte (/assets/...) a ceux de la page chargee. Aucune donnee personnelle, aucun cookie.
export const INTERVALLE_MS = 5 * 60 * 1000;
export const ALEA_MS = 30 * 1000;
export const RETOUR_ONGLET_MIN_MS = 60 * 1000;
export const MASQUE_MS = 30 * 60 * 1000;

const MOTIF_ACTIF = /(?:src|href)="(\/assets\/[^"]+)"/g;

export function actifsDuHtml(html) {
  const trouves = [...String(html).matchAll(MOTIF_ACTIF)].map((m) => m[1]);
  return [...new Set(trouves)];
}

export function actifsDeLaPage(doc = globalThis.document) {
  return [...doc.querySelectorAll("script[src], link[href]")]
    .map((el) => el.getAttribute("src") || el.getAttribute("href"))
    .filter((url) => url && url.startsWith("/assets/"));
}

// Obsolete si un fichier de l'index en ligne manque a la page. Les fichiers ajoutes a la page a l'execution (chunks
// charges a la demande) ne comptent pas. Sans fichier d'un cote (mode dev, page de maintenance), on ne conclut rien.
export function interfaceObsolete(actifsPage, actifsEnLigne) {
  if (actifsPage.length === 0 || actifsEnLigne.length === 0) return false;
  const connus = new Set(actifsPage);
  return actifsEnLigne.some((url) => !connus.has(url));
}

export async function verifierInterface(chercher, lireActifsPage) {
  try {
    const reponse = await chercher("/index.html", { cache: "no-store", credentials: "omit" });
    if (!reponse.ok) return false;
    return interfaceObsolete(lireActifsPage(), actifsDuHtml(await reponse.text()));
  } catch {
    return false;
  }
}

export const bandeauVisible = (obsolete, masqueJusqua, maintenant) => obsolete && maintenant >= masqueJusqua;

// Veille : une verification toutes les 5 minutes (plus un alea) onglet visible, et au retour sur l'onglet (au plus une par
// minute). Elle s'arrete des que l'interface est jugee obsolete : une seule alerte, jamais de boucle.
export function creerVeille({ verifier, estVisible, surObsolete, maintenant = Date.now, alea = Math.random,
  minuterie = { set: (fn, delai) => setTimeout(fn, delai), clear: (id) => clearTimeout(id) } }) {
  let actif = false;
  let enCours = false;
  let derniere = 0;
  let identifiant = null;

  const verifierMaintenant = async () => {
    if (enCours) return;
    enCours = true;
    derniere = maintenant();
    try {
      if (await verifier()) {
        actif = false;
        minuterie.clear(identifiant);
        surObsolete();
      }
    } finally {
      enCours = false;
    }
  };

  const planifier = () => {
    if (!actif) return;
    identifiant = minuterie.set(async () => {
      if (estVisible()) await verifierMaintenant();
      planifier();
    }, INTERVALLE_MS + alea() * ALEA_MS);
  };

  return {
    demarrer() { actif = true; derniere = maintenant(); planifier(); },
    arreter() { actif = false; minuterie.clear(identifiant); },
    async auRetourOnglet() {
      if (!actif || !estVisible() || maintenant() - derniere < RETOUR_ONGLET_MIN_MS) return;
      await verifierMaintenant();
    },
  };
}
