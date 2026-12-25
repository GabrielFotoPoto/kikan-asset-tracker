/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (DeepSeek).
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

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  brouillonDe, brouillonJeton, cleBrouillon, enregistrerAvecReprise, estEchec503, oublierBrouillon,
  poserBrouillon, rechargerApresEchec,
} from "./saisieErreur.js";

const page = (nom) => readFileSync(new URL(nom, import.meta.url), "utf8");
const erreurHttp = (status, corps) => ({ status, message: JSON.stringify(corps) });

describe("saisie gardée sur 503", () => {
  it("critère 1 : un 503 affiche l'erreur et rouvre la confirmation sans renvoyer seul", async () => {
    const ex = erreurHttp(503, {
      detail: "Journal d'audit occupé : rien n'a été enregistré, réessayez dans quelques instants",
      code: "journal_occupe",
    });
    const journal = [];
    let confirmations = 0;
    let envois = 0;
    const resultat = await enregistrerAvecReprise({
      confirmer: async () => {
        confirmations += 1;
        journal.push(`confirmer:${confirmations}`);
        return true;
      },
      enregistrer: async () => {
        envois += 1;
        journal.push(`enregistrer:${envois}`);
        if (envois === 1) throw ex;
        return "ok";
      },
      surSucces: () => journal.push("succes"),
      surEchec: (e, reprise) => {
        assert.equal(reprise, true);
        journal.push(`erreur:${estEchec503(e)}`);
      },
      surAnnulation: () => journal.push("annulation"),
    });
    assert.equal(resultat, true);
    assert.equal(confirmations, 2, "une deuxième confirmation de l'utilisateur est attendue");
    assert.equal(envois, 2, "un seul nouvel envoi, après la confirmation");
    assert.deepEqual(journal, [
      "confirmer:1", "enregistrer:1", "erreur:true", "confirmer:2", "enregistrer:2", "succes",
    ]);
    assert.equal(rechargerApresEchec(ex), false, "un 503 ne recharge pas les valeurs du serveur");
  });

  it("critère 1b : annuler après un 503 oublie la saisie et ne renvoie rien", async () => {
    let confirmations = 0;
    let envois = 0;
    let annulations = 0;
    const resultat = await enregistrerAvecReprise({
      confirmer: async () => {
        confirmations += 1;
        return confirmations === 1;
      },
      enregistrer: async () => {
        envois += 1;
        throw erreurHttp(503, { detail: "Journal d'audit occupé", code: "journal_occupe" });
      },
      surSucces: () => assert.fail("aucun succès attendu"),
      surEchec: (_e, reprise) => assert.equal(reprise, true),
      surAnnulation: () => { annulations += 1; },
    });
    assert.equal(resultat, false);
    assert.equal(confirmations, 2);
    assert.equal(envois, 1);
    assert.equal(annulations, 1);
  });

  it("les trois écrans partagent la reprise et la confirmation commune affiche l'erreur", () => {
    for (const nom of ["ParametresJetons.jsx", "Acces.jsx", "ParametresRevue.jsx"]) {
      const source = page(`./pages/${nom}`);
      assert.match(source, /enregistrerAvecReprise\(/, nom);
      assert.match(source, /erreur[,:]/, `${nom} transmet le message à la confirmation`);
    }
    const dialogue = page("./components/ConfirmDialog.jsx");
    assert.match(dialogue, /opts\.erreur/, "la confirmation affiche l'erreur de reprise");
    assert.match(dialogue, /key=\{req\.id\}/, "la confirmation remonte les saisies du brouillon à la reprise");
    const acces = page("./pages/Acces.jsx");
    const revue = page("./pages/ParametresRevue.jsx");
    const jetons = page("./pages/ParametresJetons.jsx");
    assert.match(acces, /defaultValue=\{saisie\.reference\}/, "la référence SMSI est reproposée dans Accès");
    assert.match(revue, /defaultValue=\{saisie\.reference\}/, "la référence SMSI est reproposée dans Paramètres > Revue");
    assert.match(jetons, /defaultChecked=\{choix\.roles\.includes\(r\)\}/, "les rôles sont reproposés");
    assert.match(jetons, /defaultValue=\{choix\.ips\}/, "les adresses IP sont reproposées");
  });
});

describe("409 et refus de droits", () => {
  it("critère 2 : un 409 de valeur modifiée recharge les valeurs du serveur sans reprise", async () => {
    const ex = erreurHttp(409, { detail: "La période a été modifiée entre-temps : rechargez la page." });
    assert.equal(estEchec503(ex), false);
    assert.equal(rechargerApresEchec(ex), true);
    let confirmations = 0;
    let envois = 0;
    const reprises = [];
    const resultat = await enregistrerAvecReprise({
      confirmer: async () => {
        confirmations += 1;
        return true;
      },
      enregistrer: async () => {
        envois += 1;
        throw ex;
      },
      surSucces: () => assert.fail("aucun succès attendu"),
      surEchec: (_e, reprise) => reprises.push(reprise),
      surAnnulation: () => assert.fail("aucune annulation attendue"),
    });
    assert.equal(resultat, false);
    assert.equal(confirmations, 1);
    assert.equal(envois, 1);
    assert.deepEqual(reprises, [false]);
  });

  it("critère 2b : le 409 modification_concurrente garde le comportement actuel de #729", () => {
    const ex = erreurHttp(409, { detail: "Une autre modification était en cours, réessayez", code: "modification_concurrente" });
    assert.equal(estEchec503(ex), false);
    assert.equal(rechargerApresEchec(ex), false);
  });

  it("critère 3 : un refus 403 ou 404 garde le rechargement actuel, sans reprise", async () => {
    for (const status of [403, 404]) {
      const ex = erreurHttp(status, { detail: "refus" });
      assert.equal(estEchec503(ex), false);
      assert.equal(rechargerApresEchec(ex), true);
      let confirmations = 0;
      const resultat = await enregistrerAvecReprise({
        confirmer: async () => {
          confirmations += 1;
          return true;
        },
        enregistrer: async () => { throw ex; },
        surSucces: () => assert.fail("aucun succès attendu"),
        surEchec: (_e, reprise) => assert.equal(reprise, false),
        surAnnulation: () => assert.fail("aucune annulation attendue"),
      });
      assert.equal(resultat, false);
      assert.equal(confirmations, 1);
    }
  });
});

describe("brouillons", () => {
  it("critère 4 : un brouillon est par élément, oublié à l'annulation et jamais partagé", async () => {
    let brouillons = {};
    const cle7 = cleBrouillon("usage", 7);
    const cle8 = cleBrouillon("usage", 8);
    brouillons = poserBrouillon(brouillons, cle7, brouillonJeton({ roles: ["rh", "informatique"] }));
    assert.deepEqual(brouillonDe(brouillons, cle7), { roles: ["rh", "informatique"] });
    assert.equal(brouillonDe(brouillons, cle8), null, "jamais visible sur un autre jeton");
    let surAnnulation = 0;
    await enregistrerAvecReprise({
      confirmer: async () => false,
      enregistrer: async () => assert.fail("aucun envoi sans confirmation"),
      surSucces: () => assert.fail("aucun succès attendu"),
      surEchec: () => assert.fail("aucune erreur attendue"),
      surAnnulation: () => {
        surAnnulation += 1;
        brouillons = oublierBrouillon(brouillons, cle7);
      },
    });
    assert.equal(surAnnulation, 1);
    assert.equal(brouillonDe(brouillons, cle7), null, "oublié à l'annulation");
  });

  it("critère 5 : le secret d'un jeton n'entre jamais dans un brouillon ni dans le stockage du navigateur", () => {
    const brouillon = brouillonJeton({
      roles: ["rh"],
      hebergement: "local",
      ips: "192.0.2.10",
      jeton: "secret-qui-ne-doit-pas-rester",
      secret: "autre-secret",
      token: "x",
    });
    assert.deepEqual(brouillon, { roles: ["rh"], hebergement: "local", ips: "192.0.2.10" });
    for (const nom of [
      "./pages/ParametresJetons.jsx", "./pages/Acces.jsx", "./pages/ParametresRevue.jsx", "./components/ConfirmDialog.jsx",
    ]) {
      assert.doesNotMatch(page(nom), /localStorage|sessionStorage/, nom);
    }
    assert.match(page("./pages/ParametresJetons.jsx"), /brouillonJeton\(/, "les brouillons de jeton sont filtrés");
  });
});
