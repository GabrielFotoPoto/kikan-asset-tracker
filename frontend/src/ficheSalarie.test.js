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

// Tests du formulaire de modification d'un salarie : node --test frontend/src/ficheSalarie.test.js (aucune dependance).
import assert from "node:assert/strict";
import { test } from "node:test";
import { CHAMPS_FORMULAIRE, chargeurDeFiche, ficheComplete, formulaireSalarie } from "./ficheSalarie.js";

const complete = {
  id: 4, matricule: "ZZ-004", acronyme: "ZZF", nom: "Fictif", prenom: "Alex", entite_id: 2, service: "Compta",
  code_poste: "ZZP", email: "alex.fictif@exemple.test", statut: "actif", date_arrivee: "2026-01-05", date_sortie: null,
  compteur_documents: 3, cree_le: "2026-01-01T00:00:00", maj_le: "2026-01-02T00:00:00",
};
// Forme de la liste GET /users pour rh et lecture : sans e-mail, acronyme ni champs techniques.
const reduite = { id: 4, matricule: "ZZ-004", nom: "Fictif", prenom: "Alex", entite_id: 2, service: "Compta",
  code_poste: "ZZP", statut: "actif", date_arrivee: "2026-01-05", date_sortie: null };

test("le formulaire reprend tous les champs de la fiche complete", () => {
  const f = formulaireSalarie(complete);
  assert.equal(f.email, "alex.fictif@exemple.test");
  assert.equal(f.acronyme, "ZZF");
  assert.equal(f.entite_id, 2);
  assert.equal(f.date_sortie, "");
  assert.deepEqual(Object.keys(f).sort(), [...CHAMPS_FORMULAIRE].sort());
});

test("le formulaire ne porte pas les champs techniques", () => {
  const f = formulaireSalarie(complete);
  for (const k of ["id", "compteur_documents", "cree_le", "maj_le"]) assert.ok(!(k in f), k);
});

test("une ligne de liste reduite n'est pas une fiche complete", () => {
  assert.equal(ficheComplete(reduite), false);
  assert.equal(ficheComplete(complete), true);
  assert.equal(ficheComplete(null), false);
});

test("une fiche complete sans e-mail (null) reste complete", () => {
  assert.equal(ficheComplete({ ...complete, email: null, acronyme: null }), true);
});

test("entite absente : chaine vide, pas undefined", () => {
  assert.equal(formulaireSalarie({ ...complete, entite_id: null }).entite_id, "");
});

// Lecture simulee : chaque demande attend que le test la resolve ou la rejette, dans l'ordre choisi.
function lectureManuelle() {
  const attentes = new Map();
  const lire = (id) => new Promise((resolve, reject) => attentes.set(id, { resolve, reject }));
  return { lire, attentes };
}

test("deux clics rapides : la premiere reponse arrivee en retard est ignoree", async () => {
  const { lire, attentes } = lectureManuelle();
  const chargeur = chargeurDeFiche(lire);
  const premier = chargeur.charger(1);
  const second = chargeur.charger(2);
  attentes.get(2).resolve({ ...complete, id: 2 });
  attentes.get(1).resolve({ ...complete, id: 1 });
  assert.deepEqual(await premier, { etat: "perimee" });
  const r = await second;
  assert.equal(r.etat, "ok");
  assert.equal(r.fiche.id, 2);
});

test("echec de lecture : erreur rendue (le formulaire se referme), pas de fiche", async () => {
  const { lire, attentes } = lectureManuelle();
  const chargeur = chargeurDeFiche(lire);
  const demande = chargeur.charger(1);
  const panne = new Error("Salarié introuvable");
  attentes.get(1).reject(panne);
  assert.deepEqual(await demande, { etat: "erreur", erreur: panne });
});

test("echec d'une demande perimee : ignore aussi", async () => {
  const { lire, attentes } = lectureManuelle();
  const chargeur = chargeurDeFiche(lire);
  const premier = chargeur.charger(1);
  const second = chargeur.charger(2);
  attentes.get(1).reject(new Error("panne"));
  attentes.get(2).resolve({ ...complete, id: 2 });
  assert.deepEqual(await premier, { etat: "perimee" });
  assert.equal((await second).etat, "ok");
});

test("fiche reduite recue : incomplete, jamais ouverte en modification", async () => {
  const chargeur = chargeurDeFiche(async () => reduite);
  assert.deepEqual(await chargeur.charger(4), { etat: "incomplete" });
});

test("Annuler pendant la lecture : la reponse arrivee ensuite est ignoree", async () => {
  const { lire, attentes } = lectureManuelle();
  const chargeur = chargeurDeFiche(lire);
  const demande = chargeur.charger(1);
  chargeur.abandonner();
  attentes.get(1).resolve(complete);
  assert.deepEqual(await demande, { etat: "perimee" });
});
