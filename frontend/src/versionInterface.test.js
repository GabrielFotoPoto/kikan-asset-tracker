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

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  INTERVALLE_MS, MASQUE_MS, RETOUR_ONGLET_MIN_MS, actifsDuHtml, bandeauVisible, creerVeille, interfaceObsolete, verifierInterface,
} from "./versionInterface.js";
import fr from "./i18n/fr.js";
import en from "./i18n/en.js";

const HTML_A = '<html><head><script type="module" crossorigin src="/assets/index-AAAA1111.js"></script>'
  + '<link rel="stylesheet" crossorigin href="/assets/index-BBBB2222.css"></head><body><div id="root"></div></body></html>';
const HTML_B = HTML_A.replace("AAAA1111", "CCCC3333");
const ACTIFS_A = ["/assets/index-AAAA1111.js", "/assets/index-BBBB2222.css"];

const reponse = (corps, ok = true) => ({ ok, text: async () => corps });

test("criteres 1 et 2 : actifsDuHtml releve les fichiers a empreinte, et interfaceObsolete compare", () => {
  assert.deepEqual(actifsDuHtml(HTML_A), ACTIFS_A);
  assert.equal(interfaceObsolete(ACTIFS_A, actifsDuHtml(HTML_A)), false);
  assert.equal(interfaceObsolete(ACTIFS_A, actifsDuHtml(HTML_B)), true);
  // Des fichiers ajoutes a la page a l'execution (chunks charges a la demande) ne comptent pas comme une nouvelle version.
  assert.equal(interfaceObsolete([...ACTIFS_A, "/assets/Assets-ZZZZ9999.js"], actifsDuHtml(HTML_A)), false);
});

test("critere 4 : une page sans fichier a empreinte (maintenance, proxy, mode dev) n'est jamais jugee obsolete", () => {
  assert.deepEqual(actifsDuHtml("<html><body>Maintenance</body></html>"), []);
  assert.equal(interfaceObsolete(ACTIFS_A, []), false);
  assert.equal(interfaceObsolete([], actifsDuHtml(HTML_B)), false);
});

test("verifierInterface : requete anonyme sans cache, et aucune exception ne remonte (critere 4)", async () => {
  let appel;
  const ok = await verifierInterface(async (url, options) => { appel = { url, options }; return reponse(HTML_B); }, () => ACTIFS_A);
  assert.equal(ok, true);
  assert.equal(appel.url, "/index.html");
  assert.equal(appel.options.cache, "no-store");
  assert.equal(appel.options.credentials, "omit");
  assert.equal(await verifierInterface(async () => reponse(HTML_A), () => ACTIFS_A), false);
  assert.equal(await verifierInterface(async () => { throw new TypeError("reseau"); }, () => ACTIFS_A), false);
  assert.equal(await verifierInterface(async () => reponse(HTML_B, false), () => ACTIFS_A), false);
  assert.equal(await verifierInterface(async () => reponse("<html>502 Bad Gateway</html>"), () => ACTIFS_A), false);
  assert.equal(await verifierInterface(async () => ({ ok: true, text: async () => { throw new Error("flux coupe"); } }), () => ACTIFS_A), false);
});

// Horloge et minuterie factices : aucune attente reelle.
function banc({ visible = true, resultat = false } = {}) {
  const etat = { t: 0, visible, resultat, verifs: 0, obsoletes: 0, minuteries: [] };
  const veille = creerVeille({
    verifier: async () => { etat.verifs += 1; return etat.resultat; },
    estVisible: () => etat.visible,
    maintenant: () => etat.t,
    alea: () => 0,
    minuterie: {
      set: (fn, delai) => { etat.minuteries.push({ fn, delai }); return etat.minuteries.length; },
      clear: () => { etat.minuteries.length = 0; },
    },
    surObsolete: () => { etat.obsoletes += 1; },
  });
  return { etat, veille };
}

test("critere 6 : onglet masque, la minuterie tourne mais aucune requete n'est envoyee", async () => {
  const { etat, veille } = banc({ visible: false });
  veille.demarrer();
  assert.equal(etat.minuteries[0].delai, INTERVALLE_MS);
  await etat.minuteries.pop().fn();
  assert.equal(etat.verifs, 0);
  assert.equal(etat.minuteries.length, 1, "la veille se replanifie");
});

test("verification periodique : onglet visible, une requete par echeance et replanification", async () => {
  const { etat, veille } = banc();
  veille.demarrer();
  await etat.minuteries.pop().fn();
  assert.equal(etat.verifs, 1);
  assert.equal(etat.obsoletes, 0);
  assert.equal(etat.minuteries.length, 1);
});

test("critere 1 : une interface perimee est signalee une fois, puis la veille s'arrete (pas de boucle)", async () => {
  const { etat, veille } = banc({ resultat: true });
  veille.demarrer();
  await etat.minuteries.pop().fn();
  assert.equal(etat.obsoletes, 1);
  assert.equal(etat.minuteries.length, 0);
  etat.t = 10 * RETOUR_ONGLET_MIN_MS;
  await veille.auRetourOnglet();
  assert.equal(etat.verifs, 1);
});

test("retour sur l'onglet : verification si la derniere date d'une minute ou plus, sinon aucune", async () => {
  const { etat, veille } = banc();
  veille.demarrer();
  etat.t = RETOUR_ONGLET_MIN_MS - 1;
  await veille.auRetourOnglet();
  assert.equal(etat.verifs, 0);
  etat.t = RETOUR_ONGLET_MIN_MS;
  await veille.auRetourOnglet();
  assert.equal(etat.verifs, 1);
  await veille.auRetourOnglet();
  assert.equal(etat.verifs, 1, "au plus une verification par minute");
});

test("retour sur un onglet masque : aucune requete", async () => {
  const { etat, veille } = banc({ visible: false });
  veille.demarrer();
  etat.t = 10 * RETOUR_ONGLET_MIN_MS;
  await veille.auRetourOnglet();
  assert.equal(etat.verifs, 0);
});

test("arreter annule la minuterie et ignore un retour d'onglet", async () => {
  const { etat, veille } = banc();
  veille.demarrer();
  veille.arreter();
  assert.equal(etat.minuteries.length, 0);
  etat.t = 10 * RETOUR_ONGLET_MIN_MS;
  await veille.auRetourOnglet();
  assert.equal(etat.verifs, 0);
});

test("critere 5 : « Plus tard » masque le bandeau 30 minutes, puis il revient", () => {
  assert.equal(MASQUE_MS, 30 * 60 * 1000);
  assert.equal(bandeauVisible(false, 0, 1000), false, "interface a jour : jamais de bandeau");
  assert.equal(bandeauVisible(true, 0, 1000), true);
  const masqueJusqua = 1000 + MASQUE_MS;
  assert.equal(bandeauVisible(true, masqueJusqua, 1000 + MASQUE_MS - 1), false);
  assert.equal(bandeauVisible(true, masqueJusqua, masqueJusqua), true);
});

test("criteres 3 et 7 : le composant propose sans recharger de force, annonce poliment, via des boutons", () => {
  const source = readFileSync(new URL("./components/BandeauNouvelleVersion.jsx", import.meta.url), "utf8");
  assert.match(source, /role="status"/);
  assert.match(source, /aria-live="polite"/);
  assert.match(source, /<Bouton[^>]*variante="principal"[^>]*onClick=\{recharger\}/);
  assert.match(source, /<Bouton[^>]*onClick=\{plusTard\}/);
  // Un seul appel a reload, dans le gestionnaire du clic : jamais dans un effet ni une minuterie.
  assert.equal(source.match(/location\.reload\(\)/g).length, 1);
  assert.match(source, /const recharger = \(\) => window\.location\.reload\(\)/);
  const main = readFileSync(new URL("./main.jsx", import.meta.url), "utf8");
  assert.match(main, /<BandeauNouvelleVersion \/>/);
});

test("textes du bandeau : memes cles en francais et en anglais, sans tiret long", () => {
  const cles = ["cadre.version.message", "cadre.version.recharger", "cadre.version.plus_tard"];
  for (const cle of cles) {
    assert.ok(fr[cle] && en[cle], cle);
    assert.doesNotMatch(fr[cle] + en[cle], new RegExp("[" + String.fromCharCode(0x2013, 0x2014) + "]"));
  }
  assert.equal(fr["cadre.version.message"], "Une nouvelle version de Kikan est disponible. Enregistrez votre saisie en cours, puis rechargez la page.");
});
