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
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  DUREE_DELEGATION_MIN,
  limiteeParLaSession,
  messageFin,
  partRestante,
  seuilFranchi,
  seuilProcheSecondes,
  seuilsAnnonceSecondes,
} from "./delegation.js";
import {
  DEFAUTS_DUREES_JETONS_ASSISTANT,
  construirePayloadDurees,
  normaliserDureesJetonsAssistant,
  validerDureesJetonsAssistant,
} from "./dureesJetonsAssistant.js";
import { definirLangue, t } from "./i18n.js";
import {
  aideAssistant,
  dureesProposees,
  erreurEtapeJeton,
  formulaireInitialJeton,
  joursValides,
  simulerActionJeton,
  verifierPreparationJeton,
} from "./jetons.js";

const ici = dirname(fileURLToPath(import.meta.url));
const srcParametresJetons = readFileSync(join(ici, "pages/ParametresJetons.jsx"), "utf-8");

test("validation client durees jetons et assistant : valeurs valides", () => {
  definirLangue("fr");
  const res = validerDureesJetonsAssistant(DEFAUTS_DUREES_JETONS_ASSISTANT);
  assert.equal(res.valide, true);
  assert.deepEqual(res.erreurs, {});
  assert.deepEqual(construirePayloadDurees(DEFAUTS_DUREES_JETONS_ASSISTANT), DEFAUTS_DUREES_JETONS_ASSISTANT);
});

test("validation client : champ vide, non entier, hors bornes et A6 > A5", () => {
  definirLangue("fr");
  const res = validerDureesJetonsAssistant({
    confirmation_validite_min: "",
    delegation_duree_max_min: "12.5",
    delegation_fin_visible_min: "99",
    conservation_technique_heures: "0",
    jeton_duree_max_jours: "90",
    jeton_duree_defaut_jours: "120",
  });
  assert.equal(res.valide, false);
  assert.ok(res.erreurs.confirmation_validite_min);
  assert.ok(res.erreurs.delegation_duree_max_min);
  assert.ok(res.erreurs.delegation_fin_visible_min);
  assert.ok(res.erreurs.conservation_technique_heures);
  assert.ok(res.erreurs.jeton_duree_defaut_jours);
  assert.equal(res.erreurs.jeton_duree_max_jours, undefined);
});

test("delegation.js : seuils adaptes quand la delegation dure 5 minutes", () => {
  assert.deepEqual(seuilsAnnonceSecondes(DUREE_DELEGATION_MIN), [600, 300, 60]);
  assert.deepEqual(seuilsAnnonceSecondes(5), [60]);
  assert.equal(seuilFranchi(650, 590, 5), null);
  assert.equal(seuilFranchi(310, 290, 5), null);
  assert.equal(seuilFranchi(65, 55, 5), 1);
  assert.equal(seuilProcheSecondes(30), 300);
  assert.equal(seuilProcheSecondes(5), 60);
  assert.equal(partRestante(150, 5), 50);
  const maintenant = Date.UTC(2026, 5, 1, 10, 0, 0);
  const finCourte = new Date(maintenant + 120 * 1000).toISOString();
  const finPleine = new Date(maintenant + 290 * 1000).toISOString();
  assert.equal(limiteeParLaSession(finCourte, maintenant, 5), true);
  assert.equal(limiteeParLaSession(finPleine, maintenant, 5), false);
});

test("jetons.js : durees proposees, validation et textes suivent A1/A2/A5/A6", () => {
  definirLangue("fr");
  const durees = {
    confirmation_validite_min: 12,
    delegation_duree_max_min: 45,
    jeton_duree_max_jours: 90,
    jeton_duree_defaut_jours: 30,
  };
  const init = formulaireInitialJeton(durees);
  assert.equal(init.jours, 30);
  assert.equal(joursValides(90, 90), true);
  assert.equal(joursValides(180, 90), false);
  const props = dureesProposees(durees);
  assert.equal(props.some((p) => p.jours === 365), false);
  assert.ok(props.some((p) => p.jours === 30));
  assert.ok(props.some((p) => p.jours === 90));
  const err = erreurEtapeJeton({ ...init, jours: 180 }, 5, durees);
  assert.match(err, /90/);
  assert.doesNotMatch(err, /365/);
  const aide = aideAssistant(durees);
  assert.match(aide, /12/);
  assert.match(aide, /45/);
  const verif = verifierPreparationJeton({ ...init, jours: 60 }, durees);
  const itemDuree = verif.items.find((i) => i.id === "duree");
  assert.equal(itemDuree.ok, false);
  assert.match(itemDuree.libelle, /30/);
  assert.match(itemDuree.libelle, /90/);
  const sim = simulerActionJeton({ ...init, usage: "assistant", roles: ["rh"], droits: ["users_ecriture"] }, "permis", durees);
  assert.match(sim.message, /12/);
  assert.match(sim.message, /45/);

  definirLangue("en");
  const aideEn = aideAssistant(durees);
  assert.match(aideEn, /12/);
  assert.match(aideEn, /45/);
  assert.doesNotMatch(aideEn, /not configurable/i);
  const errEn = erreurEtapeJeton({ ...init, jours: 180 }, 5, durees);
  assert.match(errEn, /90/);
  assert.doesNotMatch(errEn, /365/);
  definirLangue("fr");
});

test("ParametresJetons : echec de GET /parametres/durees-jetons-assistant bloque l'enregistrement sans afficher les defauts", () => {
  assert.doesNotMatch(
    srcParametresJetons,
    /api\.get\("\/parametres\/durees-jetons-assistant"\)\.catch\(\(\) => DEFAUTS_DUREES_JETONS_ASSISTANT\)/,
    "ne jamais masquer un echec de chargement par les valeurs par defaut",
  );
  assert.match(srcParametresJetons, /const \[dureesChargees, setDureesChargees\] = useState\(false\)/);
  assert.match(srcParametresJetons, /const \[erreurChargementDurees, setErreurChargementDurees\] = useState\(null\)/);
  assert.match(srcParametresJetons, /if \(!dureesChargees\) return;/);
  assert.match(srcParametresJetons, /disabled=\{!dureesChargees \|\| sauveDurees \|\| !dureesModifiees\}/);
});

test("ParametresJetons : un rechargement apres action sur un jeton conserve les durees saisies non enregistrees", () => {
  assert.match(srcParametresJetons, /const saisieDurees = useRef\(\{\}\)/);
  assert.match(srcParametresJetons, /setBrouillonDurees\(\{ \.\.\.norm, \.\.\.saisieDurees\.current \}\)/);
  assert.match(srcParametresJetons, /saisieDurees\.current = \{\};/);
});

function instancierChargementParametresJetons(apiGet, saisieInitiale = {}) {
  const debut = srcParametresJetons.indexOf("  const chargerDurees = async () => {");
  const fin = srcParametresJetons.indexOf("  useEffect(() => {", debut);
  assert.ok(debut !== -1 && fin !== -1, "bloc chargerDurees/load introuvable dans ParametresJetons.jsx");
  const bloc = srcParametresJetons.slice(debut, fin);
  const etat = {
    tokens: [],
    entites: [],
    durees: DEFAUTS_DUREES_JETONS_ASSISTANT,
    brouillonDurees: DEFAUTS_DUREES_JETONS_ASSISTANT,
    dureesChargees: false,
    erreurChargementDurees: null,
    erreursDurees: {},
    err: null,
    saisieDurees: { current: { ...saisieInitiale } },
    dureesChargeesRef: { current: false },
  };
  const fabrique = new Function(
    "api",
    "errorText",
    "normaliserDureesJetonsAssistant",
    "setTokens",
    "setEntites",
    "setDurees",
    "setBrouillonDurees",
    "setDureesChargees",
    "setErreurChargementDurees",
    "setErreursDurees",
    "setErr",
    "saisieDurees",
    "dureesChargeesRef",
    `${bloc}\nreturn { chargerDurees, load };`,
  );
  const fns = fabrique(
    { get: apiGet },
    (ex) => (ex instanceof Error ? ex.message : String(ex)),
    normaliserDureesJetonsAssistant,
    (v) => { etat.tokens = v; },
    (v) => { etat.entites = v; },
    (v) => { etat.durees = v; },
    (v) => { etat.brouillonDurees = v; },
    (v) => { etat.dureesChargees = v; },
    (v) => { etat.erreurChargementDurees = v; },
    (v) => { etat.erreursDurees = v; },
    (v) => { etat.err = v; },
    etat.saisieDurees,
    etat.dureesChargeesRef,
  );
  return { ...fns, etat };
}

test("ParametresJetons : echec de /integrations/tokens ne bloque pas chargerDurees et conserve la saisie en cours", async () => {
  const dureesServeur = { ...DEFAUTS_DUREES_JETONS_ASSISTANT, confirmation_validite_min: 15, jeton_duree_max_jours: 120 };
  const appels = [];
  const { load, etat } = instancierChargementParametresJetons(async (url) => {
    appels.push(url);
    if (url === "/integrations/tokens") throw new Error("erreur tokens");
    if (url === "/entites") return [{ id: 1, nom: "Siege" }];
    if (url === "/parametres/durees-jetons-assistant") return dureesServeur;
    throw new Error(`url inattendue: ${url}`);
  }, { confirmation_validite_min: "25" });

  await assert.rejects(() => load(), /erreur tokens/);
  assert.ok(appels.includes("/parametres/durees-jetons-assistant"), "chargerDurees doit etre lance en parallele");
  assert.equal(etat.dureesChargees, true, "les durees ne doivent pas rester bloquees sur Chargement");
  assert.equal(etat.erreurChargementDurees, null);
  assert.equal(etat.durees.confirmation_validite_min, 15);
  assert.equal(etat.durees.jeton_duree_max_jours, 120);
  assert.equal(etat.brouillonDurees.confirmation_validite_min, "25", "la saisie en cours doit rester protegee");
  assert.equal(etat.brouillonDurees.jeton_duree_max_jours, 120);
});

test("ParametresJetons : echec de /entites ne bloque pas chargerDurees", async () => {
  const dureesServeur = { ...DEFAUTS_DUREES_JETONS_ASSISTANT, delegation_duree_max_min: 45 };
  const { load, etat } = instancierChargementParametresJetons(async (url) => {
    if (url === "/integrations/tokens") return [];
    if (url === "/entites") throw new Error("erreur entites");
    if (url === "/parametres/durees-jetons-assistant") return dureesServeur;
    throw new Error(`url inattendue: ${url}`);
  });

  await assert.rejects(() => load(), /erreur entites/);
  assert.equal(etat.dureesChargees, true, "les durees doivent se charger meme si /entites echoue");
  assert.equal(etat.erreurChargementDurees, null);
  assert.equal(etat.durees.delegation_duree_max_min, 45);
});

test("ParametresJetons : espacement des champs via k-grille-form", () => {
  assert.doesNotMatch(srcParametresJetons, /k-grille-champs/);
  assert.match(srcParametresJetons, /className="k-grille-form"/);
});

test("accords au singulier (1 minute / 1 jour / 1 day) et fin de delegation sans nombre", () => {
  definirLangue("fr");
  const d1 = {
    confirmation_validite_min: 1,
    delegation_duree_max_min: 5,
    jeton_duree_max_jours: 1,
    jeton_duree_defaut_jours: 1,
  };
  assert.doesNotMatch(aideAssistant(d1), /\b1 minutes\b/);
  assert.match(aideAssistant(d1), /\b1 minute\b/);
  const init1 = formulaireInitialJeton(d1);
  const sim1 = simulerActionJeton({ ...init1, usage: "assistant", roles: ["rh"], droits: ["users_ecriture"] }, "permis", d1);
  assert.doesNotMatch(sim1.message, /\b1 minutes\b/);
  assert.match(sim1.message, /\b1 minute\b/);
  const verif1 = verifierPreparationJeton(init1, d1);
  const itemDureeFr = verif1.items.find((i) => i.id === "duree");
  assert.doesNotMatch(itemDureeFr.libelle, /\b1 jours\b/);
  assert.match(itemDureeFr.libelle, /\b1 jour\b/);
  const props1 = dureesProposees(d1);
  for (const p of props1) {
    assert.doesNotMatch(p.titre, /\b1 jours\b/);
    assert.doesNotMatch(p.aide, /\b1 jours\b/);
  }
  assert.doesNotMatch(erreurEtapeJeton({ ...init1, jours: 2 }, 5, d1), /\b1 jours\b/);
  const valCoherenceFr = validerDureesJetonsAssistant({
    ...DEFAUTS_DUREES_JETONS_ASSISTANT,
    jeton_duree_max_jours: 1,
    jeton_duree_defaut_jours: 2,
  });
  assert.doesNotMatch(valCoherenceFr.erreurs.jeton_duree_defaut_jours, /\b1 jours\b/);
  assert.match(valCoherenceFr.erreurs.jeton_duree_defaut_jours, /\b1 jour\b/);
  const finFr = messageFin({ genre: "expiree", nom: "Assistant" }, 30);
  assert.doesNotMatch(finFr.texte, /30/);
  assert.match(finFr.texte, /Le temps prévu est écoulé/);

  definirLangue("en");
  assert.doesNotMatch(aideAssistant(d1), /\b1 minutes\b/);
  assert.match(aideAssistant(d1), /\b1 minute\b/);
  const sim1En = simulerActionJeton({ ...init1, usage: "assistant", roles: ["rh"], droits: ["users_ecriture"] }, "permis", d1);
  assert.doesNotMatch(sim1En.message, /\b1 minutes\b/);
  assert.match(sim1En.message, /\b1 minute\b/);
  const verif1En = verifierPreparationJeton(init1, d1);
  const itemDureeEn = verif1En.items.find((i) => i.id === "duree");
  assert.doesNotMatch(itemDureeEn.libelle, /\b1 days\b/);
  assert.match(itemDureeEn.libelle, /\b1 day\b/);
  const props1En = dureesProposees(d1);
  for (const p of props1En) {
    assert.doesNotMatch(p.titre, /\b1 days\b/);
    assert.doesNotMatch(p.aide, /\b1 days\b/);
  }
  assert.doesNotMatch(erreurEtapeJeton({ ...init1, jours: 2 }, 5, d1), /\b1 days\b/);
  const valCoherenceEn = validerDureesJetonsAssistant({
    ...DEFAUTS_DUREES_JETONS_ASSISTANT,
    jeton_duree_max_jours: 1,
    jeton_duree_defaut_jours: 2,
  });
  assert.doesNotMatch(valCoherenceEn.erreurs.jeton_duree_defaut_jours, /\b1 days\b/);
  assert.match(valCoherenceEn.erreurs.jeton_duree_defaut_jours, /\b1 day\b/);
  const finEn = messageFin({ genre: "expiree", nom: "Assistant" }, 30);
  assert.doesNotMatch(finEn.texte, /30/);
  definirLangue("fr");
});
