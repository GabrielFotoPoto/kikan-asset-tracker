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
import { t } from "./i18n.js";

// Etat de l'envoi : libelle et ton du badge (pastille + texte, jamais la couleur seule).
const ETATS = {
  desactive: ["jetons.webhooks.etat_desactive", "neutre"],
  normal: ["jetons.webhooks.etat_normal", "ok"],
  en_echec: ["jetons.webhooks.etat_en_echec", "danger"],
  configuration_refusee: ["jetons.webhooks.etat_config_refusee", "danger"],
};

export function etatWebhooks(code) {
  const connu = ETATS[code];
  return connu ? { libelle: t(connu[0]), ton: connu[1] } : { libelle: t("jetons.webhooks.etat_inconnu"), ton: "neutre" };
}

// Types d'evenements de la version 1, dans l'ordre de la maquette ; un type inconnu n'est pas affiche.
const LIBELLES_EVENEMENTS = [
  ["remise.signee", "jetons.webhooks.evt_remise_signee"],
  ["restitution.signee", "jetons.webhooks.evt_restitution_signee"],
  ["depart.declare", "jetons.webhooks.evt_depart_declare"],
  ["depart.cloture", "jetons.webhooks.evt_depart_cloture"],
  ["ticket.cree", "jetons.webhooks.evt_ticket_cree"],
  ["ticket.statut_modifie", "jetons.webhooks.evt_ticket_statut_modifie"],
  ["ticket.clos", "jetons.webhooks.evt_ticket_clos"],
];

export function libellesEvenements(types) {
  const presents = new Set(Array.isArray(types) ? types : []);
  return LIBELLES_EVENEMENTS.filter(([code]) => presents.has(code)).map(([, cle]) => t(cle));
}

// Nom d'hote seul (minuscules, sans port, sans chemin, sans identifiant) ; null pour tout ce qui ressemble a une adresse.
const EXPRESSION_HOTE = /^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$/;

export function hoteLisible(hote) {
  return typeof hote === "string" && EXPRESSION_HOTE.test(hote) ? hote : null;
}

const EXPRESSION_INSTANT = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:?\d{2})$/;

// Instant ISO en « JJ/MM/AAAA à HH:MM » ; vide pour une valeur absente ou illisible.
export function instantLisible(iso, vide) {
  const repli = vide !== undefined ? vide : t("jetons.webhooks.instant_aucun");
  return typeof iso === "string" && EXPRESSION_INSTANT.test(iso)
    ? formaterDateHeure(iso, repli).replace(" ", t("jetons.webhooks.instant_a"))
    : repli;
}

// Motifs d'echec du module d'envoi, sans detail technique.
const MOTIFS = {
  timeout: "jetons.webhooks.motif_timeout",
  delai_attente: "jetons.webhooks.motif_timeout",
  reseau: "jetons.webhooks.motif_reseau",
  refus_reseau: "jetons.webhooks.motif_refus_reseau",
  redirection: "jetons.webhooks.motif_redirection",
  http_4xx: "jetons.webhooks.motif_http_4xx",
  certificat_refuse: "jetons.webhooks.motif_certificat_refuse",
  reponse_trop_grande: "jetons.webhooks.motif_reponse_trop_grande",
};

export function motifLisible(code) {
  if (typeof code !== "string") return t("jetons.webhooks.motif_inconnu");
  const http = /^http_(\d{3})$/.exec(code);
  if (http) return t("jetons.webhooks.motif_http", { code: http[1] });
  return MOTIFS[code] ? t(MOTIFS[code]) : t("jetons.webhooks.motif_inconnu");
}

// Resultat de POST /webhooks/test : « Recu (code 200, 123 ms) » ou « Echec : <motif> ».
export function resultatTestLisible(reponse) {
  const r = reponse || {};
  if (r.resultat === "ok" && Number.isInteger(r.code_http)) {
    return Number.isInteger(r.duree_ms)
      ? t("jetons.webhooks.test_recu_duree", { code: r.code_http, duree: r.duree_ms })
      : t("jetons.webhooks.test_recu", { code: r.code_http });
  }
  return t("jetons.webhooks.test_echec", { motif: motifLisible(r.motif) });
}

// Refus du serveur a l'envoi de test : un message par code, jamais le detail de la reponse.
export function messageErreurTest(status) {
  if (status === 429) return t("jetons.webhooks.err_429");
  if (status === 409) return t("jetons.webhooks.err_409");
  if (status === 503) return t("jetons.webhooks.err_503");
  return t("jetons.webhooks.err_defaut");
}

// Le bouton de test n'est actif que si l'envoi peut partir (ni desactive, ni configuration refusee).
export const peutTester = (etat) => etat === "normal" || etat === "en_echec";

export const messageEchecDestinataire = () => t("jetons.webhooks.msg_echec_destinataire");
export const MESSAGE_ECHEC_DESTINATAIRE = messageEchecDestinataire();
