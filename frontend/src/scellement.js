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

import { t, tn } from "./i18n.js";

// Ligne « Cle de scellement » : champ `secret` de GET /parametres/etat. Signale un secret absent, invalide, un
// certificat d'une autre cle, ou une ancienne cle en clair (kikan-key.pem) restee dans /certs avant sauvegarde.
export function ligneSecret(secret) {
  if (!secret) return null;
  const alertes = [];
  if (secret.etat !== "present") {
    alertes.push(t(secret.etat === "absent" ? "chartes.scellement.secret_absent" : "chartes.scellement.secret_invalide"));
  } else if (secret.certificat_correspond === false) {
    alertes.push(t("chartes.scellement.secret_certificat_different"));
  }
  if (secret.etat === "present" && secret.cle_en_clair) alertes.push(t("chartes.scellement.secret_cle_en_clair"));
  if (alertes.length > 0) {
    return { etiquette: t("chartes.scellement.secret_alerte_etiquette"), texte: alertes.join(" ; "), alerte: true };
  }
  return { texte: t("chartes.scellement.secret_present"), alerte: false };
}

// Ligne « Chaine de certification » de l'ecran Etat du scellement, a partir du champ `chaine` de GET /parametres/etat.
// Une chaine invalide est ignoree par le serveur (PDF scelles avec le certificat seul) : elle est signalee comme une alerte.

export function ligneChaine(chaine) {
  if (!chaine) return null;
  if (chaine.etat === "absente") return { texte: t("chartes.scellement.chaine_absente"), alerte: false };
  if (chaine.etat === "valide") {
    const n = Number(chaine.certificats) || 0;
    return { texte: tn("chartes.scellement.chaine_presente", n), alerte: false };
  }
  return { etiquette: t("chartes.scellement.chaine_invalide"), texte: chaine.message || t("chartes.scellement.motif_non_precise"), alerte: true };
}

// Ligne « Horloge du serveur » : champ `horloge` de GET /parametres/etat (controle SNTP, lecture seule). Une derive ou un
// echec de mesure est une alerte, jamais un blocage ; ce controle ne remplace pas un horodatage opposable (RFC 3161).
export function ligneHorloge(horloge) {
  if (!horloge) return null;
  const mesure = horloge.mesure_le
    ? t("chartes.scellement.horloge_mesure", { date: horloge.mesure_le.replace("T", " ").slice(0, 16) })
    : "";
  const serveurs = (horloge.serveurs || []).map((s) => `${s.hote} : ${s.erreur || `${s.ecart_ms} ms`}`);
  switch (horloge.statut) {
    case "desactive":
      return { texte: t("chartes.scellement.horloge_desactive"), alerte: false, serveurs };
    case "en_attente":
      return { texte: t("chartes.scellement.horloge_en_attente"), alerte: false, serveurs };
    case "ok":
      return { texte: t("chartes.scellement.horloge_ok", { ecart: horloge.ecart_ms, seuil: horloge.seuil_ms, mesure }), alerte: false, serveurs };
    case "derive":
      return { etiquette: t("chartes.scellement.horloge_derive_etiquette"), texte: t("chartes.scellement.horloge_derive", { ecart: horloge.ecart_ms, seuil: horloge.seuil_ms, mesure }), alerte: true, serveurs };
    case "injoignable":
      return { etiquette: t("chartes.scellement.horloge_injoignable_etiquette"), texte: t("chartes.scellement.horloge_injoignable", { mesure }), alerte: true, serveurs };
    default:
      return { etiquette: t("chartes.scellement.inconnu_etiquette"), texte: t("chartes.scellement.horloge_inconnu"), alerte: true, serveurs };
  }
}

// Ligne « Horodatage RFC 3161 » : champ `horodatage` de GET /parametres/etat. Facultatif et desactive par defaut ; en cas de
// repli (autorite injoignable ou reponse invalide), les PDF sont scelles SANS horodatage, ce qui est signale comme une alerte.
export function ligneHorodatage(horodatage) {
  if (!horodatage) return null;
  const date = horodatage.derniere_tentative
    ? t("chartes.scellement.horodatage_date", { date: horodatage.derniere_tentative.replace("T", " ").slice(0, 16) })
    : "";
  const n = Number(horodatage.scelles_sans_horodatage) || 0;
  const sans = n > 0 ? tn("chartes.scellement.horodatage_sans", n) : "";
  switch (horodatage.statut) {
    case "desactive":
      return { texte: t("chartes.scellement.horodatage_desactive"), alerte: false };
    case "non_verifie":
      return { texte: t("chartes.scellement.horodatage_non_verifie"), alerte: false };
    case "ok":
      return { texte: t("chartes.scellement.horodatage_ok", { date, sans }), alerte: false };
    case "repli":
      return { etiquette: t("chartes.scellement.horodatage_repli_etiquette"), texte: t("chartes.scellement.horodatage_repli", { motif: horodatage.motif || t("chartes.scellement.motif_non_precise"), date, sans }), alerte: true };
    case "invalide":
      return { etiquette: t("chartes.scellement.horodatage_invalide_etiquette"), texte: t("chartes.scellement.horodatage_invalide", { motif: horodatage.motif || t("chartes.scellement.horodatage_invalide_motif_defaut"), sans }), alerte: true };
    default:
      return { etiquette: t("chartes.scellement.inconnu_etiquette"), texte: t("chartes.scellement.horodatage_inconnu"), alerte: true };
  }
}
