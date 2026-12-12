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

// Marqueur de suspicion de securite (lot interface) : etat affiche, droit d'ecarter, libelles, et absence de trace cote salarie.
// Criteres S1 a S9 de la PR. Donnees fictives uniquement.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { libelleSuspicion } from "./format.js";
import { t } from "./i18n.js";
import { MESSAGE_SUSPICION_ECARTEE, descriptionSuspicion, etatSuspicion, messageSuspicionEcartee, peutEcarterSuspicion } from "./support.js";

const lire = (chemin) => readFileSync(new URL(chemin, import.meta.url), "utf8");
const ticket = (extra = {}) => ({ id: 1, reference: "TKT-DEMO-0101", statut: "nouveau", niveau_securite: "aucun", suspicion_securite: "aucune", ...extra });

test("S1 liste : « Hameçonnage » et « Vol », jamais « Phishing » dans un libelle affiche", () => {
  assert.equal(libelleSuspicion("phishing"), "Hameçonnage");
  assert.equal(libelleSuspicion("vol"), "Vol");
  assert.deepEqual(etatSuspicion(ticket({ suspicion_securite: "phishing" })), { etat: "posee", code: "phishing", libelle: "Hameçonnage" });
  assert.deepEqual(etatSuspicion(ticket({ suspicion_securite: "vol" })), { etat: "posee", code: "vol", libelle: "Vol" });
});

test("S2 aucune suspicion : aucun marqueur (aucune, valeur absente, ticket sans le champ)", () => {
  assert.equal(etatSuspicion(ticket()), null);
  assert.equal(etatSuspicion({ id: 1, statut: "nouveau" }), null);
  assert.equal(etatSuspicion(null), null);
});

test("S3 une suspicion ecartee reste visible, sans nature", () => {
  assert.deepEqual(etatSuspicion(ticket({ suspicion_securite: "ecartee" })), { etat: "ecartee" });
});

test("S4 droits : seule une suspicion posee, sur un ticket ouvert, peut etre ecartee", () => {
  assert.equal(peutEcarterSuspicion(ticket({ suspicion_securite: "phishing" })), true);
  assert.equal(peutEcarterSuspicion(ticket({ suspicion_securite: "vol", statut: "en_attente" })), true);
  for (const statut of ["ferme", "annule"]) {
    assert.equal(peutEcarterSuspicion(ticket({ suspicion_securite: "phishing", statut })), false, statut);
  }
  assert.equal(peutEcarterSuspicion(ticket({ suspicion_securite: "ecartee" })), false);
  assert.equal(peutEcarterSuspicion(ticket()), false);
  assert.equal(peutEcarterSuspicion({ id: 1, statut: "nouveau" }), false);
});

test("S5 le texte de l'encadre ne promet rien de faux : niveau, ticket clos, suspicion ecartee", () => {
  const posee = descriptionSuspicion(ticket({ suspicion_securite: "phishing" }));
  assert.match(posee, /Aucun niveau de sécurité n'est appliqué/);
  assert.match(posee, /écartez la suspicion/);
  const close = descriptionSuspicion(ticket({ suspicion_securite: "phishing", statut: "ferme" }));
  assert.doesNotMatch(close, /écartez/);
  assert.match(close, /ticket est clos/);
  const qualifie = descriptionSuspicion(ticket({ suspicion_securite: "phishing", niveau_securite: "signale" }));
  assert.doesNotMatch(qualifie, /Aucun niveau de sécurité n'est appliqué/);
  const ecartee = descriptionSuspicion(ticket({ suspicion_securite: "ecartee" }));
  assert.match(ecartee, /Écartée par l'informatique/);
  assert.doesNotMatch(ecartee, /\d{2}\/\d{2}\/\d{4}/, "aucune date inventee : l'API n'en fournit pas");
  assert.equal(descriptionSuspicion(ticket()), null);
});

test("S6 le message annonce « Suspicion écartée. »", () => {
  assert.equal(MESSAGE_SUSPICION_ECARTEE, "Suspicion écartée.");
  assert.equal(messageSuspicionEcartee(), "Suspicion écartée.");
});

test("S7 salarie : aucune trace de la suspicion dans les pages et composants du portail", () => {
  for (const f of ["./pages/MesTickets.jsx", "./pages/MonTicketDetail.jsx", "./pages/MonMateriel.jsx"]) {
    const source = lire(f);
    assert.doesNotMatch(source, /suspicion_securite|BadgeSuspicion|etatSuspicion|peutEcarterSuspicion/, f);
  }
});

test("S8 la fiche et la liste ne montrent le marqueur qu'a partir du champ serveur, et le bouton passe par la garde et la confirmation", () => {
  const fiche = lire("./pages/TicketDetail.jsx");
  assert.match(fiche, /peutEcarterSuspicion\(ticket\)/);
  assert.match(fiche, /\/securite\/suspicion/);
  const action = fiche.match(/const ecarterSuspicion = async[\s\S]*?\n {2}\};/)?.[0] || "";
  assert.match(action, /await confirmer\(/);
  assert.match(action, /confirmLabel: t\("tickets\.detail\.ecarter_suspicion"\)/);
  assert.equal(t("tickets.detail.ecarter_suspicion"), "Écarter la suspicion");
  assert.doesNotMatch(action, /danger/, "action non destructive : bouton de confirmation bleu");
  assert.doesNotMatch(action, /motif|requireText/, "aucun motif a saisir");
  assert.match(fiche, /messageSuspicionEcartee\(\)/);
  assert.match(lire("./pages/Tickets.jsx"), /BadgeSuspicion/);
});

test("S9 styles : pointille ambre pour la suspicion posee, bordure pleine neutre pour l'ecartee, aucune couleur en dur", () => {
  const css = lire("./styles.css");
  const posee = css.match(/\.k-badge\.suspicion\s*\{([^}]*)\}/)?.[1] || "";
  const ecartee = css.match(/\.k-badge\.ecartee\s*\{([^}]*)\}/)?.[1] || "";
  assert.match(posee, /dashed/);
  assert.match(posee, /var\(--warn\)/);
  assert.match(ecartee, /solid/);
  assert.match(ecartee, /var\(--field\)/);
  for (const bloc of [posee, ecartee]) assert.doesNotMatch(bloc, /#[0-9a-f]{3,8}\b|rgb\(/i);
  assert.match(css, /\.k-encadre\.neutre\s*\{/);
});
