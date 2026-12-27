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

import { t } from "./i18n.js";

// Bornes alignees sur backend/app/edr_socle.py (REGLAGES_ENTIERS) pour les champs affiches en mode CSV.
export const BORNES_REGLAGES_EDR = {
  seuil_obsolescence_jours: { defaut: 7, min: 1, max: 90 },
  seuil_alerte_heures: { defaut: 48, min: 6, max: 168 },
  conservation_jours: { defaut: 30, min: 7, max: 365 },
};

export const CHAMPS_REGLAGES_CSV = Object.keys(BORNES_REGLAGES_EDR);
export const NOUVELLE_SOURCE = "__nouvelle__";

const ENTIER_STRICT = /^\d+$/;

export function normaliserIdsTypesEdr(ids) {
  if (!Array.isArray(ids)) return [];
  const uniques = new Set();
  for (const raw of ids) {
    const n = Number(raw);
    if (Number.isSafeInteger(n) && n >= 1) uniques.add(n);
  }
  return Array.from(uniques).sort((a, b) => a - b);
}

export function typesMaterielAffichablesEdr(typesServeur, idsSelectionnes) {
  if (!Array.isArray(typesServeur)) return [];
  const coches = new Set(normaliserIdsTypesEdr(idsSelectionnes));
  return typesServeur
    .filter((tp) => tp && (tp.actif || coches.has(Number(tp.id))))
    .sort((a, b) => String(a.nom || "").localeCompare(String(b.nom || ""), undefined, { sensitivity: "base" }));
}

export function validerReglagesEdr(form) {
  const erreurs = {};
  const valeurs = {
    actif: Boolean(form?.actif),
    types_materiel_suivis_ids: normaliserIdsTypesEdr(form?.types_materiel_suivis_ids),
  };
  for (const cle of CHAMPS_REGLAGES_CSV) {
    const { min, max } = BORNES_REGLAGES_EDR[cle];
    const brut = String(form?.[cle] ?? "").trim();
    if (!ENTIER_STRICT.test(brut)) {
      erreurs[cle] = t("jetons.edr.erreur_bornes", { min, max });
      continue;
    }
    const n = Number(brut);
    if (!Number.isSafeInteger(n) || n < min || n > max) {
      erreurs[cle] = t("jetons.edr.erreur_bornes", { min, max });
      continue;
    }
    valeurs[cle] = n;
  }
  return { valide: Object.keys(erreurs).length === 0, erreurs, valeurs };
}

// Conserver moins longtemps une machine absente accelere sa purge definitive : l'ecran le fait confirmer.
export function conservationEdrReduite(serveur, saisie) {
  const avant = Number(serveur?.conservation_jours);
  const apres = Number(saisie?.conservation_jours);
  return Number.isFinite(avant) && Number.isFinite(apres) && apres < avant;
}

// Un reglage inchange depuis le chargement n'est pas renvoye : il ecraserait un changement fait ailleurs.
export function sansReglagesEdrInchanges(enregistre, saisie) {
  return Object.fromEntries(
    Object.entries(saisie).filter(([cle, valeur]) => {
      if (cle === "actif") return Boolean(valeur) !== Boolean(enregistre?.actif);
      if (cle === "types_materiel_suivis_ids") {
        const avant = normaliserIdsTypesEdr(enregistre?.types_materiel_suivis_ids);
        const apres = normaliserIdsTypesEdr(valeur);
        return avant.length !== apres.length || avant.some((v, i) => v !== apres[i]);
      }
      return valeur !== Number(enregistre?.[cle]);
    }),
  );
}

// Enregistre les seuls reglages modifies. Si la conservation change, relit la valeur serveur juste avant
// et demande confirmation si la saisie est inferieure a cette valeur fraiche (avec rappel si elle a change).
export async function enregistrerReglagesEdr({ enregistre, saisie, lireServeur, confirmerBaisse, envoyer }) {
  const corps = sansReglagesEdrInchanges(enregistre, saisie);
  if (Object.keys(corps).length === 0) return { enregistre: false, annule: false, maj: null };
  if ("conservation_jours" in corps) {
    const frais = await lireServeur();
    if (conservationEdrReduite(frais, saisie)) {
      const avant = Number(frais.conservation_jours);
      const changeEntreTemps = avant !== Number(enregistre?.conservation_jours);
      const base = t("jetons.edr.confirm_baisse_conservation_msg", { n: corps.conservation_jours });
      const message = changeEntreTemps
        ? `${base} ${t("jetons.edr.confirm_baisse_conservation_actuelle", { avant })}`
        : base;
      const ok = await confirmerBaisse({ avant, apres: corps.conservation_jours, changeEntreTemps, message });
      if (!ok) return { enregistre: false, annule: true, maj: null };
    }
  }
  const maj = await envoyer(corps);
  return { enregistre: true, annule: false, maj };
}

// Verrou synchrone contre les doubles clics avant le rerendu React.
export async function avecVerrouSynchrone(verrou, action) {
  if (verrou.current) return { execute: false, resultat: undefined };
  verrou.current = true;
  try {
    const resultat = await action();
    return { execute: true, resultat };
  } finally {
    verrou.current = false;
  }
}

export function peutLancerApercuEdr(fichier, { occupe = false, listeDesynchronisee = false } = {}) {
  return Boolean(fichier) && !occupe && !listeDesynchronisee;
}

export function champsImportEdr(reglages, attendu = null) {
  const champs = { confirmer_disparitions: String(Boolean(reglages.confirmer)) };
  if (reglages.source && reglages.source !== NOUVELLE_SOURCE) {
    champs.source_id = String(reglages.source);
  } else if (reglages.nom && reglages.nom.trim()) {
    champs.source_nom = reglages.nom.trim();
  }
  if (attendu) champs.attendu = attendu;
  return champs;
}

export function peutValiderImportEdr(apercu, reglages, { listeDesynchronisee = false } = {}) {
  if (listeDesynchronisee || !apercu || !apercu.empreinte) return false;
  if (apercu.confirmation_requise && !reglages.confirmer) return false;
  if (reglages.source && reglages.source !== NOUVELLE_SOURCE) {
    return String(apercu.source?.id ?? "") === String(reglages.source);
  }
  const nom = (reglages.nom || "").trim();
  return Boolean(nom && apercu.source?.nom === nom);
}

export function derniereLectureSources(sources) {
  if (!Array.isArray(sources) || !sources.length) return null;
  let plusRecente = null;
  let maxMs = -Infinity;
  for (const s of sources) {
    if (!s?.derniere_lecture_le) continue;
    const ms = Date.parse(s.derniere_lecture_le);
    if (Number.isFinite(ms) && ms > maxMs) {
      maxMs = ms;
      plusRecente = s.derniere_lecture_le;
    }
  }
  return plusRecente;
}

export function estImportAncien(derniereLectureIso, seuilAlerteHeures, maintenant = Date.now()) {
  if (!derniereLectureIso || !Number.isFinite(seuilAlerteHeures) || seuilAlerteHeures <= 0) return false;
  const ms = Date.parse(derniereLectureIso);
  if (!Number.isFinite(ms)) return false;
  return (maintenant - ms) > seuilAlerteHeures * 3600 * 1000;
}

export function sourcesAnciennes(sources, seuilAlerteHeures, maintenant = Date.now()) {
  if (!Array.isArray(sources) || !Number.isFinite(seuilAlerteHeures) || seuilAlerteHeures <= 0) return [];
  return sources.filter((s) => s?.derniere_lecture_le && estImportAncien(s.derniere_lecture_le, seuilAlerteHeures, maintenant));
}

// Execute une mutation (import ou suppression) puis tente de recharger la liste des sources.
// En cas d'echec du rechargement, le succes de la mutation est conserve et l'erreur retournee a part.
export async function executerAvecRechargementSources(action, recharger) {
  const resultat = await action();
  try {
    await recharger();
    return { resultat, erreurRechargement: null };
  } catch (ex) {
    return { resultat, erreurRechargement: ex };
  }
}

export function totauxSources(sources) {
  const res = { nb_machines: 0, nb_disparues: 0, nb_cves: 0, nb_logiciels: 0 };
  if (!Array.isArray(sources)) return res;
  for (const s of sources) {
    res.nb_machines += Number(s?.nb_machines || 0);
    res.nb_disparues += Number(s?.nb_disparues || 0);
    res.nb_cves += Number(s?.nb_cves || 0);
    res.nb_logiciels += Number(s?.nb_logiciels || 0);
  }
  return res;
}
