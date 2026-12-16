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

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { LANGUE_DEFAUT, definirLangue } from "./i18n.js";
import { ligneChaine, ligneHorloge, ligneHorodatage, ligneSecret } from "./scellement.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

const LIMITE_ANCRES = " - sans ancres de confiance (KIKAN_TSA_CA_BUNDLE) la chaîne n'est pas vérifiée";

describe("ligneChaine", () => {
  it("absente : texte simple, sans alerte", () => {
    assert.deepEqual(ligneChaine({ etat: "absente", certificats: 0, emetteurs: [], message: null }), { texte: "absente", alerte: false });
  });

  it("valide : presente avec le nombre de certificats", () => {
    assert.deepEqual(ligneChaine({ etat: "valide", certificats: 2, emetteurs: ["AC À", "AC R"], message: null }),
      { texte: "présente (2 certificats)", alerte: false });
  });

  it("valide avec un seul certificat : singulier", () => {
    assert.equal(ligneChaine({ etat: "valide", certificats: 1 }).texte, "présente (1 certificat)");
  });

  it("invalide : alerte avec le motif", () => {
    assert.deepEqual(ligneChaine({ etat: "invalide", certificats: 0, message: "AC emettrice absente de la chaîne" }),
      { etiquette: "invalide", texte: "AC emettrice absente de la chaîne", alerte: true });
  });

  it("invalide sans motif : alerte quand meme", () => {
    const l = ligneChaine({ etat: "invalide" });
    assert.equal(l.alerte, true);
    assert.equal(l.texte, "motif non précisé");
  });

  it("etat inconnu : traite comme une alerte, jamais comme valide", () => {
    assert.equal(ligneChaine({ etat: "autre" }).alerte, true);
  });

  it("champ absent (API plus ancienne) : pas de ligne", () => {
    assert.equal(ligneChaine(undefined), null);
    assert.equal(ligneChaine(null), null);
  });
});

describe("ligneHorloge", () => {
  const base = { ecart_ms: null, seuil_ms: 1000, mesure_le: null, serveurs: [] };

  it("champ absent : aucune ligne", () => {
    assert.equal(ligneHorloge(undefined), null);
  });

  it("desactive : texte simple, sans alerte", () => {
    const l = ligneHorloge({ ...base, statut: "desactive" });
    assert.equal(l.alerte, false);
    assert.match(l.texte, /non surveillée/);
  });

  it("en attente de la premiere mesure : sans alerte", () => {
    assert.equal(ligneHorloge({ ...base, statut: "en_attente" }).alerte, false);
  });

  it("ok : ecart, seuil et date de mesure, sans alerte", () => {
    const l = ligneHorloge({ statut: "ok", ecart_ms: -12, seuil_ms: 1000, mesure_le: "2026-12-04T10:05:00+00:00",
      serveurs: [{ hote: "ntp.exemple.test", ecart_ms: -12, erreur: null }] });
    assert.equal(l.alerte, false);
    assert.equal(l.texte, "écart de -12 ms, sous le seuil de 1000 ms - mesuré le 2026-12-04 10:05 UTC");
    assert.deepEqual(l.serveurs, ["ntp.exemple.test : -12 ms"]);
  });

  it("derive : alerte avec etiquette", () => {
    const l = ligneHorloge({ ...base, statut: "derive", ecart_ms: 2500 });
    assert.equal(l.alerte, true);
    assert.equal(l.etiquette, "dérive");
  });

  it("injoignable : alerte et motif de chaque serveur", () => {
    const l = ligneHorloge({ ...base, statut: "injoignable", serveurs: [{ hote: "ntp.exemple.test", ecart_ms: null, erreur: "pas de réponse" }] });
    assert.equal(l.alerte, true);
    assert.deepEqual(l.serveurs, ["ntp.exemple.test : pas de réponse"]);
  });

  it("statut inconnu : alerte, jamais ok", () => {
    assert.equal(ligneHorloge({ ...base, statut: "autre" }).alerte, true);
  });
});

describe("ligneHorodatage", () => {
  const base = { derniere_tentative: null, motif: null, scelles_sans_horodatage: 0 };

  it("champ absent : aucune ligne", () => {
    assert.equal(ligneHorodatage(undefined), null);
  });

  it("desactive et configure sans usage : sans alerte", () => {
    assert.equal(ligneHorodatage({ ...base, statut: "desactive" }).alerte, false);
    assert.equal(ligneHorodatage({ ...base, statut: "non_verifie" }).alerte, false);
  });

  it("ok : date de la derniere tentative, sans alerte", () => {
    const l = ligneHorodatage({ ...base, statut: "ok", derniere_tentative: "2026-12-04T10:05:00+00:00" });
    assert.equal(l.alerte, false);
    assert.equal(l.texte, "actif (dernière tentative le 2026-12-04 10:05 UTC)" + LIMITE_ANCRES);
  });

  it("ok : rappelle que sans ancres de confiance la chaine du certificat n'est pas verifiee", () => {
    const l = ligneHorodatage({ ...base, statut: "ok" });
    assert.match(l.texte, /sans ancres de confiance \(KIKAN_TSA_CA_BUNDLE\) la chaîne n'est pas vérifiée/);
  });

  it("repli : alerte, motif et nombre de PDF sans horodatage (singulier et pluriel)", () => {
    const un = ligneHorodatage({ ...base, statut: "repli", motif: "autorite injoignable", scelles_sans_horodatage: 1 });
    assert.equal(un.alerte, true);
    assert.equal(un.etiquette, "repli");
    assert.match(un.texte, /autorite injoignable/);
    assert.match(un.texte, /1 PDF scellé sans horodatage/);
    assert.match(ligneHorodatage({ ...base, statut: "repli", scelles_sans_horodatage: 3 }).texte, /3 PDF scellés sans horodatage/);
  });

  it("adresse invalide : alerte", () => {
    assert.equal(ligneHorodatage({ ...base, statut: "invalide", motif: "adresse de l'autorite invalide" }).alerte, true);
  });

  it("statut inconnu : alerte, jamais ok", () => {
    assert.equal(ligneHorodatage({ ...base, statut: "autre" }).alerte, true);
  });

  it("en anglais : chaine, horloge et horodatage traduits avec pluriel anglais (0 au pluriel)", () => {
    definirLangue("en");
    assert.equal(ligneChaine({ etat: "absente" }).texte, "absent");
    assert.equal(ligneChaine({ etat: "valide", certificats: 1 }).texte, "present (1 certificate)");
    assert.equal(ligneChaine({ etat: "valide", certificats: 2 }).texte, "present (2 certificates)");
    assert.equal(ligneHorloge({ ...base, statut: "desactive" }).texte, "not monitored (no time server configured)");
    assert.match(ligneHorodatage({ ...base, statut: "repli", scelles_sans_horodatage: 2 }).texte, /2 PDFs sealed without timestamp/);
  });
});

describe("ligneSecret", () => {
  it("champ absent : aucune ligne", () => {
    assert.equal(ligneSecret(undefined), null);
  });

  it("secret present et certificat concordant : sans alerte", () => {
    assert.deepEqual(ligneSecret({ etat: "present", certificat_correspond: true, cle_en_clair: false }),
      { texte: "présente et concordante avec le certificat", alerte: false });
  });

  it("secret absent ou invalide : alerte", () => {
    assert.equal(ligneSecret({ etat: "absent", certificat_correspond: null, cle_en_clair: false }).alerte, true);
    assert.equal(ligneSecret({ etat: "invalide", certificat_correspond: null, cle_en_clair: false }).alerte, true);
  });

  it("certificat d'une autre cle : alerte", () => {
    assert.equal(ligneSecret({ etat: "present", certificat_correspond: false, cle_en_clair: false }).alerte, true);
  });

  it("cle en clair oubliee dans /certs : alerte, meme si le secret est valide", () => {
    const l = ligneSecret({ etat: "present", certificat_correspond: true, cle_en_clair: true });
    assert.equal(l.alerte, true);
    assert.match(l.texte, /kikan-key\.pem/);
    assert.match(l.texte, /supprimer-clair/);
  });

  it("secret absent sans migration : la consigne supprimer-clair n'apparait pas", () => {
    for (const cle of [false, true]) {
      const l = ligneSecret({ etat: "absent", certificat_correspond: null, cle_en_clair: cle });
      assert.equal(l.alerte, true);
      assert.doesNotMatch(l.texte, /supprimer-clair/);
    }
  });

  it("en anglais : toutes les nouvelles lignes sont traduites et supprimer-clair reste conditionnel", () => {
    definirLangue("en");
    assert.equal(ligneSecret({ etat: "present", certificat_correspond: true, cle_en_clair: false }).texte,
      "present and matching the certificate");
    assert.equal(ligneSecret({ etat: "absent", certificat_correspond: null, cle_en_clair: false }).texte,
      "missing: sealing is unavailable");
    assert.equal(ligneSecret({ etat: "invalide", certificat_correspond: null, cle_en_clair: false }).texte,
      "unreadable or wrong passphrase: sealing is unavailable");
    assert.equal(ligneSecret({ etat: "present", certificat_correspond: false, cle_en_clair: false }).texte,
      "does not match the current certificate: sealing is unavailable");
    const clair = ligneSecret({ etat: "present", certificat_correspond: true, cle_en_clair: true });
    assert.equal(clair.etiquette, "alert");
    assert.equal(clair.texte,
      "legacy plaintext key (kikan-key.pem) still in /certs: run supprimer-clair before any backup");
    assert.doesNotMatch(ligneSecret({ etat: "absent", certificat_correspond: null, cle_en_clair: true }).texte,
      /supprimer-clair/);
  });
});
