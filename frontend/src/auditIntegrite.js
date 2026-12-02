/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google).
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

import { compter, pluriel } from "./format.js";

const MOTIFS_RUPTURE = {
  empreinte_invalide: "empreinte non conforme (ligne modifiée)",
  lien_rompu: "lien rompu avec l'entrée précédente",
  sequence_rompue: "séquence interrompue (suppression ou insertion détectée)",
  ligne_non_chainee: "entrée non chaînée insérée après le démarrage",
  colonnes_incompletes: "données de chaînage incomplètes",
  ancre_alteree: "ancre de purge altérée",
  journal_vide_apres_ancre: "journal vidé après une ancre de purge",
};

/**
 * Resume l'etat d'integrite renvoye par GET /audit/integrite pour le bandeau de l'ecran Journal.
 * Ne manipule aucune donnee personnelle (compteurs, etat global et identifiant technique seulement).
 */
export function resumeIntegrite(rapport) {
  if (!rapport) return null;
  const siem = rapport.siem;
  let siemTexte = "";
  if (siem && siem.actif) {
    const proto = (siem.protocole || "").toUpperCase();
    const incidents = [];
    if (siem.echecs > 0) incidents.push(compter(siem.echecs, "échec"));
    if (siem.abandonnes > 0) incidents.push(compter(siem.abandonnes, "abandon"));
    siemTexte = incidents.length > 0
      ? `Export SIEM actif (${proto}, ${incidents.join(", ")})`
      : `Export SIEM actif (${proto})`;
  }

  if (rapport.statut === "rupture") {
    const motif = MOTIFS_RUPTURE[rapport.motif_rupture] || "anomalie d'intégrité";
    const cible = rapport.premiere_rupture_id != null
      ? `Première rupture détectée à l'entrée #${rapport.premiere_rupture_id} (${motif}).`
      : `Rupture détectée (${motif}).`;
    return { ton: "danger", libelle: "Rupture détectée", detail: cible, alerte: true, siemTexte };
  }

  if (rapport.statut === "non_chaine") {
    const detail = rapport.total > 0
      ? `${compter(rapport.total, "entrée")} ${pluriel(rapport.total, "antérieure")} au démarrage du chaînage.`
      : "Aucune entrée chaînée pour le moment.";
    return { ton: "neutre", libelle: "Non chaîné", detail, alerte: false, siemTexte };
  }

  const parties = [`${compter(rapport.chainees, "entrée")} ${pluriel(rapport.chainees, "vérifiée")}`];
  if (rapport.non_chainees_avant > 0) {
    parties.push(`${rapport.non_chainees_avant} ${pluriel(rapport.non_chainees_avant, "antérieure")} au démarrage du chaînage`);
  }
  if (rapport.ancres_purge > 0) {
    parties.push(`${compter(rapport.ancres_purge, "ancre")} de purge`);
  }
  return { ton: "ok", libelle: "Chaîne intègre", detail: `${parties.join(", ")}.`, alerte: false, siemTexte };
}
