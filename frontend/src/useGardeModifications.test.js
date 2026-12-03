/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Mistral, Mistral AI).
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

// Garde des modifications non enregistrees du parametrage (rechargement, fermeture, boutons retour) : la logique
// pure de la sentinelle d'historique et la decision sur popstate, testees ici sans navigateur avec une fausse
// historique. Le branchement dans la page et le comportement en vrai navigateur sont testes par le parcours e2e
// (tests/e2e/parcours/19-parametres-cartes.spec.js). Fichier en ASCII strict.
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  MARQUEUR_SENTINELLE, decisionSurPopstate, estSurSentinelle, pousserSentinelle, retirerSentinelle,
} from "./useGardeModifications.js";

// Fausse historique : pile d'entrees avec leur etat, comme window.history (pushState empile et tronque l'avant,
// back recule d'une entree et rend faux au fond de la pile).
class FausseHistoire {
  constructor() {
    this.entrees = [{ etat: { usr: null, key: "k1", idx: 3 } }];
    this.position = 0;
  }
  get state() { return this.entrees[this.position].etat; }
  pushState(etat) { this.entrees = this.entrees.slice(0, this.position + 1); this.entrees.push({ etat }); this.position += 1; }
  back() {
    if (this.position === 0) return false;
    this.position -= 1;
    return true;
  }
}

test("la sentinelle garde l'etat du routeur : meme usr, meme cle, meme index, marque en plus", () => {
  const h = new FausseHistoire();
  assert.equal(estSurSentinelle(h), false, "rien avant d'en pousser une");
  pousserSentinelle(h, "/parametres?onglet=mail");
  assert.equal(estSurSentinelle(h), true);
  const etat = h.state;
  assert.equal(etat.usr, null, "usr recopie");
  assert.equal(etat.key, "k1", "cle recopiee");
  assert.equal(etat.idx, 3, "index recopie : le routeur verra un popstate a delta nul");
  assert.equal(etat[MARQUEUR_SENTINELLE], true, "marque de la sentinelle");
});

test("retirer la sentinelle recule d'une entree et ne fait rien sans sentinelle", () => {
  const h = new FausseHistoire();
  assert.equal(retirerSentinelle(h), false, "rien a retirer : pas de retour parti");
  assert.equal(h.position, 0, "aucun retour tente");
  pousserSentinelle(h, "/parametres?onglet=mail");
  assert.equal(retirerSentinelle(h), true);
  assert.equal(h.position, 0, "revenu sur l'entree de la page, silencieux");
  assert.equal(estSurSentinelle(h), false, "la marque n'est plus sur l'entree courante");
});

test("decision sur popstate : seule la page modifiee, sur place, pas encore partie, demande confirmation", () => {
  const garder = { modifie: true, sortieConfirmee: false, retourInterne: false, surSentinelle: false, memeAdresse: true };
  assert.equal(decisionSurPopstate(garder), "garder");
  assert.equal(decisionSurPopstate({ ...garder, modifie: false }), "ignorer", "rien a garder sans modification");
  assert.equal(decisionSurPopstate({ ...garder, retourInterne: true }), "ignorer", "retrait de la sentinelle apres enregistrement");
  assert.equal(decisionSurPopstate({ ...garder, sortieConfirmee: true }), "ignorer", "depart confirme : on laisse partir");
  assert.equal(decisionSurPopstate({ ...garder, surSentinelle: true }), "ignorer", "retour sur la sentinelle : la page n'a pas bouge");
  assert.equal(decisionSurPopstate({ ...garder, memeAdresse: false }), "ignorer", "depart vers une autre adresse deja pris : trop tard");
});
