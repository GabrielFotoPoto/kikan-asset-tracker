/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { champsProposes, etatProposition, securiteProposee, titreRetablissable, valeursVues, raisonSansPoint } from "./propositionIa.js";
import en from "./i18n/en/tickets.js";
import fr from "./i18n/fr/tickets.js";

const TICKET = { statut: "nouveau", nature_code: "autre", nature_libelle: "Autre", criticite: "moyenne", titre: "DEMO mail", niveau_securite: "aucun" };
const PROPOSITION = {
  version: 1, statut: "a_verifier", nature_code: "incident_logiciel", nature_libelle: "Incident logiciel", criticite: "haute",
  titre: "DEMO : écran figé", nature_securite_code: null, champs_appliques: [],
};
const avec = (proposition, ticket = {}) => ({ ...TICKET, ...ticket, proposition_ia: { ...PROPOSITION, ...proposition } });

describe("proposition de l'IA : ce que la carte montre", () => {
  it("les trois champs différents, avec la valeur actuelle et la valeur proposée", () => {
    assert.deepEqual(champsProposes(avec({})).map((c) => [c.champ, c.actuel, c.propose]), [
      ["nature_code", "Autre", "Incident logiciel"], ["criticite", "Moyenne", "Haute"], ["titre", "DEMO mail", "DEMO : écran figé"],
    ]);
  });

  it("un champ déjà en place ou non proposé n'est pas montré ; rien de différent : pas de carte", () => {
    assert.deepEqual(champsProposes(avec({ nature_code: "autre", titre: null })).map((c) => c.champ), ["criticite"]);
    assert.equal(etatProposition(avec({ nature_code: "autre", criticite: "moyenne", titre: "DEMO mail" })), null);
    assert.equal(etatProposition({ ...TICKET, proposition_ia: null }), null);
    assert.equal(etatProposition(TICKET), null);
  });

  it("correctif suivi : la criticité égale reste proposée tant qu'aucune importance n'est choisie", () => {
    const seule = { nature_code: null, titre: null, criticite: "moyenne" };
    const suivi = (importance) => avec(seule, { correctif: { importance_choisie: importance } });
    assert.deepEqual(champsProposes(suivi(null)).map((c) => c.champ), ["criticite"]);
    assert.equal(etatProposition(suivi(null)), "a_verifier");
    assert.deepEqual(champsProposes(suivi("moyenne")), []);
    assert.deepEqual(champsProposes(avec(seule)), []);
  });

  it("un titre contenant du HTML reste le texte reçu, rendu sans balisage par la carte", () => {
    const titre = '<img src=x onerror="alert(1)"> DEMO';
    assert.equal(champsProposes(avec({ titre })).find((c) => c.champ === "titre").propose, titre);
    const carte = readFileSync(new URL("./components/PropositionIa.jsx", import.meta.url), "utf8");
    assert.doesNotMatch(carte, /dangerouslySetInnerHTML|innerHTML/);
  });

  it("une nature de sécurité est signalée, jamais applicable, et suffit à montrer la carte", () => {
    const ticket = avec({ nature_code: null, criticite: null, titre: null, nature_securite_code: "message_suspect", nature_securite_libelle: "Message suspect" });
    assert.equal(securiteProposee(ticket), "Message suspect");
    assert.deepEqual(champsProposes(ticket), []);
    assert.equal(etatProposition(ticket), "a_verifier");
    assert.equal(securiteProposee({ ...ticket, nature_code: "message_suspect" }), null);
  });

  it("indisponible, appliquée, écartée ; rien à vérifier sur un ticket clos", () => {
    assert.equal(etatProposition(avec({ statut: "indisponible" })), "indisponible");
    for (const statut of ["ferme", "annule"]) {
      assert.equal(etatProposition(avec({}, { statut })), null);
      assert.equal(etatProposition(avec({ statut: "indisponible" }, { statut })), null);
      assert.equal(etatProposition(avec({ statut: "appliquee" }, { statut })), "appliquee");
      assert.equal(etatProposition(avec({ statut: "ecartee" }, { statut })), "ecartee");
    }
  });

  it("appliquer n'envoie que les cases cochées, avec la valeur actuelle vue (un titre absent reste null)", () => {
    assert.deepEqual(valeursVues(avec({}, { titre: null }), ["criticite", "titre"]), { criticite: "moyenne", titre: null });
  });

  it("l'ancien titre ne se rétablit que si le titre appliqué est toujours en place sur un ticket ouvert", () => {
    const applique = { statut: "appliquee", champs_appliques: ["titre"], titre_precedent: "DEMO mail" };
    const titre = PROPOSITION.titre;
    assert.equal(titreRetablissable(avec(applique, { titre })), true);
    assert.equal(titreRetablissable(avec(applique, { titre: "DEMO autre" })), false);
    assert.equal(titreRetablissable(avec(applique, { titre, statut: "ferme" })), false);
    assert.equal(titreRetablissable(avec({ ...applique, champs_appliques: ["criticite"] }, { titre })), false);
  });
});

describe("proposition de l'IA : message après un refus ou une réponse perdue", () => {
  it("n'affirme jamais que rien n'a été fait ni que le ticket affiché est à jour", () => {
    assert.equal(fr["tickets.proposition.refus"], "{raison}. Vérifiez le ticket avant de recommencer.");
    assert.equal(en["tickets.proposition.refus"], "{raison}. Check the ticket before trying again.");
  });

  it("pas de point doublé quand la raison finit déjà par un point", () => {
    assert.equal(raisonSansPoint("Passerelle en erreur."), "Passerelle en erreur");
    assert.equal(raisonSansPoint("Passerelle en erreur. "), "Passerelle en erreur");
    assert.equal(raisonSansPoint("Le ticket a changé entre-temps"), "Le ticket a changé entre-temps");
    assert.equal(raisonSansPoint("Erreur 502"), "Erreur 502");
  });
});
