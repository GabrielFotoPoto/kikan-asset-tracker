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

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { LANGUE_DEFAUT, definirLangue } from "./i18n.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));
import {
  AIDE_ASSISTANT, AIDE_DUREE, AIDE_MODIFICATION, CATALOGUE_DROITS, CONVERSION_SANS_DROIT,
  DOMAINES_DROITS, DROITS_API, DROITS_PAR_DEFAUT, DUREE_MAX_JOURS, INTERDICTIONS_PERMANENTES,
  LIBELLE_DUREE, MODES, PROFILS_JETON, adressesDepuisTexte, appliquerProfilJeton, bilanConversion,
  cartesPermissions, cleMode, confirmationMode, confirmationReseau, confirmationUsage,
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

function lireSpecOpenApiV1() {
  return JSON.parse(lireFichierDepot("../../docs/api/openapi-v1.json"));
}

// Route ouverte par l'un OU l'autre droit (issue #483) : x-kikan-droit porte alors une liste plutot qu'une chaine.
function droitsDeOperation(op) {
  const droit = op["x-kikan-droit"];
  if (!droit) return [];
  return Array.isArray(droit) ? droit : [droit];
}

function lireDroitsOpenApiV1(spec) {
  const ensemble = new Set();
  for (const methodes of Object.values(spec.paths)) {
    for (const op of Object.values(methodes)) {
      for (const d of droitsDeOperation(op)) ensemble.add(d);
    }
  }
  return ensemble;
}

// Derive depuis docs/api/openapi-v1.json les droits dont 100 % des operations /v1 documentent un refus 403 pour un jeton outil
// (la preuve sur l'AST des routes et des regles PROFIL_OUTIL est dans backend/tests/test_jetons_catalogue.py).
function lireDroitsRefusesOutilOpenApiV1(spec) {
  const operationsParDroit = new Map();
  for (const methodes of Object.values(spec.paths)) {
    for (const op of Object.values(methodes)) {
      for (const droit of droitsDeOperation(op)) {
        const liste = operationsParDroit.get(droit) || [];
        liste.push(op);
        operationsParDroit.set(droit, liste);
      }
    }
  }
  const refuses = new Set();
  for (const [droit, ops] of operationsParDroit.entries()) {
    const toutesRefuseesAuxOutils = ops.length > 0 && ops.every((op) => {
      const desc403 = op.responses?.["403"]?.description || "";
      return /jeton outil/i.test(desc403);
    });
    if (toutesRefuseesAuxOutils) refuses.add(droit);
  }
  return refuses;
}

describe("parite stricte du catalogue interface contre le serveur", () => {
  const specOpenApi = lireSpecOpenApiV1();
  const droitsServeur = lireDroitsServeurDepuisBackend();
  const droitsOpenApi = lireDroitsOpenApiV1(specOpenApi);
  const refusesOutilOpenApi = lireDroitsRefusesOutilOpenApiV1(specOpenApi);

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
      if (["vm_ecriture", "edr_lecture", "edr_ecriture", "edr_changements_lecture"].includes(d.cle)) {
        assert.deepEqual(d.rolesAssistant, [], `${d.cle} : jamais delegue a un assistant`);
      } else {
        assert.ok(d.rolesAssistant.includes("informatique"), `${d.cle} : informatique doit toujours pouvoir deleguer`);
      }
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

  it("un droit non permis sur /v1 pour l'usage ou le role delegant est exclu des choix attribuables", () => {
    const attrAssistantInfo = new Set(droitsAttribuables("assistant", ["informatique"]).map((d) => d.cle));
    assert.equal(attrAssistantInfo.has("tickets_ecriture"), false, "tickets_ecriture est interdit aux assistants");
    assert.equal(attrAssistantInfo.has("tickets_creation"), false, "tickets_creation est interdit aux assistants");
    assert.equal(attrAssistantInfo.has("tickets_proposition"), false, "tickets_proposition est interdit aux assistants");
    assert.equal(attrAssistantInfo.has("vm_lecture"), true, "vm_lecture est autorise aux assistants informatique");
    assert.equal(attrAssistantInfo.has("vm_ecriture"), false, "vm_ecriture est interdit aux assistants");
    assert.equal(attrAssistantInfo.has("edr_lecture"), false, "edr_lecture est interdit aux assistants");
    assert.equal(attrAssistantInfo.has("edr_ecriture"), false, "edr_ecriture est interdit aux assistants");
    assert.equal(attrAssistantInfo.has("edr_changements_lecture"), false, "edr_changements_lecture est interdit aux assistants");
    assert.equal(attrAssistantInfo.size, CATALOGUE_DROITS.length - 7);

    const attrAssistantRh = new Set(droitsAttribuables("assistant", ["rh"]).map((d) => d.cle));
    assert.equal(attrAssistantRh.has("audit_lecture"), false, "audit_lecture est reserve a l'informatique");
    assert.equal(attrAssistantRh.has("assets_ecriture"), false, "assets_ecriture est reserve a l'informatique");
    assert.equal(attrAssistantRh.has("arrivees_ecriture"), true);
    assert.equal(attrAssistantRh.has("applications_ecriture"), true);

    const attrOutil = new Set(droitsAttribuables("outil").map((d) => d.cle));
    assert.equal(attrOutil.has("tickets_ecriture"), true);
    const nonProposesOutilUi = CATALOGUE_DROITS.filter((d) => !d.outilPermis).map((d) => d.cle).sort();
    assert.deepEqual(nonProposesOutilUi, [...refusesOutilOpenApi].sort());
    for (const reserveAssistant of refusesOutilOpenApi) {
      assert.equal(attrOutil.has(reserveAssistant), false, `${reserveAssistant} est refuse aux jetons outil par /v1`);
      assert.equal(droitImpossible(reserveAssistant, "outil"), true, reserveAssistant);
    }
    assert.equal(nbDroitsAttribuables("outil"), CATALOGUE_DROITS.length - refusesOutilOpenApi.size);
    assert.equal(nbDroitsAttribuables("assistant", ["informatique"]), CATALOGUE_DROITS.length - 7);
  });
});

describe("profils, 3 cartes de permissions et parcours en 5 questions", () => {
  it("les 4 profils proposent uniquement des droits exercables par leurs roles delegants et reinitialisent la portee globale", () => {
    assert.deepEqual(Object.keys(PROFILS_JETON), ["parc", "rh", "audit", "mesure"]);
    for (const p of Object.values(PROFILS_JETON)) {
      const effectifs = droitsUtilisables(p.droits, p.usage, p.roles);
      assert.deepEqual(effectifs, p.droits, `droits inoperants dans le profil ${p.id}`);
    }
    const cartesAudit = cartesPermissions(PROFILS_JETON.audit.droits, "assistant", PROFILS_JETON.audit.roles);
    assert.equal(cartesAudit.lecture.total, 10);
    assert.equal(cartesAudit.action.total, 0);
    assert.equal(cartesAudit.jamais.droits.length, INTERDICTIONS_PERMANENTES.length);
    assert.equal("total" in cartesAudit.jamais, false, "jamais est constant et ne porte pas de compteur calcule par jeton");

    // Passer d'un profil global (audit) a un profil cible (parc, rh, mesure) ne doit jamais heriter de globale: true.
    const fAudit = appliquerProfilJeton(formulaireInitialJeton(), "audit");
    assert.equal(fAudit.globale, true);
    for (const cible of ["parc", "rh", "mesure"]) {
      const fCible = appliquerProfilJeton(fAudit, cible);
      assert.equal(fCible.globale, false, `passage audit -> ${cible} ne doit pas conserver globale=true`);
      assert.deepEqual(fCible.entites, []);
    }
  });

  it("tickets_interne ne contredit jamais la carte Lecture ('il ne modifie rien')", () => {
    // Assistant : tickets_ecriture est impossible, tickets_interne ne permet que la lecture.
    const cAssistant = cartesPermissions(["tickets_lecture", "tickets_interne"], "assistant", ["informatique"]);
    assert.deepEqual(cAssistant.lecture.droits.map((d) => d.court), ["Lire les tickets", "Lire les notes internes"]);
    assert.equal(cAssistant.action.total, 0);

    // Outil sans tickets_ecriture : POST /commentaires est refuse en 403, tickets_interne reste en lecture seule.
    const cOutilLecture = cartesPermissions(["tickets_lecture", "tickets_interne"], "outil");
    assert.deepEqual(cOutilLecture.lecture.droits.map((d) => d.court), ["Lire les tickets", "Lire les notes internes"]);
    assert.equal(cOutilLecture.action.total, 0);

    // Outil avec tickets_ecriture : tickets_interne permet aussi d'ajouter des notes internes -> carte Actions, jamais Lecture.
    const cOutilEcriture = cartesPermissions(["tickets_lecture", "tickets_interne", "tickets_ecriture"], "outil");
    assert.deepEqual(cOutilEcriture.lecture.droits.map((d) => d.court), ["Lire les tickets"]);
    assert.deepEqual(cOutilEcriture.action.droits.map((d) => d.court), [
      "Lire et ajouter des notes internes", "Écrire les tickets",
    ]);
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

  it("libelleDroit et libelleCaseDroit : mention unique de validation humaine et clarte de tickets_interne", () => {
    assert.equal(libelleDroit("users_ecriture", "Écrire les salariés", "assistant"), "Écrire les salariés (sous validation humaine)");
    assert.equal(libelleDroit("users_lecture", "Lire les salariés", "assistant"), "Lire les salariés");
    assert.equal(libelleDroit("tickets_ecriture", "Écrire les tickets", "assistant"), "Écrire les tickets (impossible pour un assistant)");
    assert.equal(libelleDroit("tickets_interne", undefined, "assistant"), "Lire les notes internes des tickets");
    const droitInterne = CATALOGUE_DROITS.find((d) => d.cle === "tickets_interne");
    assert.equal(libelleCaseDroit(droitInterne, "assistant"), "Lire les notes internes");
    assert.match(libelleCaseDroit(droitInterne, "outil"), /Écrire les tickets/);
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
    const base = {
      nom: "Inventaire local", source: "api", globale: true, entites: [],
      droits: ["assets_lecture"], usage: "outil", roles: [], hebergement: "local", ips: "", jours: 90,
    };
    assert.equal(verifierPreparationJeton(base).requisOk, false);
    assert.equal(verifierPreparationJeton({ ...base, ips: "10.0.0.12" }).requisOk, true);
    assert.equal(verifierPreparationJeton({ ...base, hebergement: "externe" }).requisOk, true);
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

  it("en anglais, les libelles des droits, profils et validations passent en anglais", () => {
    definirLangue("en");
    assert.equal(libelleDroits(["referentiels_lecture"]), "Read reference lists");
    assert.equal(libelleDroit("users_ecriture", undefined, "assistant"), "Write employees (subject to human approval)");
    assert.match(erreurEtapeJeton(formulaireInitialJeton(), 1), /3 to 60 characters/);
    assert.equal(verifierPreparationJeton(formulaireInitialJeton()).mot, "Incomplete");
    assert.equal(libelleReseau({ hebergement: "local", ips_autorisees: [] }), "local, any address");
  });

  it("edr_ecriture ne mentionne pas la suppression de source (exclue de /v1) en FR et en EN", () => {
    const droitEdr = CATALOGUE_DROITS.find((d) => d.cle === "edr_ecriture");
    assert.ok(droitEdr, "edr_ecriture present dans CATALOGUE_DROITS");
    assert.doesNotMatch(droitEdr.libelle, /supprimer/i);
    assert.doesNotMatch(libelleDroit("edr_ecriture", undefined, "outil"), /supprimer/i);
    definirLangue("en");
    assert.doesNotMatch(libelleDroit("edr_ecriture", undefined, "outil"), /delete/i);
  });

  it("materiel_duplication est un droit assistant IT seulement et reste decoche dans le profil Assistant parc", () => {
    const droitDup = CATALOGUE_DROITS.find((d) => d.cle === "materiel_duplication");
    assert.ok(droitDup, "materiel_duplication present dans CATALOGUE_DROITS");
    assert.equal(droitDup.domaine, "materiel");
    assert.equal(droitDup.outilPermis, false);
    assert.deepEqual(droitDup.rolesAssistant, ["informatique"]);
    assert.equal(PROFILS_JETON.parc.droits.includes("materiel_duplication"), false);
    assert.equal(DROITS_PAR_DEFAUT.includes("materiel_duplication"), false);
  });
});
