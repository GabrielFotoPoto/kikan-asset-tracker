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

// Tests de la logique des parcours (arrivee et depart) et du fil d'Ariane : node --test frontend/src/parcours.test.js.
import assert from "node:assert/strict";
import { test } from "node:test";
import { texteTroncatureDeparts } from "./departs.js";
import { LANGUE_DEFAUT, definirLangue, tn } from "./i18n.js";
import { fil } from "./nav.js";
import {
  ETAT_LIBELLES,
  MOTIFS_NON_RESTITUTION,
  QUI_LIBELLES,
  declencherAction,
  etapeEnRetard,
  formaterQuand,
  libelleEtatEtape,
  libelleMotif,
  peutAgir,
  resumeParcours,
  surtitreDepart,
} from "./parcours.js";
import { STATUTS_DEMANDE, messageChangementCode, resultatImport } from "./postes.js";

const etapesDepartRh = [
  { cle: "depart", titre: "Départ déclaré", etat: "fait" },
  { cle: "materiel", titre: "Matériel à récupérer", etat: "fait" },
  { cle: "restitution", titre: "Matériel récupéré", etat: "courante" },
  { cle: "acces", titre: "Accès applicatifs retires", etat: "a_venir" },
  { cle: "sorti", titre: "Salarié sorti", etat: "a_venir" },
];

test("resumeParcours : etape courante affichee avec son rang et le total", () => {
  const r = resumeParcours(etapesDepartRh, "restitution");
  assert.equal(r.termine, false);
  assert.equal(r.avecReserve, false);
  assert.equal(r.ton, "attention");
  assert.equal(r.texte, "Étape 3 sur 5 : Matériel récupéré");
});

test("resumeParcours : parcours termine sans reserve", () => {
  const r = resumeParcours(etapesDepartRh, null, []);
  assert.deepEqual(r, {
    termine: true,
    avecReserve: false,
    ton: "ok",
    texte: "Parcours terminé",
  });
});

test("resumeParcours : parcours termine avec reserve (acces restants)", () => {
  const r = resumeParcours(etapesDepartRh, null, ["1 accès à retirer"]);
  assert.equal(r.termine, true);
  assert.equal(r.avecReserve, true);
  assert.equal(r.ton, "attention");
  assert.equal(r.texte, "Parcours terminé (avec réserve : 1 accès à retirer)");
});

test("libelleEtatEtape : correspondance etat -> libelle pour lecteur d'ecran (depart et arrivee)", () => {
  assert.equal(libelleEtatEtape("fait", false), "fait");
  assert.equal(libelleEtatEtape("courante", true), "en cours");
  assert.equal(libelleEtatEtape("en_cours", true), "en cours");
  assert.equal(libelleEtatEtape("a_faire", true), "en cours");
  assert.equal(libelleEtatEtape("a_venir", false), "à venir");
  assert.equal(libelleEtatEtape("a_faire", false), "à venir");
  assert.equal(libelleEtatEtape("sans_objet", false), "sans objet");
});

test("peutAgir : respecte le booleen autorise du serveur ou deduit selon le role", () => {
  assert.equal(peutAgir({ qui: "rh_ou_informatique", autorise: false }, "lecture"), false);
  assert.equal(peutAgir({ qui: "rh_ou_informatique", autorise: true }, "rh"), true);
  assert.equal(peutAgir("informatique", "informatique"), true);
  assert.equal(peutAgir("informatique", "rh"), false);
  assert.equal(peutAgir("rh", "rh"), true);
  assert.equal(peutAgir("rh", "informatique"), true);
  assert.equal(peutAgir("rh", "lecture"), false);
});

test("MOTIFS_NON_RESTITUTION et libelleMotif : liste fermee et correspondance de libelle", () => {
  assert.equal(MOTIFS_NON_RESTITUTION.length, 5);
  const codes = MOTIFS_NON_RESTITUTION.map((m) => m.code);
  assert.deepEqual(codes, ["perte", "vol", "refus_de_restituer", "salarie_injoignable", "autre"]);
  assert.equal(libelleMotif("perte"), "Perte signalée");
  assert.equal(libelleMotif("vol"), "Vol déclaré");
  assert.equal(libelleMotif("refus_de_restituer"), "Refus de restituer");
  assert.equal(libelleMotif("autre"), "Autre motif");
  assert.equal(libelleMotif("inconnu"), "inconnu");
  assert.equal(libelleMotif(""), "");
});

test("declencherAction : appelle onAction pour action_id et ignore vers null ou vide sans naviguer", () => {
  const appels = [];
  const handlers = {
    onAction: (id) => appels.push(["action", id]),
    onNaviguer: (vers) => appels.push(["nav", vers]),
  };
  declencherAction({ etape: "sorti", vers: null, action_id: "cloturer_depart" }, handlers);
  declencherAction({ etape: "restitution", vers: "/signer/restitution/5" }, handlers);
  declencherAction({ etape: "autre", vers: null }, handlers);
  declencherAction({ etape: "autre", vers: "" }, handlers);
  assert.deepEqual(appels, [
    ["action", "cloturer_depart"],
    ["nav", "/signer/restitution/5"],
  ]);
});

test("resumeParcours : la cloture en attente n'est pas un parcours termine", () => {
  const etapes = [{ cle: "depart", titre: "Départ déclaré", etat: "fait" }, { cle: "sorti", titre: "Salarié sorti", etat: "a_venir" }];
  const attente = resumeParcours(etapes, null, [], { etape: "sorti", action_id: "cloturer_depart" });
  assert.equal(attente.termine, false);
  assert.equal(attente.texte, "Clôture du départ en attente");
  const fini = resumeParcours(etapes, null, [], null);
  assert.equal(fini.termine, true);
  assert.equal(fini.texte, "Parcours terminé");
});

test("formaterQuand : accepte une date ISO sans fuseau ou vide", () => {
  assert.equal(formaterQuand(""), "");
  assert.equal(formaterQuand(null), "");
  assert.match(formaterQuand("2026-11-04T20:00:00"), /^\d{2}\/\d{2}\/2026 \d{2}:\d{2}$/);
});

test("fil d'Ariane : /depart/:id et /arrivee/:id sont reconnus", () => {
  assert.deepEqual(fil("/depart/42"), [
    { label: "Personnes" },
    { label: "Arrivées et départs", to: "/sorties" },
    { label: "Parcours de départ" },
  ]);
  assert.deepEqual(fil("/arrivee/42"), [
    { label: "Personnes" },
    { label: "Salariés", to: "/utilisateurs" },
    { label: "Parcours d'arrivée" },
  ]);
});

// Role lecture minimise : GET /parcours/depart ne lui renvoie ni service ni date de sortie, et dit le retard sans nombre
// de jours (en_retard). L'ecran n'invente pas « Aucune date de sortie declaree » quand la cle est absente.
test("surtitre du départ : date et service seulement s'ils sont reçus", () => {
  assert.deepEqual(surtitreDepart({ date_sortie: "2026-12-15", service: "ZZ Logistique" }),
    ["Sortie prévue le 15/12/2026", "ZZ Logistique"]);
  assert.deepEqual(surtitreDepart({ date_sortie: null, service: null }), ["Aucune date de sortie déclarée"]);
  assert.deepEqual(surtitreDepart({ id: 4, nom: "ZZFictif", statut: "en_depart" }), []);
  assert.deepEqual(surtitreDepart(), []);
});

test("étape en retard : jours de retard (rh, informatique) ou drapeau seul (lecture)", () => {
  assert.equal(etapeEnRetard({ retard_jours: 3 }), true);
  assert.equal(etapeEnRetard({ en_retard: true }), true);
  assert.equal(etapeEnRetard({ detail: "2 matériels restants" }), false);
  assert.equal(etapeEnRetard(), false);
});

test("traduction anglaise (lot L8, parcours) : libelles, pluriels et modules JS", () => {
  try {
    definirLangue("en");
    assert.equal(QUI_LIBELLES.informatique, "IT");
    assert.equal(QUI_LIBELLES.rh, "HR");
    assert.equal(ETAT_LIBELLES.fait, "done");
    assert.equal(libelleMotif("vol"), "Reported stolen");
    assert.equal(resumeParcours([], null, [], null).texte, "Journey completed");
    assert.deepEqual(surtitreDepart({ date_sortie: "2026-12-15", service: "ZZ Ops" }), ["Scheduled departure on 15/12/2026", "ZZ Ops"]);
    assert.match(texteTroncatureDeparts(50, 73), /^Showing the first 50 of 73/);
    assert.match(messageChangementCode({ ancien: "A", nouveau: "B", salaries: 2 }), /2 linked employees will be updated/);
    assert.equal(STATUTS_DEMANDE.en_attente, "pending");
    assert.equal(resultatImport({ resultat: "ignore" }), "already exists, skipped");
    assert.equal(tn("parcours.sorties.compteur", 0), "0 departures");
    assert.equal(tn("parcours.sorties.compteur", 1), "1 departure");
  } finally {
    definirLangue(LANGUE_DEFAUT);
  }
});
