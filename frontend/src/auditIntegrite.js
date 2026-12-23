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

import { t, tn } from "./i18n.js";

const MOTIFS_RUPTURE = {
  empreinte_invalide: () => t("exploitation.integrite.motif_empreinte_invalide"),
  lien_rompu: () => t("exploitation.integrite.motif_lien_rompu"),
  sequence_rompue: () => t("exploitation.integrite.motif_sequence_rompue"),
  ligne_non_chainee: () => t("exploitation.integrite.motif_ligne_non_chainee"),
  colonnes_incompletes: () => t("exploitation.integrite.motif_colonnes_incompletes"),
  ancre_alteree: () => t("exploitation.integrite.motif_ancre_alteree"),
  origine_absente: () => t("exploitation.integrite.motif_origine_absente"),
  journal_vide_apres_ancre: () => t("exploitation.integrite.motif_journal_vide_apres_ancre"),
  rupture_reconnue: () => t("exploitation.integrite.motif_rupture_reconnue"),
  passe_altere: () => t("exploitation.integrite.motif_passe_altere"),
  export_discordant: () => t("exploitation.integrite.motif_export_discordant"),
  ligne_illisible: () => t("exploitation.integrite.motif_ligne_illisible"),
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
    if (siem.echecs > 0) incidents.push(tn("exploitation.integrite.siem_echecs", siem.echecs));
    if (siem.abandonnes > 0) incidents.push(tn("exploitation.integrite.siem_abandons", siem.abandonnes));
    siemTexte = incidents.length > 0
      ? t("exploitation.integrite.siem_actif_incidents", { proto, incidents: incidents.join(", ") })
      : t("exploitation.integrite.siem_actif", { proto });
  }

  if (rapport.statut === "rupture") {
    const fnMotif = MOTIFS_RUPTURE[rapport.motif_rupture];
    const motif = fnMotif ? fnMotif() : t("exploitation.integrite.motif_defaut");
    const cible = rapport.premiere_rupture_id != null
      ? t("exploitation.integrite.rupture_entree", { id: rapport.premiere_rupture_id, motif })
      : t("exploitation.integrite.rupture_generique", { motif });
    return { ton: "danger", libelle: t("exploitation.integrite.statut_rupture"), detail: cible, alerte: true, siemTexte };
  }

  if (rapport.statut === "non_chaine") {
    const detail = rapport.total > 0
      ? tn("exploitation.integrite.non_chaine_entrees", rapport.total)
      : t("exploitation.integrite.aucune_entree");
    return { ton: "neutre", libelle: t("exploitation.integrite.statut_non_chaine"), detail, alerte: false, siemTexte };
  }

  const parties = [tn("exploitation.integrite.entrees_verifiees", rapport.chainees)];
  if (rapport.non_chainees_avant > 0) {
    parties.push(tn("exploitation.integrite.anterieures", rapport.non_chainees_avant));
  }
  if (rapport.ancres_purge > 0) {
    parties.push(tn("exploitation.integrite.ancres_purge", rapport.ancres_purge));
  }
  return { ton: "ok", libelle: t("exploitation.integrite.statut_ok"), detail: `${parties.join(", ")}.`, alerte: false, siemTexte };
}
