/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

import assert from "node:assert/strict";
import test from "node:test";
import {
  avecVerrouSynchrone,
  enregistrerAvecBaisseConservation,
  estErreurBaisseConservation,
  fusionnerServeurEtSaisie,
} from "./baisseConservation.js";

function erreur409() {
  const err = new Error(JSON.stringify({
    detail: "La durée de conservation a changé ou nécessite une confirmation : rechargez et confirmez la baisse",
    code: "baisse_conservation_confirmation_requise",
  }));
  err.status = 409;
  return err;
}

test("estErreurBaisseConservation : reconnait uniquement le 409 code baisse_conservation_confirmation_requise", () => {
  assert.equal(estErreurBaisseConservation(erreur409()), true);
  const autre409 = new Error(JSON.stringify({ code: "autre" }));
  autre409.status = 409;
  assert.equal(estErreurBaisseConservation(autre409), false);
  const err422 = new Error(JSON.stringify({ code: "baisse_conservation_confirmation_requise" }));
  err422.status = 422;
  assert.equal(estErreurBaisseConservation(err422), false);
  assert.equal(estErreurBaisseConservation(new Error("boom")), false);
  assert.equal(estErreurBaisseConservation(null), false);
});

test("fusionnerServeurEtSaisie : rafraichit les champs non saisis et preserve la saisie en cours", () => {
  const enregistre = { mois: 36, delai: 30, conservation: 12, ids: [1, 2] };
  const saisie = { mois: 36, delai: 30, conservation: 18, ids: [1, 2] };
  const frais = { mois: 48, delai: 30, conservation: 24, ids: [1, 3] };

  assert.deepEqual(
    fusionnerServeurEtSaisie(enregistre, saisie, frais),
    { mois: 48, delai: 30, conservation: 18, ids: [1, 3] },
  );

  // Si l'utilisateur a modifie un tableau, sa saisie reste prioritaire.
  const saisieIds = { ...saisie, ids: [1, 2, 4] };
  assert.deepEqual(
    fusionnerServeurEtSaisie(enregistre, saisieIds, frais),
    { mois: 48, delai: 30, conservation: 18, ids: [1, 2, 4] },
  );
});

test("enregistrerAvecBaisseConservation : corps vide retourne sansChangement true sans appel reseau", async () => {
  let appels = 0;
  const res = await enregistrerAvecBaisseConservation({
    corps: {},
    cle: "conservation_jours",
    enregistreValeur: 30,
    lireServeur: async () => { appels += 1; return {}; },
    messageBaisse: () => "msg",
    confirmerBaisse: async () => { appels += 1; return true; },
    envoyer: async () => { appels += 1; return {}; },
  });
  assert.equal(res.enregistre, false);
  assert.equal(res.annule, false);
  assert.equal(res.sansChangement, true);
  assert.equal(appels, 0);
});

test("enregistrerAvecBaisseConservation : 409 concurrent puis annulation retourne maj frais", async () => {
  const res = await enregistrerAvecBaisseConservation({
    corps: { conservation_jours: 18 },
    cle: "conservation_jours",
    enregistreValeur: 12,
    lireServeur: async () => ({ mois: 48, conservation_jours: 24 }),
    messageBaisse: ({ avant, apres }) => `${avant} -> ${apres}`,
    confirmerBaisse: async () => false,
    envoyer: async () => { throw erreur409(); },
  });
  assert.equal(res.enregistre, false);
  assert.equal(res.annule, true);
  assert.equal(res.sansChangement, false);
  assert.deepEqual(res.maj, { mois: 48, conservation_jours: 24 });
});

test("enregistrerAvecBaisseConservation : multi-champs ouvre une seule fenetre et envoie tous les *_actuelle", async () => {
  const confirmations = [];
  const envoyes = [];
  const res = await enregistrerAvecBaisseConservation({
    corps: { vm: 6, audit: 12 },
    enregistre: { vm: 12, audit: 0, planifiee: true },
    champs: [
      {
        cle: "vm",
        enregistreValeur: 12,
        min: 1,
        messageBaisse: ({ apres }) => `VM:${apres}`,
      },
      {
        cle: "audit",
        enregistreValeur: 0,
        estValide: (v) => v === 0 || (v >= 6 && v <= 120),
        estBaisse: (avant, apres) => apres > 0 && (avant === 0 || apres < avant),
        actif: ({ frais }) => Boolean(frais?.planifiee),
        messageBaisse: ({ apres }) => `AUDIT:${apres}`,
      },
    ],
    lireServeur: async () => ({ vm: 12, audit: 0, planifiee: true }),
    confirmerBaisse: async (info) => {
      confirmations.push(info);
      return true;
    },
    envoyer: async (corps) => {
      envoyes.push(corps);
      return { ...corps, planifiee: true };
    },
  });
  assert.equal(res.enregistre, true);
  assert.equal(confirmations.length, 1);
  assert.equal(confirmations[0].baisses.length, 2);
  assert.deepEqual(confirmations[0].baisses.map((b) => b.message), ["VM:6", "AUDIT:12"]);
  assert.deepEqual(envoyes, [{ vm: 6, audit: 12, vm_actuelle: 12, audit_actuelle: 0 }]);
});

test("avecVerrouSynchrone : ignore le double clic concurrent et libere le verrou apres erreur", async () => {
  const verrou = { current: false };
  let debloquer;
  const attente = new Promise((resolve) => { debloquer = resolve; });

  const premier = avecVerrouSynchrone(verrou, async () => {
    await attente;
    throw new Error("erreur reseau simulee");
  });
  // Pendant que le premier clic est en cours, un second clic est ignore.
  const concurrent = await avecVerrouSynchrone(verrou, async () => "ne doit pas tourner");
  assert.deepEqual(concurrent, { execute: false, resultat: undefined });
  assert.equal(verrou.current, true);

  debloquer();
  await assert.rejects(premier, /erreur reseau simulee/);
  assert.equal(verrou.current, false);

  // Apres l'erreur, un nouveau clic doit fonctionner normalement.
  const suivant = await avecVerrouSynchrone(verrou, async () => "ok");
  assert.deepEqual(suivant, { execute: true, resultat: "ok" });
  assert.equal(verrou.current, false);
});
