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
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import frMateriel from "./i18n/fr/materiel.js";
import enMateriel from "./i18n/en/materiel.js";
import frErreurs from "./i18n/fr/erreurs.js";
import enErreurs from "./i18n/en/erreurs.js";
import frExploitation from "./i18n/fr/exploitation.js";
import enExploitation from "./i18n/en/exploitation.js";
import frChartes from "./i18n/fr/chartes.js";
import enChartes from "./i18n/en/chartes.js";
import { cleDevenirPreparation, estErreurAccesModifies, filtrerBesoinsOuverts, lignesEchangePrepare, messageSituationPreparation } from "./preparationsUi.js";

const lire = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");

describe("ecrans preparations d'echange et de restitution (#745)", () => {
  it("les cles i18n col_materiel et devenirs sont presentes en fr et en", () => {
    for (const cle of [
      "materiel.remises.col_materiel",
      "materiel.remises.col_type",
      "materiel.remises.devenir_rendu",
      "materiel.remises.devenir_stock",
      "materiel.remises.devenir_reforme",
    ]) {
      assert.ok(frMateriel[cle], `Cle FR manquante : ${cle}`);
      assert.ok(enMateriel[cle], `Cle EN manquante : ${cle}`);
    }
    assert.ok(frErreurs["erreurs.code.preparation_situation_modifiee"]);
    assert.ok(enErreurs["erreurs.code.preparation_situation_modifiee"]);
    for (const cle of [
      "exploitation.confirmations.btn.echanges_preparations.creer",
      "exploitation.confirmations.btn.restitutions_preparations.creer",
    ]) {
      assert.ok(frExploitation[cle], `Cle FR manquante : ${cle}`);
      assert.ok(enExploitation[cle], `Cle EN manquante : ${cle}`);
    }
  });

  it("cleDevenirPreparation traduit stock, rendu et reforme", () => {
    assert.equal(cleDevenirPreparation("rendu"), "materiel.remises.devenir_rendu");
    assert.equal(cleDevenirPreparation("stock"), "materiel.remises.devenir_stock");
    assert.equal(cleDevenirPreparation("reforme"), "materiel.remises.devenir_reforme");
  });

  it("messageSituationPreparation traduit selon statut et masque le prefixe technique", () => {
    const tFr = (cle) => frErreurs[cle] || frMateriel[cle] || cle;
    const tEn = (cle) => enErreurs[cle] || enMateriel[cle] || cle;
    assert.equal(messageSituationPreparation("Cette préparation a expiré", tEn, "expiree"), enErreurs["erreurs.code.preparation_expiree"]);
    assert.equal(messageSituationPreparation("Cette préparation a déjà été signée ou annulée", tEn, "annulee"), enErreurs["erreurs.code.preparation_deja_traitee"]);
    assert.equal(messageSituationPreparation("Cette préparation a déjà été signée ou annulée", tEn, "signee"), enErreurs["erreurs.code.preparation_deja_traitee"]);
    const msg = messageSituationPreparation("preparation_situation_modifiee : la situation a changé depuis la préparation", tFr, "a_signer");
    assert.equal(msg.includes("preparation_situation_modifiee"), false);
    assert.equal(msg, frErreurs["erreurs.code.preparation_situation_modifiee"]);
    assert.equal(messageSituationPreparation("message brut inattendu", tEn, "a_signer"), enMateriel["materiel.renouveler.preparation_invalide"]);
    assert.equal(messageSituationPreparation("", tFr), frMateriel["materiel.renouveler.preparation_invalide"]);
  });

  it("filtrerBesoinsOuverts conserve uniquement les besoins coches encore ouverts", () => {
    assert.deepEqual(filtrerBesoinsOuverts([2, 99], [{ id: 1 }, { id: 2 }, { id: 3 }]), [2]);
    assert.deepEqual(filtrerBesoinsOuverts([], [{ id: 1 }, { id: 2 }]), []);
  });

  it("estErreurAccesModifies detecte le code remise_acces_modifies quelle que soit la langue", () => {
    assert.equal(estErreurAccesModifies({ message: JSON.stringify({ code: "remise_acces_modifies", detail: "Application access has changed" }) }), true);
    assert.equal(estErreurAccesModifies({ message: JSON.stringify({ code: "autre_code", detail: "ont changé" }) }), false);
    assert.equal(estErreurAccesModifies({ message: "Les accès ont changé" }), false);
  });

  it("Assignments.jsx ne masque pas l'echec de chargement des preparations et traduit les devenirs", () => {
    const src = lire("./pages/Assignments.jsx");
    assert.equal(src.includes('api.get("/assignments/preparations").catch(() => [])'), false);
    assert.ok(src.includes("cleDevenirPreparation"));
  });

  it("Sign.jsx et Renouveler.jsx utilisent messageSituationPreparation", () => {
    assert.ok(lire("./pages/Sign.jsx").includes("messageSituationPreparation"));
    assert.ok(lire("./pages/Renouveler.jsx").includes("messageSituationPreparation"));
  });

  it("Sign.jsx et Renouveler.jsx masquent signature et consentement quand la preparation n'est plus valable", () => {
    const ren = lire("./pages/Renouveler.jsx");
    assert.ok(ren.includes("{!prepInvalide && ("));
    const sign = lire("./pages/Sign.jsx");
    assert.ok(sign.includes("{!(isPrepRestitution && recap.situation_valide === false) && ("));
    const blocInvalide = sign.split("isPrepRestitution && recap.situation_valide === false")[1].split("<section")[0];
    assert.ok(blocInvalide.includes("navigate(retour)"));
    assert.ok(blocInvalide.includes("chartes.commun.retour"));
  });

  it("Assignments.jsx passe par l'i18n pour la colonne Type des preparations", () => {
    const src = lire("./pages/Assignments.jsx");
    assert.equal(src.includes('titre: "Type"'), false);
    assert.ok(src.includes('t("materiel.remises.col_type")'));
  });

  it("les cles i18n du tableau unifie, du bandeau et du temoin sont presentes en fr et en", () => {
    for (const cle of [
      "materiel.renouveler.preparation_bandeau_echange",
      "materiel.renouveler.temoin",
      "materiel.renouveler.col_mouvement",
      "materiel.renouveler.col_modele",
      "materiel.renouveler.col_devenir",
      "materiel.renouveler.mouvement_remis",
      "materiel.renouveler.mouvement_restitue",
      "materiel.renouveler.devenir_affecte",
      "materiel.renouveler.preparation_tableau_legende",
    ]) {
      assert.ok(frMateriel[cle], `Cle FR manquante : ${cle}`);
      assert.ok(enMateriel[cle], `Cle EN manquante : ${cle}`);
    }
    assert.ok(frChartes["chartes.sign.preparation_bandeau_restitution"]);
    assert.ok(enChartes["chartes.sign.preparation_bandeau_restitution"]);
  });

  it("lignesEchangePrepare fusionne remis puis restitues avec mouvement et devenir", () => {
    const lignes = lignesEchangePrepare(
      [{ id: 10, type: "PC", marque: "Nova", modele: "14" }],
      [{ id: 5, type: "PC", marque: "Nova", modele: "12", destination: "stock" }],
    );
    assert.equal(lignes.length, 2);
    assert.equal(lignes[0].mouvement, "remis");
    assert.equal(lignes[0].devenir, null);
    assert.equal(lignes[1].mouvement, "restitue");
    assert.equal(lignes[1].devenir, "stock");
  });

  it("Renouveler.jsx affiche le bandeau, le temoin, le tableau unique et gere le 409 et le bouton annuler", () => {
    const src = lire("./pages/Renouveler.jsx");
    assert.ok(src.includes("lignesEchangePrepare"));
    assert.ok(src.includes("preparation_bandeau_echange"));
    assert.ok(src.includes("materiel.renouveler.temoin"));
    assert.ok(src.includes('prepData.statut === "a_signer"'));
    assert.ok(src.includes("ex?.status === 409"));
    assert.ok(src.includes("estErreurAccesModifies(ex)"));
    assert.equal(src.includes("ont chang[eé]"), false);
    assert.ok(src.includes("conserverBesoins: true"));
    assert.ok(src.includes("bandeauPrepRef"));
    assert.ok(src.includes("prepData.statut)"));
  });

  it("Sign.jsx affiche le bandeau, le temoin et recharge sur 409 pour une restitution preparee", () => {
    const src = lire("./pages/Sign.jsx");
    assert.ok(src.includes("preparation_bandeau_restitution"));
    assert.ok(src.includes("materiel.renouveler.temoin"));
    assert.ok(src.includes("ex?.status === 409"));
    assert.ok(src.includes("estErreurAccesModifies(ex)"));
    assert.equal(src.includes("ont chang[eé]"), false);
    assert.ok(src.includes("bandeauPrepRef"));
    assert.ok(src.includes("recap.statut)"));
  });

  it("Renouveler.jsx et Sign.jsx conservent l'erreur et bloquent la validation si le rechargement apres 409 echoue", () => {
    for (const fichier of ["./pages/Renouveler.jsx", "./pages/Sign.jsx"]) {
      const src = lire(fichier);
      assert.ok(src.includes("rechargementEchoue"), `${fichier} doit gerer rechargementEchoue`);
      assert.match(src, /if \(!p\)\s*\{[^}]*setRechargementEchoue\(true\)/s, `${fichier} doit bloquer la validation si !p`);
      assert.ok(!/if \(!p \|\|/.test(src), `${fichier} ne doit pas effacer l'erreur quand !p`);
    }
  });

  it("styles.css et Renouveler.jsx declenchent les cartes empilees du tableau d'echange prepare selon la largeur disponible", () => {
    const ren = lire("./pages/Renouveler.jsx");
    assert.ok(ren.includes("k-prep-echange-tableau"));
    const css = lire("./styles.css");
    assert.match(css, /\.k-prep-echange-tableau\s*\{\s*container-type:\s*inline-size;/);
    assert.match(css, /@container\s*\(max-width:/);
  });
});
