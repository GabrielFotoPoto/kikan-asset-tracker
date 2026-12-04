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

// Ligne « Chaine de certification » de l'ecran Etat du scellement, a partir du champ `chaine` de GET /parametres/etat.
// Une chaine invalide est ignoree par le serveur (PDF scelles avec le certificat seul) : elle est signalee comme une alerte.

export function ligneChaine(chaine) {
  if (!chaine) return null;
  if (chaine.etat === "absente") return { texte: "absente", alerte: false };
  if (chaine.etat === "valide") {
    const n = Number(chaine.certificats) || 0;
    return { texte: `présente (${n} certificat${n > 1 ? "s" : ""})`, alerte: false };
  }
  return { etiquette: "invalide", texte: chaine.message || "motif non précisé", alerte: true };
}

// Ligne « Horloge du serveur » : champ `horloge` de GET /parametres/etat (controle SNTP, lecture seule). Une derive ou un
// echec de mesure est une alerte, jamais un blocage ; ce controle ne remplace pas un horodatage opposable (RFC 3161).
export function ligneHorloge(horloge) {
  if (!horloge) return null;
  const mesure = horloge.mesure_le ? ` - mesuré le ${horloge.mesure_le.replace("T", " ").slice(0, 16)} UTC` : "";
  const serveurs = (horloge.serveurs || []).map((s) => `${s.hote} : ${s.erreur || `${s.ecart_ms} ms`}`);
  switch (horloge.statut) {
    case "desactive":
      return { texte: "non surveillée (aucun serveur de temps indiqué)", alerte: false, serveurs };
    case "en_attente":
      return { texte: "première mesure en cours", alerte: false, serveurs };
    case "ok":
      return { texte: `écart de ${horloge.ecart_ms} ms, sous le seuil de ${horloge.seuil_ms} ms${mesure}`, alerte: false, serveurs };
    case "derive":
      return { etiquette: "dérive", texte: `écart de ${horloge.ecart_ms} ms, au-dessus du seuil de ${horloge.seuil_ms} ms${mesure}`, alerte: true, serveurs };
    case "injoignable":
      return { etiquette: "injoignable", texte: `aucun serveur de temps n'a répondu valablement${mesure}`, alerte: true, serveurs };
    default:
      return { etiquette: "inconnu", texte: "état de l'horloge non reconnu", alerte: true, serveurs };
  }
}

// Ligne « Horodatage RFC 3161 » : champ `horodatage` de GET /parametres/etat. Facultatif et desactive par defaut ; en cas de
// repli (autorite injoignable ou reponse invalide), les PDF sont scelles SANS horodatage, ce qui est signale comme une alerte.
export function ligneHorodatage(horodatage) {
  if (!horodatage) return null;
  const date = horodatage.derniere_tentative ? ` (dernière tentative le ${horodatage.derniere_tentative.replace("T", " ").slice(0, 16)} UTC)` : "";
  const n = Number(horodatage.scelles_sans_horodatage) || 0;
  const sans = n > 0 ? ` - ${n} PDF scellé${n > 1 ? "s" : ""} sans horodatage depuis le démarrage` : "";
  switch (horodatage.statut) {
    case "desactive":
      return { texte: "désactivé (aucune autorité d'horodatage configurée)", alerte: false };
    case "non_verifie":
      return { texte: "configuré, pas encore utilisé", alerte: false };
    case "ok":
      return { texte: `actif${date}${sans} - sans ancres de confiance (KIKAN_TSA_CA_BUNDLE) la chaîne n'est pas vérifiée`, alerte: false };
    case "repli":
      return { etiquette: "repli", texte: `PDF scellés sans horodatage : ${horodatage.motif || "motif non précisé"}${date}${sans}`, alerte: true };
    case "invalide":
      return { etiquette: "adresse invalide", texte: `${horodatage.motif || "adresse de l'autorité invalide"} - PDF scellés sans horodatage${sans}`, alerte: true };
    default:
      return { etiquette: "inconnu", texte: "état de l'horodatage non reconnu", alerte: true };
  }
}
