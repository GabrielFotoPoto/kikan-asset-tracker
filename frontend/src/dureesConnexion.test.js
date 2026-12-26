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
import { afterEach, test } from "node:test";
import {
  BORNES_DUREES_CONNEXION,
  diffDureesConnexion,
  estModifieDureesConnexion,
  preparerConfirmationPremiereConnexion,
  validerDureesConnexion,
} from "./dureesConnexion.js";
import { LANGUE_DEFAUT, definirLangue } from "./i18n.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

const REF = {
  reset_mdp_min: 30,
  portail_activation_heures: 72,
  premiere_liaison_autorisation_jours: 7,
  premiere_liaison_initiale_jours: 90,
  sso_secret_alerte_jours: 30,
};

test("diffDureesConnexion n'envoie que les champs modifies en entiers", () => {
  assert.deepEqual(diffDureesConnexion(REF, { ...REF }), {});
  assert.deepEqual(
    diffDureesConnexion(REF, { ...REF, reset_mdp_min: "15", sso_secret_alerte_jours: "45" }),
    { reset_mdp_min: 15, sso_secret_alerte_jours: 45 },
  );
  // Un champ vide ou invalide ne doit jamais devenir 0 dans le diff.
  assert.deepEqual(diffDureesConnexion(REF, { ...REF, reset_mdp_min: "" }), {});
  assert.deepEqual(diffDureesConnexion(REF, { ...REF, reset_mdp_min: "12.5" }), {});
});

test("BORNES_DUREES_CONNEXION couvre les 5 durees avec bornes prudentes", () => {
  assert.deepEqual(Object.keys(BORNES_DUREES_CONNEXION).sort(), [
    "portail_activation_heures",
    "premiere_liaison_autorisation_jours",
    "premiere_liaison_initiale_jours",
    "reset_mdp_min",
    "sso_secret_alerte_jours",
  ]);
  for (const b of Object.values(BORNES_DUREES_CONNEXION)) {
    assert.ok(b.min < b.defaut && b.defaut < b.max);
  }
});

test("estModifieDureesConnexion detecte un champ vide ou modifie", () => {
  assert.equal(estModifieDureesConnexion(REF, { ...REF }), false);
  assert.equal(estModifieDureesConnexion(REF, { ...REF, reset_mdp_min: "30" }), false);
  assert.equal(estModifieDureesConnexion(REF, { ...REF, reset_mdp_min: "" }), true);
  assert.equal(estModifieDureesConnexion(REF, { ...REF, reset_mdp_min: "15" }), true);
});

test("validerDureesConnexion refuse vide, non entier et hors bornes en FR et EN avec champ et bornes", () => {
  assert.equal(validerDureesConnexion(REF), null);
  assert.equal(validerDureesConnexion({ ...REF, reset_mdp_min: "15" }), null);

  for (const langue of ["fr", "en"]) {
    definirLangue(langue);
    for (const invalide of ["", "   ", "12.5", "abc", "\u00b2", "4", "61", "-1"]) {
      const err = validerDureesConnexion({ ...REF, reset_mdp_min: invalide });
      assert.equal(typeof err, "string", `attendu une erreur pour ${JSON.stringify(invalide)} (${langue})`);
      assert.ok(err.includes("5") && err.includes("60"), `bornes 5/60 absentes: ${err}`);
      assert.ok(
        langue === "fr" ? err.includes("mot de passe") : err.includes("Password reset"),
        `nom du champ absent (${langue}): ${err}`,
      );
    }
  }
});

test("preparerConfirmationPremiereConnexion : 14 -> 14 jours/days, echec -> erreur sans confirmation ni 7 jours", async () => {
  for (const langue of ["fr", "en"]) {
    definirLangue(langue);
    let appels = 0;
    const okUnitaire = await preparerConfirmationPremiereConnexion({
      getFn: async (url) => {
        appels += 1;
        assert.equal(url, "/parametres/durees-connexion");
        return { premiere_liaison_autorisation_jours: 14 };
      },
      nom: "Alice Exemple",
    });
    assert.equal(appels, 1);
    assert.equal(okUnitaire.ok, true);
    assert.equal(okUnitaire.jours, 14);
    assert.ok(
      langue === "fr"
        ? okUnitaire.message.includes("14 jours")
        : okUnitaire.message.includes("14 days"),
      okUnitaire.message,
    );

    const okLot = await preparerConfirmationPremiereConnexion({
      getFn: async () => ({ premiere_liaison_autorisation_jours: 14 }),
      lot: true,
    });
    assert.equal(okLot.ok, true);
    assert.ok(
      langue === "fr"
        ? okLot.message.includes("14 jours")
        : okLot.message.includes("14 days"),
      okLot.message,
    );

    // Echec reseau ou valeur invalide : erreur, pas de confirmation, jamais "7 jours" / "7 days"
    for (const getInvalide of [
      async () => { throw new Error("reseau"); },
      async () => ({ premiere_liaison_autorisation_jours: 999 }),
      async () => null,
    ]) {
      let confirmationAppelee = false;
      const echec = await preparerConfirmationPremiereConnexion({
        getFn: getInvalide,
        nom: "Alice Exemple",
      });
      if (echec.ok) confirmationAppelee = true;
      assert.equal(confirmationAppelee, false);
      assert.equal(echec.ok, false);
      assert.equal(typeof echec.erreur, "string");
      assert.ok(echec.erreur.length > 0);
      assert.ok(!echec.erreur.includes("7"), echec.erreur);
    }
  }
});
