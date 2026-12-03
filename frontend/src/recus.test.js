/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Mistral, Mistral AI).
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
import test from "node:test";
import { readFileSync } from "node:fs";
import { resumeIntegrite } from "./auditIntegrite.js";
import {
  LONGUEUR_EMPREINTE, empreinteCourte, etatChaine, phraseChaine, recusDepuis, resultatRecu, typeDemande,
} from "./recus.js";

const ligne = (extra = {}) => ({ id: 1, ts: "2026-12-02T14:21:00", actor: "api:Assistant parc", action: "api_fiche_materiel_lue", ...extra });

test("typeDemande : le cycle de confirmation, les simulations, les refus, les lectures, le reste en ecriture", () => {
  assert.equal(typeDemande(ligne({ action: "confirmation_creee" })), "Demande préparée");
  assert.equal(typeDemande(ligne({ action: "confirmation_validee" })), "Demande confirmée");
  assert.equal(typeDemande(ligne({ action: "confirmation_signalee" })), "Demande signalée");
  assert.equal(typeDemande(ligne({ action: "api_user_simulation" })), "Simulation");
  assert.equal(typeDemande(ligne({ action: "jeton_api_adresse_refusee" })), "Accès refusé");
  assert.equal(typeDemande(ligne({ action: "api_fiche_materiel_lue" })), "Lecture");
  assert.equal(typeDemande(ligne({ action: "api_entites_lues" })), "Lecture");
  assert.equal(typeDemande(ligne({ action: "api_depart" })), "Écriture");
  assert.equal(typeDemande(undefined), "Écriture");
});

test("resultatRecu : chaque etat est dit avec ses mots, jamais devine", () => {
  assert.deepEqual(resultatRecu(ligne({ status: 200 })), { libelle: "Exécuté", ton: "ok" });
  assert.deepEqual(resultatRecu(ligne({ status: 201 })), { libelle: "Créé", ton: "ok" });
  assert.equal(resultatRecu(ligne({ status: 401 })).libelle, "Refusé (HTTP 401)");
  assert.equal(resultatRecu(ligne({ status: 403 })).ton, "danger");
  assert.deepEqual(resultatRecu(ligne({ action: "confirmation_creee", status: 201 })), { libelle: "En attente de confirmation", ton: "info" });
  assert.deepEqual(resultatRecu(ligne({ action: "confirmation_expiree" })), { libelle: "Expiré sans confirmation", ton: "attention" });
  assert.deepEqual(resultatRecu(ligne({ action: "confirmation_annulee" })), { libelle: "Annulée avant confirmation", ton: "neutre" });
  assert.deepEqual(resultatRecu(ligne({ action: "confirmation_refusee", status: 200, confirme_par: "alice" })),
    { libelle: "Refusé par alice", ton: "neutre" });
  assert.deepEqual(resultatRecu(ligne({ action: "confirmation_signalee", status: 200, confirme_par: "bob" })),
    { libelle: "Signalé par bob", ton: "danger" });
  assert.deepEqual(resultatRecu(ligne({ action: "confirmation_validee", status: 200, confirme_par: "alice" })),
    { libelle: "Confirmé par alice, exécuté", ton: "ok" });
  // Une simulation ne dit jamais « exécuté » : rien n'a été écrit.
  assert.deepEqual(resultatRecu(ligne({ action: "api_user_simulation", status: 200 })), { libelle: "Simulé, rien écrit", ton: "info" });
  assert.deepEqual(resultatRecu(ligne({ action: "api_depart", status: 200, confirme_par: "alice" })),
    { libelle: "Confirmé par alice, exécuté", ton: "ok" });
  assert.deepEqual(resultatRecu(ligne({ status: null })), { libelle: "-", ton: "neutre" });
  assert.deepEqual(resultatRecu(ligne({ status: 500 })), { libelle: "HTTP 500", ton: "neutre" });
});

test("empreinteCourte : 8 caracteres de la valeur reelle, et un tiret quand la ligne n'est pas chainee", () => {
  assert.equal(LONGUEUR_EMPREINTE, 8);
  assert.equal(empreinteCourte("3f9a1c0d5e7b2468"), "3f9a1c0d");
  assert.equal(empreinteCourte("  3f9a1c0d  "), "3f9a1c0d");
  assert.equal(empreinteCourte(null), "-");
  assert.equal(empreinteCourte(""), "-");
  assert.equal(empreinteCourte(undefined), "-");
});

test("recusDepuis : une ligne de journal devient un recu sans donnee ajoutee", () => {
  const [recu] = recusDepuis([
    ligne({ id: 7, actor: "api:Assistant parc", action: "api_depart", target: "users/12", status: 200,
      confirme_par: "alice", chaine_empreinte: "abcdef0123456789", chaine_precedent: "0011223344556677" }),
  ]);
  assert.equal(recu.id, 7);
  assert.equal(recu.type, "Écriture");
  assert.equal(recu.libelle, "Confirmé par alice, exécuté");
  assert.equal(recu.acteur, "api:Assistant parc");
  assert.equal(recu.cible, "users/12");
  assert.equal(recu.empreinte, "abcdef01");
  assert.equal(recu.empreintePrecedente, "00112233");
  assert.equal(recu.chainee, true);
  assert.equal(recusDepuis(null).length, 0);
});

test("etatChaine : mot et icone, chaine verifiee ou rompue, jamais la couleur seule", () => {
  const ok = resumeIntegrite({ statut: "ok", total: 4, chainees: 4, non_chainees_avant: 0, ancres_purge: 0, siem: { actif: false } });
  assert.deepEqual(etatChaine(ok), { ton: "ok", icone: "ok", mot: "Chaîne vérifiée", alerte: false });

  const rompue = resumeIntegrite({ statut: "rupture", motif_rupture: "lien_rompu", premiere_rupture_id: 17,
    chainees: 3, siem: { actif: false } });
  assert.deepEqual(etatChaine(rompue), { ton: "danger", icone: "info", mot: "Chaîne rompue", alerte: true });

  const nonChaine = resumeIntegrite({ statut: "non_chaine", total: 2, chainees: 0, siem: { actif: false } });
  assert.deepEqual(etatChaine(nonChaine), { ton: "neutre", icone: "info", mot: "Chaîne non vérifiable", alerte: false });

  assert.equal(etatChaine(null), null);
});

test("phraseChaine : le detail du rapport, puis l'export SIEM quand il est actif", () => {
  const vue = resumeIntegrite({ statut: "ok", total: 4, chainees: 4, non_chainees_avant: 0, ancres_purge: 0,
    siem: { actif: true, protocole: "tls", echecs: 0, abandonnes: 0 } });
  assert.match(phraseChaine(vue), /^4 entrées vérifiées\. - Export SIEM actif \(TLS\)$/);
  assert.equal(phraseChaine(null), "");
});

test("recus.js : aucun tiret cadratin ni demi-cadratin, aucun style en ligne", () => {
  const source = readFileSync(new URL("./recus.js", import.meta.url), "utf8");
  assert.doesNotMatch(source, /[\u2013\u2014]/);
  assert.doesNotMatch(source, /\bstyle=/);
});
