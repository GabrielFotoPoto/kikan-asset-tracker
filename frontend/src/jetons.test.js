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

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  AIDE_ASSISTANT, CONVERSION_SANS_DROIT, adressesDepuisTexte, bilanConversion, confirmationReseau, confirmationUsage,
  creationPossible, droitImpossible, droitsUtilisables, libelleReseau,
  formulairePourUsage, libelleDroit, libelleRoles,
  AIDE_DUREE,
  AIDE_MODIFICATION,
  DROITS_API,
  DUREE_MAX_JOURS,
  LIBELLE_DUREE,
  DROITS_PAR_DEFAUT,
  MODES,
  cleMode,
  confirmationMode,
  libelleDroits,
} from "./jetons.js";

const DROITS_LECTURES = [
  "fiche_materiel_lecture", "retours_stock_lecture", "renouvellements_lecture", "pieces_jointes_tickets_lecture",
  "compteurs_tickets_lecture", "stats_parc_lecture", "stats_tickets_lecture", "previsions_lecture",
  "detentions_lecture", "recherche_lecture",
  "audit_lecture", "revues_lecture", "revues_acces_lecture", "revues_retraits_lecture", "revues_periode_lecture",
  "revues_rapport_lecture", "rgpd_lecture",
  "exploitation_lecture", "emails_lecture",
  "import_lecture", "connecteurs_lecture",
  "exploitation_action", "emails_action",
  "import_action", "connecteurs_action",
  "revues_action", "rgpd_action",
  "comptes_lecture", "jetons_lecture", "entites_lecture", "entites_action", "jetons_action", "comptes_action",
];

const DROITS_SERVEUR = [
  ...DROITS_LECTURES,
  "assets_lecture", "assets_ecriture", "users_lecture", "users_ecriture",
  "tickets_lecture", "tickets_ecriture", "tickets_interne", "referentiels_lecture", "postes_demande",
  "arrivees_ecriture", "users_correction", "besoins_lecture", "besoins_ecriture", "besoins_statut", "depart_ecriture",
  "remises_lecture", "remises_ecriture", "documents_lecture", "applications_lecture", "applications_ecriture",
  "parametrage_lecture", "parametrage_ecriture", "parametrage_suppression", "parametrage_fusion",
  "postes_validation", "postes_code_ecriture", "chartes_lecture", "chartes_ecriture",
  "tickets_securite_lecture", "tickets_securite_ecriture",
  "salaries_suppression", "materiel_suppression", "materiel_reforme", "pieces_jointes_tickets_suppression",
];

describe("jetons", () => {
  it("DROITS_API : propose exactement les droits du serveur (apitoken.DROITS), sans doublon", () => {
    const cles = DROITS_API.map(([k]) => k);
    assert.deepEqual([...cles].sort(), [...DROITS_SERVEUR].sort());
    assert.equal(new Set(cles).size, cles.length);
  });

  it("DROITS_PAR_DEFAUT : lecture des referentiels cochee, droits sensibles non coches", () => {
    assert.ok(DROITS_PAR_DEFAUT.includes("referentiels_lecture"));
    for (const sensible of [...DROITS_LECTURES, "tickets_lecture", "tickets_interne", "users_ecriture", "arrivees_ecriture", "users_correction",
      "besoins_ecriture", "besoins_statut", "depart_ecriture", "remises_lecture", "remises_ecriture", "documents_lecture",
      "applications_lecture", "applications_ecriture",
      "parametrage_lecture", "parametrage_ecriture", "parametrage_suppression", "parametrage_fusion",
      "postes_validation", "postes_code_ecriture", "chartes_lecture", "chartes_ecriture",
      "tickets_securite_lecture", "tickets_securite_ecriture",
      "salaries_suppression", "materiel_suppression", "materiel_reforme", "pieces_jointes_tickets_suppression"]) {
      assert.ok(!DROITS_PAR_DEFAUT.includes(sensible));
    }
    for (const d of DROITS_PAR_DEFAUT) assert.ok(DROITS_SERVEUR.includes(d));
  });

  it("cleMode : vrai donne strict, faux donne souple", () => {
    assert.equal(cleMode(true), "strict");
    assert.equal(cleMode(false), "souple");
  });

  it("MODES : explique la difference en francais simple", () => {
    assert.match(MODES.strict.aide, /refusée/);
    assert.match(MODES.strict.aide, /ne change jamais/);
    assert.match(MODES.souple.aide, /ajoutée à la liste/);
    assert.match(AIDE_MODIFICATION, /modifiable/);
  });

  it("libelleDroits : libelles connus, code brut pour un droit inconnu", () => {
    assert.equal(libelleDroits(["assets_lecture", "referentiels_lecture"]).split(", ")[0], "Lire le matériel");
    assert.equal(libelleDroits(["referentiels_lecture"]), "Lire les référentiels");
    assert.match(libelleDroits(["tickets_lecture"]), /droit sensible/);
    assert.equal(libelleDroits(["droit_futur"]), "droit_futur");
    assert.equal(libelleDroits([]), "");
  });

  it("confirmationMode : passer en souple est signale comme risque, passer en strict ne l'est pas", () => {
    const souple = confirmationMode("Inventaire fictif", false);
    assert.equal(souple.danger, true);
    assert.equal(souple.confirmLabel, "Passer en souple");
    assert.match(souple.title, /Inventaire fictif/);
    assert.match(souple.message, /créer des services/);
    const strict = confirmationMode("Inventaire fictif", true);
    assert.equal(strict.danger, false);
    assert.equal(strict.confirmLabel, "Passer en strict");
    assert.match(strict.message, /refusées/);
  });

  it("aucun texte n'utilise de tiret cadratin ni demi-cadratin", () => {
    const textes = [AIDE_MODIFICATION, MODES.strict.aide, MODES.souple.aide, MODES.strict.titre, MODES.souple.titre,
      ...DROITS_API.map(([, l]) => l), ...Object.values(confirmationMode("x", true)), ...Object.values(confirmationMode("x", false))];
    for (const t of textes) assert.ok(!/[\u2013\u2014]/.test(String(t)), t);
  });
});

describe("usage des jetons (lot 0c)", () => {
  it("une ecriture d'assistant est annoncee sous validation humaine, une lecture non", () => {
    assert.equal(libelleDroit("users_ecriture", "Écrire les salariés", "assistant"), "Écrire les salariés (sous validation humaine)");
    assert.equal(libelleDroit("users_lecture", "Lire les salariés", "assistant"), "Lire les salariés");
    assert.equal(libelleDroit("users_ecriture", "Écrire les salariés", "outil"), "Écrire les salariés");
    assert.equal(libelleDroit("assets_ecriture", "Écrire le matériel", "assistant"), "Écrire le matériel (sous validation humaine)");
    assert.equal(libelleDroit("tickets_ecriture", "Écrire les tickets", "assistant"), "Écrire les tickets (impossible pour un assistant)");
  });
  it("arrivee et correction d'un salarie (lot 0d-1) : sous validation humaine pour un assistant", () => {
    assert.equal(libelleDroit("arrivees_ecriture", "Déclarer une arrivée", "assistant"), "Déclarer une arrivée (sous validation humaine)");
    assert.equal(libelleDroit("users_correction", "Corriger un salarié", "assistant"), "Corriger un salarié (sous validation humaine)");
    assert.equal(libelleDroit("besoins_statut", "Changer le statut", "assistant"), "Changer le statut (sous validation humaine)");
    assert.equal(libelleDroit("besoins_lecture", "Lire les besoins", "assistant"), "Lire les besoins");
    assert.equal(libelleDroit("depart_ecriture", "Déclarer les départs", "assistant"), "Déclarer les départs (sous validation humaine)");
    assert.equal(libelleDroit("depart_ecriture", "Déclarer les départs", "outil"), "Déclarer les départs");
    assert.equal(libelleDroit("remises_ecriture", "Créer des remises", "assistant"), "Créer des remises (sous validation humaine)");
    assert.equal(libelleDroit("documents_lecture", "Lire les documents signés", "assistant"), "Lire les documents signés");
    assert.equal(libelleDroit("applications_ecriture", "Gérer les accès applicatifs", "assistant"),
      "Gérer les accès applicatifs (sous validation humaine)");
    assert.equal(libelleDroit("applications_lecture", "Lire les accès applicatifs", "assistant"), "Lire les accès applicatifs");
    assert.equal(libelleDroit("parametrage_lecture", "Lire le paramétrage", "assistant"), "Lire le paramétrage");
    assert.equal(libelleDroit("parametrage_ecriture", "Modifier le paramétrage", "assistant"),
      "Modifier le paramétrage (sous validation humaine)");
    assert.equal(libelleDroit("parametrage_suppression", "Supprimer du paramétrage", "assistant"),
      "Supprimer du paramétrage (sous validation humaine)");
    assert.equal(libelleDroit("parametrage_fusion", "Fusionner le catalogue", "assistant"),
      "Fusionner le catalogue (sous validation humaine)");
    assert.equal(libelleDroit("postes_validation", "Valider les demandes de poste", "assistant"),
      "Valider les demandes de poste (sous validation humaine)");
    assert.equal(libelleDroit("postes_code_ecriture", "Changer le code d'un poste", "assistant"),
      "Changer le code d'un poste (sous validation humaine)");
    assert.equal(libelleDroit("arrivees_ecriture", "Déclarer une arrivée", "outil"), "Déclarer une arrivée");
  });
  it("aucun droit n'affiche deux fois ou de facon incoherente la mention de validation humaine", () => {
    for (const [cle, libelle, court] of DROITS_API) {
      assert.doesNotMatch(libelle, /validation humaine/i, `${cle} (formulaire)`);
      if (court) assert.doesNotMatch(court, /validation humaine/i, `${cle} (liste)`);
      for (const usage of ["outil", "assistant"]) {
        const rendu = libelleDroit(cle, libelle, usage);
        assert.doesNotMatch(rendu, /\(validation humaine\)/i, `${cle} (${usage})`);
        const nb = (rendu.match(/validation humaine/gi) || []).length;
        assert.ok(nb <= 1, `${cle} (${usage}) : ${rendu}`);
      }
    }
  });
  it("roles delegants lisibles", () => {
    assert.equal(libelleRoles(["informatique", "rh"]), "informatique, RH");
    assert.equal(libelleRoles([]), "");
  });
  it("passage en assistant : definitif, mode strict impose s'il etait souple", () => {
    assert.match(confirmationUsage("Bot", false).message, /définitif/);
    assert.doesNotMatch(confirmationUsage("Bot", false).message, /strict/);
    assert.match(confirmationUsage("Bot", true).message, /mode strict est imposé/);
  });
  it("les durees sont annoncees fixes", () => {
    assert.match(AIDE_ASSISTANT, /5 minutes/);
    assert.match(AIDE_ASSISTANT, /30 minutes/);
    assert.match(AIDE_ASSISTANT, /non réglables/);
  });
});

describe("jetons assistant : droits impossibles (relecture 0c-2)", () => {
  const FORM = { nom: "x", droits: ["tickets_ecriture"], usage: "outil", strict: false, roles: [] };

  it("droitImpossible : seule l'ecriture des tickets, et seulement pour un assistant", () => {
    assert.equal(droitImpossible("tickets_ecriture", "assistant"), true);
    assert.equal(droitImpossible("tickets_ecriture", "outil"), false);
    for (const d of DROITS_SERVEUR.filter((x) => x !== "tickets_ecriture")) assert.equal(droitImpossible(d, "assistant"), false, d);
  });

  it("passage du formulaire en assistant : case decochee, strict impose, roles gardes ; retour outil : roles vides", () => {
    const a = formulairePourUsage({ ...FORM, droits: ["assets_lecture", "tickets_ecriture"], roles: ["rh"] }, "assistant");
    assert.deepEqual(a.droits, ["assets_lecture"]);
    assert.equal(a.strict, true);
    assert.deepEqual(a.roles, ["rh"]);
    const o = formulairePourUsage(a, "outil");
    assert.deepEqual(o.roles, []);
    assert.deepEqual(o.droits, ["assets_lecture"]);
  });

  it("creation impossible sans droit utilisable (assistant avec seulement l'ecriture des tickets)", () => {
    assert.equal(creationPossible({ ...FORM, usage: "assistant", roles: ["rh"] }), false);
    assert.equal(creationPossible(formulairePourUsage({ ...FORM, roles: ["rh"] }, "assistant")), false);
    assert.equal(creationPossible({ ...FORM, usage: "assistant", droits: ["tickets_ecriture", "users_ecriture"], roles: ["rh"] }), true);
    assert.equal(creationPossible({ ...FORM, usage: "assistant", droits: ["users_ecriture"], roles: [] }), false);
    assert.equal(creationPossible(FORM), true);
    assert.equal(creationPossible({ ...FORM, droits: [] }), false);
  });

  it("droitsUtilisables : ce qui est envoye a la creation n'inclut jamais un droit impossible", () => {
    assert.deepEqual(droitsUtilisables(["tickets_ecriture", "postes_demande"], "assistant"), ["postes_demande"]);
    assert.deepEqual(droitsUtilisables(["tickets_ecriture"], "outil"), ["tickets_ecriture"]);
    assert.deepEqual(droitsUtilisables(undefined, "assistant"), []);
  });

  it("conversion outil -> assistant : refusee sans droit utilisable, droit perdu annonce sinon", () => {
    assert.deepEqual(bilanConversion(["tickets_ecriture"]), { possible: false, perdus: ["tickets_ecriture"] });
    assert.deepEqual(bilanConversion(["assets_lecture"]), { possible: true, perdus: [] });
    const b = bilanConversion(["assets_lecture", "tickets_ecriture"]);
    assert.deepEqual(b, { possible: true, perdus: ["tickets_ecriture"] });
    assert.match(confirmationUsage("GLPI", false, b.perdus).message, /inopérant.*Écrire les tickets/);
    assert.doesNotMatch(confirmationUsage("GLPI", false).message, /inoperant/);
    assert.match(CONVERSION_SANS_DROIT, /nouveau jeton/);
  });
});

describe("duree de validite d'un jeton", () => {
  it("365 jours au plus, comme le serveur ; prolonger = creer un nouveau jeton", () => {
    assert.equal(DUREE_MAX_JOURS, 365);
    assert.match(LIBELLE_DUREE, /365 au plus/);
    assert.doesNotMatch(LIBELLE_DUREE, /730/);
    assert.match(AIDE_DUREE, /nouveau jeton/);
  });
});

describe("hebergement d'un jeton", () => {
  it("decoupe les adresses saisies", () => {
    assert.deepEqual(adressesDepuisTexte(" 10.0.0.12, 10.0.0.0/28\nfd00::12 ,, "), ["10.0.0.12", "10.0.0.0/28", "fd00::12"]);
    assert.deepEqual(adressesDepuisTexte(""), []);
  });
  it("un jeton local exige au moins une adresse", () => {
    const form = { droits: ["assets_lecture"], usage: "outil", roles: [], hebergement: "local", ips: "" };
    assert.equal(creationPossible(form), false);
    assert.equal(creationPossible({ ...form, ips: "10.0.0.12" }), true);
    assert.equal(creationPossible({ ...form, hebergement: "externe" }), true);
  });
  it("libelle et confirmation", () => {
    assert.equal(libelleReseau({ hebergement: "local", ips_autorisees: ["10.0.0.12/32"] }), "local : 10.0.0.12/32");
    assert.equal(libelleReseau({ hebergement: "externe", ips_autorisees: [] }), "externe, toute adresse");
    assert.match(confirmationReseau("IA").message, /nouveau jeton/);
  });
});
