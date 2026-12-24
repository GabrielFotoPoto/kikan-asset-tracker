/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (MiniMax AI).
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

// Ecran « Evenements sortants » du parametrage (lot P16b) : logique d'affichage pure, testee ici. L'ecran est en lecture
// seule : il ne montre que l'etat renvoye par GET /webhooks/etat, jamais l'adresse complete ni le secret.
import { afterEach, test } from "node:test";
import assert from "node:assert/strict";
import { LANGUE_DEFAUT, definirLangue } from "./i18n.js";
import {
  MESSAGE_ECHEC_DESTINATAIRE, etatWebhooks, hoteLisible, instantLisible, libellesEvenements, messageErreurTest,
  peutTester, motifLisible, resultatTestLisible,
} from "./evenementsSortants.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

test("etats : libelle et ton, un code inconnu reste lisible", () => {
  assert.deepEqual(etatWebhooks("normal"), { libelle: "Normal", ton: "ok" });
  assert.deepEqual(etatWebhooks("desactive"), { libelle: "Désactivé", ton: "neutre" });
  assert.deepEqual(etatWebhooks("en_echec"), { libelle: "En échec", ton: "danger" });
  assert.deepEqual(etatWebhooks("configuration_refusee"), { libelle: "Configuration refusée", ton: "danger" });
  assert.deepEqual(etatWebhooks("zz-inconnu"), { libelle: "État inconnu", ton: "neutre" });
  assert.deepEqual(etatWebhooks(undefined), { libelle: "État inconnu", ton: "neutre" });
});

test("destinataire : nom d'hote seul, jamais une adresse", () => {
  assert.equal(hoteLisible("n8n.exemple.local"), "n8n.exemple.local");
  assert.equal(hoteLisible("n8n"), "n8n");
  for (const adresse of [
    "https://n8n.exemple.local/chemin-secret",
    "n8n.exemple.local:5678",
    "n8n.exemple.local/chemin-secret",
    "admin@n8n.exemple.local",
    "http://n8n.exemple.local",
    "192.0.2.10:5678",
    "N8N.Exemple.LOCAL",
    "",
    null,
    undefined,
  ]) assert.equal(hoteLisible(adresse), null, String(adresse));
});

test("evenements envoyes : libelles dans l'ordre de la maquette, type inconnu ecarte", () => {
  assert.deepEqual(
    libellesEvenements(["depart.cloture", "depart.declare", "remise.signee", "restitution.signee"]),
    ["Remise signée", "Restitution signée", "Départ déclaré", "Départ clôturé"],
  );
  assert.deepEqual(libellesEvenements(["remise.signee"]), ["Remise signée"]);
  assert.deepEqual(
    libellesEvenements(["ticket.clos", "ticket.cree", "ticket.statut_modifie"]),
    ["Ticket créé", "Statut de ticket modifié", "Ticket clos"],
  );
  assert.deepEqual(libellesEvenements([]), []);
  assert.deepEqual(libellesEvenements(["zz.inconnu"]), []);
  assert.deepEqual(libellesEvenements(null), []);
});

test("instant : date et heure lisibles, absent ou invalide = Aucun", () => {
  assert.match(instantLisible("2026-12-04T09:15:36Z"), /^\d{2}\/\d{2}\/\d{4} à \d{2}:\d{2}$/);
  assert.equal(instantLisible(null), "Aucun");
  assert.equal(instantLisible(""), "Aucun");
  assert.equal(instantLisible("pas-une-date"), "Aucun");
  assert.equal(instantLisible(null, "-"), "-");
});

test("motifs d'echec en francais, sans detail technique", () => {
  assert.equal(motifLisible("timeout"), "délai dépassé");
  assert.equal(motifLisible("delai_attente"), "délai dépassé");
  assert.equal(motifLisible("reseau"), "erreur réseau");
  assert.equal(motifLisible("refus_reseau"), "hôte refusé par la politique réseau");
  assert.equal(motifLisible("redirection"), "redirection refusée");
  assert.equal(motifLisible("http_4xx"), "réponse 4xx du destinataire");
  assert.equal(motifLisible("http_503"), "réponse 503 du destinataire");
  assert.equal(motifLisible("certificat_refuse"), "certificat refusé");
  assert.equal(motifLisible("reponse_trop_grande"), "réponse trop volumineuse");
  assert.equal(motifLisible("zz-inconnu"), "erreur inconnue");
  assert.equal(motifLisible(null), "erreur inconnue");
});

test("resultat de l'envoi de test", () => {
  assert.equal(resultatTestLisible({ resultat: "ok", code_http: 200, duree_ms: 123 }), "Reçu (code 200, 123 ms)");
  assert.equal(resultatTestLisible({ resultat: "ok", code_http: 204, duree_ms: null }), "Reçu (code 204)");
  assert.equal(resultatTestLisible({ resultat: "echec", code_http: null, motif: "timeout" }), "Echec : délai dépassé");
  assert.equal(resultatTestLisible({ resultat: "echec", code_http: 503, motif: "http_503" }), "Echec : réponse 503 du destinataire");
  assert.equal(resultatTestLisible({}), "Echec : erreur inconnue");
});

test("refus du serveur a l'envoi de test : un message par code, jamais le detail technique", () => {
  assert.equal(messageErreurTest(429), "Un test par minute au plus");
  assert.equal(messageErreurTest(409), "Envoi des événements désactivé");
  assert.equal(messageErreurTest(503), "File d'envoi pleine : réessayez plus tard");
  assert.equal(messageErreurTest(500), "Envoi impossible : réessayez plus tard");
  assert.equal(messageErreurTest(undefined), "Envoi impossible : réessayez plus tard");
});

test("bouton de test : actif seulement quand l'envoi peut partir", () => {
  assert.equal(peutTester("normal"), true);
  assert.equal(peutTester("en_echec"), true);
  assert.equal(peutTester("desactive"), false);
  assert.equal(peutTester("configuration_refusee"), false);
  assert.equal(peutTester(undefined), false);
});

test("message de l'etat en echec : reprise puis abandon", () => {
  assert.match(MESSAGE_ECHEC_DESTINATAIRE, /ne répond pas/);
  assert.match(MESSAGE_ECHEC_DESTINATAIRE, /abandonnés/);
});

test("en anglais, etats, evenements et motifs des webhooks passent en anglais", () => {
  definirLangue("en");
  assert.deepEqual(etatWebhooks("en_echec"), { libelle: "Failing", ton: "danger" });
  assert.deepEqual(libellesEvenements(["remise.signee"]), ["Handover signed"]);
  assert.equal(instantLisible(null), "None");
  assert.equal(motifLisible("timeout"), "timed out");
  assert.equal(resultatTestLisible({ resultat: "ok", code_http: 200, duree_ms: 50 }), "Received (code 200, 50 ms)");
});
