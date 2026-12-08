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

// Ecran « Evenements sortants » du parametrage (lot P16b) : logique d'affichage pure de l'etat renvoye par
// GET /webhooks/etat et du resultat de POST /webhooks/test. L'ecran est en lecture seule : aucun reglage ici, et
// jamais l'adresse complete du destinataire ni le secret (le serveur ne les renvoie pas ; hoteLisible les ecarte
// au cas ou).

import { formaterDateHeure } from "./format.js";

// Etat de l'envoi : libelle et ton du badge (pastille + texte, jamais la couleur seule).
const ETATS = {
  desactive: ["Désactivé", "neutre"],
  normal: ["Normal", "ok"],
  en_echec: ["En échec", "danger"],
  configuration_refusee: ["Configuration refusée", "danger"],
};

export function etatWebhooks(code) {
  const connu = ETATS[code];
  return connu ? { libelle: connu[0], ton: connu[1] } : { libelle: "État inconnu", ton: "neutre" };
}

// Types d'evenements de la version 1, dans l'ordre de la maquette ; un type inconnu n'est pas affiche.
const LIBELLES_EVENEMENTS = [
  ["remise.signee", "Remise signée"],
  ["restitution.signee", "Restitution signée"],
  ["depart.declare", "Départ déclaré"],
  ["depart.cloture", "Départ clôturé"],
];

export function libellesEvenements(types) {
  const presents = new Set(Array.isArray(types) ? types : []);
  return LIBELLES_EVENEMENTS.filter(([code]) => presents.has(code)).map(([, libelle]) => libelle);
}

// Nom d'hote seul (minuscules, sans port, sans chemin, sans identifiant) ; null pour tout ce qui ressemble a une adresse.
const EXPRESSION_HOTE = /^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$/;

export function hoteLisible(hote) {
  return typeof hote === "string" && EXPRESSION_HOTE.test(hote) ? hote : null;
}

const EXPRESSION_INSTANT = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:?\d{2})$/;

// Instant ISO en « JJ/MM/AAAA à HH:MM » ; vide pour une valeur absente ou illisible.
export function instantLisible(iso, vide = "Aucun") {
  return typeof iso === "string" && EXPRESSION_INSTANT.test(iso) ? formaterDateHeure(iso, vide).replace(" ", " à ") : vide;
}

// Motifs d'echec du module d'envoi, en francais et sans detail technique.
const MOTIFS = {
  timeout: "délai dépassé",
  delai_attente: "délai dépassé",
  reseau: "erreur réseau",
  refus_reseau: "hôte refusé par la politique réseau",
  redirection: "redirection refusée",
  http_4xx: "réponse 4xx du destinataire",
  certificat_refuse: "certificat refusé",
  reponse_trop_grande: "réponse trop volumineuse",
};

export function motifLisible(code) {
  if (typeof code !== "string") return "erreur inconnue";
  const http = /^http_(\d{3})$/.exec(code);
  if (http) return `réponse ${http[1]} du destinataire`;
  return MOTIFS[code] || "erreur inconnue";
}

// Resultat de POST /webhooks/test : « Recu (code 200, 123 ms) » ou « Echec : <motif> ».
export function resultatTestLisible(reponse) {
  const r = reponse || {};
  if (r.resultat === "ok" && Number.isInteger(r.code_http)) {
    return Number.isInteger(r.duree_ms) ? `Reçu (code ${r.code_http}, ${r.duree_ms} ms)` : `Reçu (code ${r.code_http})`;
  }
  return `Echec : ${motifLisible(r.motif)}`;
}

// Refus du serveur a l'envoi de test : un message par code, jamais le detail de la reponse.
export function messageErreurTest(status) {
  if (status === 429) return "Un test par minute au plus";
  if (status === 409) return "Envoi des événements désactivé";
  if (status === 503) return "File d'envoi pleine : réessayez plus tard";
  return "Envoi impossible : réessayez plus tard";
}

// Le bouton de test n'est actif que si l'envoi peut partir (ni desactive, ni configuration refusee).
export const peutTester = (etat) => etat === "normal" || etat === "en_echec";

export const MESSAGE_ECHEC_DESTINATAIRE =
  "Le destinataire ne répond pas : les nouveaux événements sont repris quelques minutes puis abandonnés.";
