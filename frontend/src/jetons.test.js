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
import { readFileSync } from "node:fs";
import {
  AIDE_ASSISTANT, AIDE_DUREE, AIDE_MODIFICATION, CATALOGUE_DROITS, CONVERSION_SANS_DROIT,
  DOMAINES_DROITS, DROITS_API, DROITS_PAR_DEFAUT, DUREE_MAX_JOURS, INTERDICTIONS_PERMANENTES,
  LIBELLE_DUREE, MODES, PROFILS_JETON, adressesDepuisTexte, appliquerProfilJeton, bilanConversion,
  cartesPermissions, cleMode, confirmationMode, confirmationReseau, confirmationUsage, creationPossible,
  droitImpossible, droitsAttribuables, droitsUtilisables, erreurEtapeJeton, formulaireInitialJeton,
  formulairePourUsage, libelleCaseDroit, libelleDroit, libelleDroits, libelleReseau, libelleRoles,
  nbDroitsAttribuables, rolesDelegantsPermis, simulerActionJeton, verifierPreparationJeton,
} from "./jetons.js";

function lireFichierDepot(cheminRelatif) {
  return readFileSync(new URL(cheminRelatif, import.meta.url), "utf8");
}

// Extrait les constantes DROITS et DROITS_LECTURES declarees dans backend/app/apitoken.py et ses modules *_regles.py.
function lireDroitsServeurDepuisBackend() {
  const fichiers = [
    "../../backend/app/apitoken.py",
    "../../backend/app/lectures_regles.py",
    "../../backend/app/audit_revues_regles.py",
    "../../backend/app/exploitation_regles.py",
    "../../backend/app/connecteurs_regles.py",
    "../../backend/app/exploitation_actions_regles.py",
    "../../backend/app/connecteurs_actions_regles.py",
    "../../backend/app/revues_rgpd_actions_regles.py",
    "../../backend/app/comptes_entites_regles.py",
    "../../backend/app/suppressions_regles.py",
  ];
  const constanteDroit = /^DROIT_[A-Z0-9_]+\s*=\s*"([a-z0-9_]+)"/gm;
  const blocDroits = /^DROITS(?:_[A-Z0-9_]+)?\s*(?::[^=]+)?=\s*(?:frozenset\s*\(\s*)?[({]([\s\S]*?)[)}]/gm;
  const motifCle = /"([a-z0-9_]+)"/g;
  const ensemble = new Set();
  for (const f of fichiers) {
    const contenu = lireFichierDepot(f);
    for (const m of contenu.matchAll(constanteDroit)) ensemble.add(m[1]);
    for (const bloc of contenu.matchAll(blocDroits)) {
      for (const m of bloc[1].matchAll(motifCle)) ensemble.add(m[1]);
    }
  }
  return ensemble;
}

function lireDroitsOpenApiV1() {
  const spec = JSON.parse(lireFichierDepot("../../docs/api/openapi-v1.json"));
  const ensemble = new Set();
  for (const methodes of Object.values(spec.paths)) {
    for (const op of Object.values(methodes)) {
      if (op["x-kikan-droit"]) ensemble.add(op["x-kikan-droit"]);
    }
  }
  return ensemble;
}

describe("parite stricte du catalogue interface contre le serveur", () => {
  const droitsServeur = lireDroitsServeurDepuisBackend();
  const droitsOpenApi = lireDroitsOpenApiV1();

  it("aucune permission affichee que le serveur n'accorde pas, aucune accordee qui ne soit pas affichee", () => {
    const clesUi = CATALOGUE_DROITS.map((d) => d.cle);
    assert.equal(new Set(clesUi).size, clesUi.length, "doublon dans CATALOGUE_DROITS");
    assert.deepEqual([...clesUi].sort(), [...droitsServeur].sort());
    assert.deepEqual(DROITS_API.map(([k]) => k), clesUi);
    // Toute route /v1 declarant x-kikan-droit est couverte ; seul tickets_interne agit en modificateur interne de tickets.
    const attenduAvecModificateur = new Set([...droitsOpenApi, "tickets_interne"]);
    assert.deepEqual([...clesUi].sort(), [...attenduAvecModificateur].sort());
  });

  it("chaque droit appartient a l'un des 7 domaines et ses roles delegants correspondent au serveur", () => {
    const idsDomaines = new Set(DOMAINES_DROITS.map((d) => d.id));
    assert.equal(idsDomaines.size, 7);
    for (const d of CATALOGUE_DROITS) {
      assert.ok(idsDomaines.has(d.domaine), `${d.cle} : domaine inconnu ${d.domaine}`);
      assert.ok(d.rolesAssistant.includes("informatique"), `${d.cle} : informatique doit toujours pouvoir deleguer`);
      if (d.rolesAssistant.includes("lecture")) {
        assert.equal(d.genre, "lecture", `${d.cle} : le role lecture ne delegue jamais d'action`);
      }
    }
    const droitsLectureRole = CATALOGUE_DROITS.filter((d) => d.rolesAssistant.includes("lecture")).map((d) => d.cle).sort();
    assert.deepEqual(droitsLectureRole, [
      "detentions_lecture", "fiche_materiel_lecture", "previsions_lecture", "recherche_lecture",
      "retours_stock_lecture", "revues_acces_lecture", "revues_lecture", "stats_parc_lecture",
    ]);
  });

  it("un droit non permis pour l'usage ou le role delegant est exclu des choix attribuables", () => {
    const attrAssistantInfo = new Set(droitsAttribuables("assistant", ["informatique"]).map((d) => d.cle));
    assert.equal(attrAssistantInfo.has("tickets_ecriture"), false, "tickets_ecriture est interdit aux assistants");
    assert.equal(attrAssistantInfo.size, CATALOGUE_DROITS.length - 1);

    const attrAssistantRh = new Set(droitsAttribuables("assistant", ["rh"]).map((d) => d.cle));
    assert.equal(attrAssistantRh.has("audit_lecture"), false, "audit_lecture est reserve a l'informatique");
    assert.equal(attrAssistantRh.has("assets_ecriture"), false, "assets_ecriture est reserve a l'informatique");
    assert.equal(attrAssistantRh.has("arrivees_ecriture"), true);
    assert.equal(attrAssistantRh.has("applications_ecriture"), true);

    const attrOutil = new Set(droitsAttribuables("outil").map((d) => d.cle));
    assert.equal(attrOutil.has("tickets_ecriture"), true);
    for (const reserveAssistant of [
      "applications_ecriture", "remises_ecriture", "chartes_ecriture", "tickets_securite_ecriture",
      "parametrage_ecriture", "parametrage_suppression", "parametrage_fusion", "postes_validation",
      "postes_code_ecriture", "exploitation_action", "emails_action", "import_action", "connecteurs_action",
      "revues_action", "rgpd_action", "entites_action", "jetons_action", "comptes_action",
      "salaries_suppression", "materiel_suppression", "materiel_reforme", "pieces_jointes_tickets_suppression",
    ]) {
      assert.equal(attrOutil.has(reserveAssistant), false, `${reserveAssistant} est refuse aux jetons outil par /v1`);
      assert.equal(droitImpossible(reserveAssistant, "outil"), true, reserveAssistant);
    }
    assert.equal(nbDroitsAttribuables("outil"), 45);
    assert.equal(nbDroitsAttribuables("assistant", ["informatique"]), 66);
  });
});

describe("profils, 3 cartes de permissions et parcours en 5 questions", () => {
  it("les 4 profils proposent uniquement des droits exercables par leurs roles delegants", () => {
    assert.deepEqual(Object.keys(PROFILS_JETON), ["parc", "rh", "audit", "mesure"]);
    for (const p of Object.values(PROFILS_JETON)) {
      const effectifs = droitsUtilisables(p.droits, p.usage, p.roles);
      assert.deepEqual(effectifs, p.droits, `droits inoperants dans le profil ${p.id}`);
    }
    const cartesAudit = cartesPermissions(PROFILS_JETON.audit.droits, "assistant", PROFILS_JETON.audit.roles);
    assert.equal(cartesAudit.lecture.total, 10);
    assert.equal(cartesAudit.action.total, 0);
    assert.equal(cartesAudit.jamais.total, INTERDICTIONS_PERMANENTES.length);
  });

  it("formulaireInitialJeton : mode strict par defaut, local, 90 jours (<= 365)", () => {
    const f = formulaireInitialJeton();
    assert.equal(f.strict, true);
    assert.equal(f.hebergement, "local");
    assert.equal(f.jours, 90);
    assert.equal(f.profil, "parc");
    assert.equal(f.usage, "assistant");
  });

  it("score de preparation et verification en 7 points", () => {
    const f0 = formulaireInitialJeton();
    const v0 = verifierPreparationJeton(f0);
    assert.equal(v0.requisOk, false, "nom, perimetre et IP locale manquent au depart");
    assert.equal(v0.mot, "À compléter");

    const fPret = { ...f0, nom: "Assistant parc atelier", globale: true, ips: "192.0.2.10/32" };
    const vPret = verifierPreparationJeton(fPret);
    assert.equal(vPret.requisOk, true);
    assert.equal(vPret.score, 100);
    assert.equal(vPret.mot, "Prêt à créer");

    const fExterneLong = { ...fPret, hebergement: "externe", ips: "", jours: 365 };
    const vExt = verifierPreparationJeton(fExterneLong);
    assert.equal(vExt.requisOk, true);
    assert.ok(vExt.score < 85 && vExt.score >= 55);
  });

  it("validation etape par etape des 5 questions", () => {
    const f = formulaireInitialJeton();
    assert.match(erreurEtapeJeton(f, 1), /3 à 60 caractères/);
    const f1 = { ...f, nom: "Assistant RH" };
    assert.equal(erreurEtapeJeton(f1, 1), null);
    assert.match(erreurEtapeJeton(f1, 2), /au moins une entité/);
    const f2 = { ...f1, entites: [1] };
    assert.equal(erreurEtapeJeton(f2, 2), null);
    assert.equal(erreurEtapeJeton(f2, 3), null);
    assert.match(erreurEtapeJeton(f2, 4), /adresse IP/);
    const f4 = { ...f2, ips: "192.0.2.0/28" };
    assert.equal(erreurEtapeJeton(f4, 4), null);
    assert.equal(erreurEtapeJeton(f4, 5), null);
    assert.match(erreurEtapeJeton({ ...f4, jours: 366 }, 5), /365/);
  });

  it("simulation avant creation : pastilles explicites pour action permise, lecture seule et interdiction", () => {
    const fParc = { ...formulaireInitialJeton(), nom: "Test", globale: true, ips: "192.0.2.1" };
    const simPermis = simulerActionJeton(fParc, "permis");
    assert.deepEqual(simPermis.pastilles.map((p) => p.texte), [
      "Simulation", "Nécessite votre confirmation", "Aperçu seulement",
    ]);

    const fAudit = appliquerProfilJeton(fParc, "audit");
    const simAudit = simulerActionJeton(fAudit, "permis");
    assert.deepEqual(simAudit.pastilles.map((p) => p.texte), ["Simulation", "Refusé : droit non attribué"]);

    const simInterdit = simulerActionJeton(fParc, "interdit");
    assert.deepEqual(simInterdit.pastilles.map((p) => p.texte), ["Simulation", "Refusé : jamais autorisé"]);
  });
});

describe("decisions non regressees : mode strict, usage, duree 365 j, hebergement local/externe et typographie", () => {
  it("DROITS_PAR_DEFAUT : lecture des referentiels incluse, aucun droit sensible", () => {
    assert.ok(DROITS_PAR_DEFAUT.includes("referentiels_lecture"));
    assert.equal(DROITS_PAR_DEFAUT.includes("tickets_lecture"), false);
    assert.equal(DROITS_PAR_DEFAUT.includes("audit_lecture"), false);
  });

  it("cleMode, MODES, confirmationMode et libelleDroits", () => {
    assert.equal(cleMode(true), "strict");
    assert.equal(cleMode(false), "souple");
    assert.match(MODES.strict.aide, /refusée/);
    assert.match(AIDE_MODIFICATION, /modifiable/);
    assert.equal(confirmationMode("Inv", false).danger, true);
    assert.equal(confirmationMode("Inv", true).danger, false);
    assert.equal(libelleDroits(["referentiels_lecture"]), "Lire les référentiels");
    assert.equal(libelleDroits(["inconnu"]), "inconnu");
  });

  it("libelleDroit et libelleCaseDroit : mention unique de validation humaine", () => {
    assert.equal(libelleDroit("users_ecriture", "Écrire les salariés", "assistant"), "Écrire les salariés (sous validation humaine)");
    assert.equal(libelleDroit("users_lecture", "Lire les salariés", "assistant"), "Lire les salariés");
    assert.equal(libelleDroit("tickets_ecriture", "Écrire les tickets", "assistant"), "Écrire les tickets (impossible pour un assistant)");
    for (const d of CATALOGUE_DROITS) {
      for (const u of ["outil", "assistant"]) {
        const rendu = libelleCaseDroit(d, u);
        assert.ok((rendu.match(/validation humaine/gi) || []).length <= 1, `${d.cle} (${u}) : ${rendu}`);
      }
    }
  });

  it("passage outil <-> assistant, conversion et rolesDelegantsPermis", () => {
    const fOutil = formulairePourUsage(formulaireInitialJeton(), "outil");
    assert.equal(fOutil.usage, "outil");
    assert.deepEqual(fOutil.roles, []);
    assert.deepEqual(fOutil.droits, DROITS_PAR_DEFAUT);

    const fAssist = formulairePourUsage({ ...fOutil, droits: ["assets_lecture", "tickets_ecriture"], strict: false }, "assistant");
    assert.equal(fAssist.strict, true);
    assert.deepEqual(fAssist.droits, ["assets_lecture"]);

    assert.deepEqual(bilanConversion(["tickets_ecriture"]), { possible: false, perdus: ["tickets_ecriture"] });
    const b = bilanConversion(["assets_lecture", "tickets_ecriture"]);
    assert.deepEqual(b, { possible: true, perdus: ["tickets_ecriture"] });
    assert.match(confirmationUsage("GLPI", true, b.perdus).message, /mode strict est imposé.*Écrire les tickets/);
    assert.match(CONVERSION_SANS_DROIT, /nouveau jeton/);
    assert.match(AIDE_ASSISTANT, /5 minutes.*30 minutes.*non réglables/);
    assert.equal(libelleRoles(["informatique", "rh"]), "informatique, RH");

    // Sans droit de lecture complementaire, le role lecture n'est pas propose a la conversion.
    assert.deepEqual(rolesDelegantsPermis(["assets_lecture"]).map(([r]) => r), ["rh", "informatique"]);
    assert.deepEqual(rolesDelegantsPermis(["stats_parc_lecture"]).map(([r]) => r), ["rh", "informatique", "lecture"]);
  });

  it("duree 365 jours max et hebergement local lie aux IP", () => {
    assert.equal(DUREE_MAX_JOURS, 365);
    assert.match(LIBELLE_DUREE, /365 au plus/);
    assert.match(AIDE_DUREE, /nouveau jeton/);
    assert.deepEqual(adressesDepuisTexte(" 10.0.0.12, 10.0.0.0/28\nfd00::12 "), ["10.0.0.12", "10.0.0.0/28", "fd00::12"]);
    const base = { droits: ["assets_lecture"], usage: "outil", roles: [], hebergement: "local", ips: "", jours: 90 };
    assert.equal(creationPossible(base), false);
    assert.equal(creationPossible({ ...base, ips: "10.0.0.12" }), true);
    assert.equal(creationPossible({ ...base, hebergement: "externe" }), true);
    assert.equal(libelleReseau({ hebergement: "local", ips_autorisees: ["10.0.0.12/32"] }), "local : 10.0.0.12/32");
    assert.match(confirmationReseau("IA").message, /nouveau jeton/);
  });

  it("aucun tiret cadratin ni demi-cadratin et aucun style en ligne dans les fichiers du lot E2", () => {
    const fichiersLot = [
      "./jetons.js",
      "./components/charte/PastilleEtat.jsx",
      "./pages/CartesPermissionsJeton.jsx",
      "./pages/AssistantNouveauJeton.jsx",
      "./pages/ParametresJetons.jsx",
    ];
    for (const f of fichiersLot) {
      const src = lireFichierDepot(f);
      assert.doesNotMatch(src, /[\u2013\u2014]/, `tiret long interdit dans ${f}`);
      if (f.endsWith(".jsx")) assert.doesNotMatch(src, /\bstyle=/, `style en ligne interdit dans ${f}`);
    }
  });
});
