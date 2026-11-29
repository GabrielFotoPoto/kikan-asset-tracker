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

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import * as POSTES_MOD from "./postes.js";
import { MAX_CODE, cle, codeValide, ecrireAlias, filtrerPostes, lireAlias, messageChangementCode, proposerCode } from "./postes.js";

const E_AIGU = String.fromCharCode(0xe9);
const POSTES = [
  { code: "AGENT-DE-SILO", libelle: "Agent de silo", alias: ["Opérateur silo"], actif: true },
  { code: "CONDUCTEUR-ENGINS", libelle: "Conducteur d'engins", alias: ["Cariste", "CONDUCTEUR"], actif: true },
  { code: "MAGASINIER", libelle: "Magasinier", alias: [], actif: false },
];

describe("postes : code propose", () => {
  it("majuscules sans accents, mots relies par un tiret", () => {
    assert.equal(proposerCode("Agent de silo"), "AGENT-DE-SILO");
    assert.equal(proposerCode("Responsable s" + E_AIGU + "curit" + E_AIGU), "RESPONSABLE-SECURITE");
    assert.equal(proposerCode("  Conducteur d'engins "), "CONDUCTEUR-D-ENGINS");
  });
  it("30 caracteres au plus, jamais de tiret final", () => {
    const code = proposerCode("Responsable de la maintenance des installations");
    assert.ok(code.length <= MAX_CODE && !code.endsWith("-") && codeValide(code));
  });
  it("meme resultat que le serveur sur un libelle sans lettre : vide", () => {
    assert.equal(proposerCode("!!!"), "");
    assert.equal(proposerCode(undefined), "");
  });
});

describe("postes : code valide", () => {
  it("accepte [A-Z0-9-] de 1 a 30 caracteres commencant par une lettre ou un chiffre", () => {
    for (const c of ["A", "AGENT-DE-SILO", "N2", "Z".repeat(30)]) assert.ok(codeValide(c), c);
  });
  it("refuse minuscules, espaces, accents, tiret initial, 31 caracteres", () => {
    for (const c of ["agent", "CHEF ÉQUIPE", "CAF" + E_AIGU, "-A", "Z".repeat(31), "", undefined]) assert.equal(codeValide(c), false, c);
  });
});

describe("postes : alias et recherche", () => {
  it("lireAlias : virgules, espaces reduits, doublons sans accents ni casse retires", () => {
    assert.deepEqual(lireAlias(" Cariste ,  cariste, Op" + E_AIGU + "rateur   silo,, opérateur silo "), ["Cariste", "Op" + E_AIGU + "rateur silo"]);
    assert.deepEqual(lireAlias(""), []);
    assert.equal(ecrireAlias(["A", "B"]), "A, B");
  });
  it("cle : sans accents ni casse", () => {
    assert.equal(cle("  Agent  de SILO "), "agent de silo");
  });
  it("recherche sur libelle, code et alias ; desactives masques par defaut", () => {
    assert.deepEqual(filtrerPostes(POSTES, "cariste", false).map((p) => p.code), ["CONDUCTEUR-ENGINS"]);
    assert.deepEqual(filtrerPostes(POSTES, "SILO", false).map((p) => p.code), ["AGENT-DE-SILO"]);
    assert.deepEqual(filtrerPostes(POSTES, "", false).map((p) => p.code), ["AGENT-DE-SILO", "CONDUCTEUR-ENGINS"]);
    assert.deepEqual(filtrerPostes(POSTES, "magasin", true).map((p) => p.code), ["MAGASINIER"]);
    assert.deepEqual(filtrerPostes(POSTES, "magasin", false), []);
  });
});

describe("postes : confirmation du changement de code", () => {
  it("annonce le nombre de salaries et l'alias garde", () => {
    const m = messageChangementCode({ ancien: "AGENT-DE-SILO", nouveau: "SILO", salaries: 3 });
    assert.match(m, /AGENT-DE-SILO deviendra SILO/);
    assert.match(m, /3 salariés rattachés seront mis à jour/);
    assert.match(m, /restera reconnu comme alias/);
  });
  it("singulier et zero", () => {
    assert.match(messageChangementCode({ ancien: "A", nouveau: "B", salaries: 1 }), /1 salarié rattaché sera mis à jour/);
    assert.match(messageChangementCode({ ancien: "A", nouveau: "B", salaries: 0 }), /Aucun salarié/);
  });
});

describe("postes : fiche salarie", () => {
  it("optionsPoste : postes actifs seulement, filtres par libelle, code ou alias", () => {
    const { optionsPoste } = POSTES_MOD;
    assert.deepEqual(optionsPoste(POSTES, "", "").map((o) => o.code), ["AGENT-DE-SILO", "CONDUCTEUR-ENGINS"]);
    assert.deepEqual(optionsPoste(POSTES, "cariste", "").map((o) => o.code), ["CONDUCTEUR-ENGINS"]);
    assert.deepEqual(optionsPoste([], "", ""), []);
  });
  it("optionsPoste : le poste actuel desactive reste propose, marque (desactive), en tete", () => {
    const opts = POSTES_MOD.optionsPoste(POSTES, "silo", "MAGASINIER");
    assert.deepEqual(opts[0], { code: "MAGASINIER", libelle: "Magasinier (désactivé)" });
    assert.deepEqual(opts.map((o) => o.code), ["MAGASINIER", "AGENT-DE-SILO"]);
  });
  it("optionsPoste : le poste actuel actif reste visible meme hors du filtre", () => {
    assert.deepEqual(POSTES_MOD.optionsPoste(POSTES, "cariste", "AGENT-DE-SILO").map((o) => o.code), ["AGENT-DE-SILO", "CONDUCTEUR-ENGINS"]);
  });
  it("libellePoste : tiret, libelle, desactive, code inconnu tel quel", () => {
    const { libellePoste } = POSTES_MOD;
    assert.equal(libellePoste(POSTES, null), "-");
    assert.equal(libellePoste(POSTES, "AGENT-DE-SILO"), "Agent de silo");
    assert.equal(libellePoste(POSTES, "MAGASINIER"), "Magasinier (désactivé)");
    assert.equal(libellePoste(POSTES, "INCONNU"), "INCONNU");
  });
});

describe("postes : demandes d'ajout", () => {
  it("posteExistant : libelle, code ou alias d'un poste actif, sans accents ni casse ; jamais un desactive", () => {
    const { posteExistant } = POSTES_MOD;
    assert.equal(posteExistant(POSTES, " cariste ").code, "CONDUCTEUR-ENGINS");
    assert.equal(posteExistant(POSTES, "AGENT DE SILO").code, "AGENT-DE-SILO");
    assert.equal(posteExistant(POSTES, "Magasinier"), null);
    assert.equal(posteExistant(POSTES, "Chauffeur poids lourd"), null);
    assert.equal(posteExistant(POSTES, "  "), null);
  });
  it("demandeEnAttente : meme libelle en attente seulement", () => {
    const d = [{ libelle_propose: "Chauffeur poids lourd", statut: "en_attente" }, { libelle_propose: "Comptable fournisseurs", statut: "refusee" }];
    assert.ok(POSTES_MOD.demandeEnAttente(d, "chauffeur  POIDS lourd"));
    assert.equal(POSTES_MOD.demandeEnAttente(d, "Comptable fournisseurs"), null);
  });
  it("compteurMotif et avertissement", () => {
    assert.equal(POSTES_MOD.compteurMotif(""), "0 / 200");
    assert.equal(POSTES_MOD.compteurMotif("abc"), "3 / 200");
    assert.match(POSTES_MOD.AVERTISSEMENT_MOTIF, /Ne pas indiquer de nom de salarié/);
    assert.equal(POSTES_MOD.STATUTS_DEMANDE.en_attente, "en attente");
    assert.equal(POSTES_MOD.STATUTS_DEMANDE.annulee, "annulée");
  });
  it("annulable : seule une demande en attente peut etre retiree par son demandeur", () => {
    assert.equal(POSTES_MOD.annulable({ statut: "en_attente" }), true);
    for (const statut of ["acceptee", "refusee", "annulee"]) assert.equal(POSTES_MOD.annulable({ statut }), false);
  });
});

describe("postes : import CSV", () => {
  it("resultatImport : texte de chaque resultat", () => {
    const { resultatImport } = POSTES_MOD;
    assert.equal(resultatImport({ resultat: "a_creer" }), "à créer");
    assert.equal(resultatImport({ resultat: "cree" }), "créé");
    assert.equal(resultatImport({ resultat: "ignore" }), "déjà présent, ignoré");
    assert.equal(resultatImport({ resultat: "refuse", message: "Code invalide" }), "refusé : Code invalide");
    assert.equal(resultatImport({ resultat: "refuse" }), "refusé : ligne invalide");
  });
  it("aCreer : seulement apres une simulation", () => {
    const { aCreer } = POSTES_MOD;
    assert.equal(aCreer({ simulation: true, resume: { a_creer: 3, ignore: 1 } }), 3);
    assert.equal(aCreer({ simulation: true, resume: { ignore: 4 } }), 0);
    assert.equal(aCreer({ simulation: false, resume: { cree: 3 } }), 0);
    assert.equal(aCreer(null), 0);
  });
  it("EXEMPLE_CSV : en-tete attendue par le serveur", () => {
    assert.equal(POSTES_MOD.EXEMPLE_CSV.split("\n")[0], "code;libelle;alias");
  });
});
