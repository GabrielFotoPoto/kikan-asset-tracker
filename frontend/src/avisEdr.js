/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini).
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

// Compteurs EDR indicatifs sur la vue "Avis a valider" (lot E5) : regles d'affichage pures.
import { t, tn } from "./i18n.js";

export function badgesCompteurAvisEdr(compteur, metaEdr = null) {
  if (!compteur) return [];
  if (compteur.etat_fiche === "en_attente") {
    return [{ ton: "neutre", texte: t("tickets.avis.edr_fiche_en_attente") }];
  }
  if (compteur.etat_fiche === "echec") {
    return [{ ton: "attention", texte: t("tickets.avis.edr_fiche_echec") }];
  }
  if (compteur.etat_fiche === "vide") {
    return [{ ton: "neutre", texte: t("tickets.avis.edr_fiche_vide") }];
  }
  const badges = [];
  const nbCve = Number(compteur.nb_concerne_cve || 0);
  const nbProd = Number(compteur.nb_a_verifier_produit || 0);
  const tronque = Boolean(compteur.tronque);

  if (nbCve > 0) {
    badges.push({ ton: "danger", texte: tn("tickets.avis.edr_concerne_cve", nbCve) });
  }
  if (nbProd > 0) {
    badges.push({
      ton: "attention",
      texte: tronque
        ? tn("tickets.avis.edr_a_verifier_produit_au_moins", nbProd)
        : tn("tickets.avis.edr_a_verifier_produit", nbProd),
    });
  }

  // "Aucune correspondance (EDR)" uniquement si fiche lue, CVE et logiciels lus, et calcul complet.
  if (
    nbCve === 0
    && nbProd === 0
    && compteur.aucune_correspondance_fiable
    && !tronque
    && metaEdr?.etat_cves === "lue"
    && metaEdr?.etat_logiciels === "lue"
  ) {
    return [{ ton: "neutre", texte: t("tickets.avis.edr_aucune_correspondance") }];
  }

  if (tronque) {
    badges.push({ ton: "attention", texte: t("tickets.avis.edr_calcul_partiel") });
  }
  if (metaEdr?.etat_cves === "non_lue") {
    badges.push({ ton: "neutre", texte: t("jetons.edr.api_badge_cves_non_lue") });
  }
  if (metaEdr?.etat_logiciels === "non_lue") {
    badges.push({ ton: "neutre", texte: t("jetons.edr.api_badge_logiciels_non_lue") });
  }
  if (badges.length === 0) {
    badges.push({ ton: "neutre", texte: t("tickets.avis.edr_calcul_partiel") });
  }
  return badges;
}

export function detailsCompteurAvisEdr(compteur, metaEdr = null) {
  if (!compteur || (compteur.etat_fiche && compteur.etat_fiche !== "lue")) return "";
  const morceaux = [];
  const horsInv = Number(compteur.nb_hors_inventaire || 0);
  if (horsInv > 0) {
    morceaux.push(tn("tickets.avis.edr_dont_hors_inventaire", horsInv));
  }
  const sans = Number(compteur.nb_sans_correspondance || 0);
  const calculComplet = !compteur.tronque && metaEdr?.etat_cves === "lue" && metaEdr?.etat_logiciels === "lue";
  if (sans > 0 && calculComplet) {
    morceaux.push(tn("tickets.avis.edr_sans_correspondance", sans));
  }
  if (metaEdr?.couverture_configuree && Number(metaEdr.nb_hors_couverture || 0) > 0) {
    morceaux.push(tn("tickets.avis.edr_hors_couverture", Number(metaEdr.nb_hors_couverture)));
  }
  return morceaux.join(" - ");
}

export function doitChargerCompteursAvisEdr(refs, edrEtat, cacheRefs) {
  if (!Array.isArray(refs) || refs.length === 0) return false;
  if (!edrEtat) return true;
  if (edrEtat.source_active === false) return false;
  if (!(cacheRefs instanceof Map)) return true;
  return refs.some((ref) => !cacheRefs.has(ref));
}
