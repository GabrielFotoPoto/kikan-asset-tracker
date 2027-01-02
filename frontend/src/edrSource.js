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

import { errorText } from "./api.js";
import { avecVerrouSynchrone, enregistrerAvecBaisseConservation } from "./baisseConservation.js";
import { t, tn } from "./i18n.js";

export { avecVerrouSynchrone };

// Bornes alignees sur backend/app/edr_socle.py (REGLAGES_ENTIERS) pour les champs affiches en mode CSV et API.
export const BORNES_REGLAGES_EDR = {
  seuil_obsolescence_jours: { defaut: 7, min: 1, max: 90 },
  seuil_alerte_heures: { defaut: 48, min: 6, max: 168 },
  conservation_jours: { defaut: 30, min: 7, max: 365 },
  conservation_sans_lecture_jours: { defaut: 30, min: 7, max: 365 },
  max_cves_par_machine: { defaut: 10000, min: 2000, max: 50000 },
  max_cves_total: { defaut: 200000, min: 10000, max: 1000000 },
  max_logiciels_par_machine: { defaut: 10000, min: 2000, max: 50000 },
};

// Bornes specifiques au mode API (alignees sur backend/app/edr_socle.py).
export const BORNES_REGLAGES_API_EDR = {
  frequence_heures: { defaut: 6, min: 1, max: 24 },
  delai_nouvel_essai_minutes: { defaut: 60, min: 15, max: 360 },
  duree_max_minutes: { defaut: 5, min: 1, max: 15 },
};

export const CHAMPS_REGLAGES_CSV = Object.keys(BORNES_REGLAGES_EDR);
export const CHAMPS_REGLAGES_API = Object.keys(BORNES_REGLAGES_API_EDR);
export const MODES_EDR = ["csv", "api"];
export const NOUVELLE_SOURCE = "__nouvelle__";
export const MAX_LONGUEUR_URL_API_EDR = 255;
export const MAX_REGLES_OU_EDR = 100;
export const MAX_LONGUEUR_MOTIF_OU_EDR = 255;

const ENTIER_STRICT = /^\d+$/;
const OU_DN_PREFIX = /^(?:ou|cn|dc)\s*=/i;
const OU_CONTROLE_OU_INVISIBLE = /[\x00-\x1f\x7f-\x9f\u2028\u2029\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/;

function decouperDnOuEdr(brut) {
  const segs = [];
  let cur = "";
  let echappe = false;
  for (const ch of brut) {
    if (echappe) {
      cur += "\\" + ch;
      echappe = false;
    } else if (ch === "\\") {
      echappe = true;
    } else if (ch === ",") {
      segs.push(cur);
      cur = "";
    } else {
      cur += ch;
    }
  }
  if (echappe) cur += "\\";
  segs.push(cur);
  return segs
    .map((s) => s.trim().replace(/\s*=\s*/, "=").replace(/\s+/g, " ").toLowerCase())
    .filter(Boolean);
}

export function contientCaracteresInterditsOuEdr(ou) {
  return OU_CONTROLE_OU_INVISIBLE.test(String(ou || ""));
}

export function normaliserCleOuEdr(ou) {
  const brut = String(ou || "").trim();
  if (!brut) return "";
  if (OU_DN_PREFIX.test(brut)) {
    const segs = decouperDnOuEdr(brut);
    return segs.length ? `dn:${segs.join(",")}` : "";
  }
  const segs = brut
    .replace(/\\/g, "/")
    .split("/")
    .map((s) => s.trim().replace(/\s+/g, " ").toLowerCase())
    .filter(Boolean);
  return segs.length ? `path:${segs.join("/")}` : "";
}

export function normaliserCorrespondanceOuEdr(liste) {
  if (!Array.isArray(liste)) return [];
  return liste.map((r) => ({
    ou: String(r?.ou ?? ""),
    type_id: r?.type_id !== null && r?.type_id !== undefined && r?.type_id !== "" ? Number(r.type_id) : null,
  }));
}

export function correspondanceOuModifiee(reference, saisie) {
  const a = normaliserCorrespondanceOuEdr(reference);
  const b = normaliserCorrespondanceOuEdr(saisie);
  if (a.length !== b.length) return true;
  return a.some((r, i) => r.ou.trim() !== b[i].ou.trim() || r.type_id !== b[i].type_id);
}

export function validerCorrespondanceOuEdr(lignes) {
  const errs = {};
  const valeurs = [];
  const vues = new Set();
  const liste = Array.isArray(lignes) ? lignes : [];
  if (liste.length > MAX_REGLES_OU_EDR) {
    errs._global = t("jetons.edr.ou_erreur_max_regles", { max: MAX_REGLES_OU_EDR });
  }
  liste.forEach((l, i) => {
    const brut = String(l?.ou ?? "");
    const val = brut.trim();
    if (!val) {
      errs[i] = t("jetons.edr.ou_erreur_vide");
    } else if (contientCaracteresInterditsOuEdr(brut)) {
      errs[i] = t("jetons.edr.ou_erreur_invalide");
    } else if (val.length > MAX_LONGUEUR_MOTIF_OU_EDR) {
      errs[i] = t("jetons.edr.ou_erreur_longueur", { max: MAX_LONGUEUR_MOTIF_OU_EDR });
    } else {
      const cle = normaliserCleOuEdr(val);
      if (!cle) {
        errs[i] = t("jetons.edr.ou_erreur_invalide");
      } else if (vues.has(cle)) {
        errs[i] = t("jetons.edr.ou_erreur_doublon");
      } else {
        vues.add(cle);
      }
    }
    const tid = Number(l?.type_id);
    if (!Number.isSafeInteger(tid) || tid < 1) {
      errs[`type_${i}`] = t("jetons.edr.ou_erreur_type");
    }
    if (!errs[i] && !errs[`type_${i}`]) {
      valeurs.push({ ou: val, type_id: tid });
    }
  });
  return { valide: Object.keys(errs).length === 0, erreurs: errs, valeurs };
}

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

export function validerUrlApiEdr(brut) {
  const texte = String(brut ?? "").trim();
  if (!texte) return { valide: true, valeur: "" };
  if (texte.length > MAX_LONGUEUR_URL_API_EDR) return { valide: false, valeur: texte };
  try {
    const u = new URL(texte);
    if (u.protocol !== "https:" || !u.hostname) return { valide: false, valeur: texte };
    if (u.username || u.password || texte.includes("@")) return { valide: false, valeur: texte };
    if (u.search || u.hash || (u.pathname && u.pathname !== "/")) return { valide: false, valeur: texte };
    return { valide: true, valeur: texte };
  } catch {
    return { valide: false, valeur: texte };
  }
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
  if (form?.mode !== undefined) {
    const mode = MODES_EDR.includes(form.mode) ? form.mode : "csv";
    valeurs.mode = mode;
    if (mode === "api") {
      const checkUrl = validerUrlApiEdr(form?.url_api);
      if (!checkUrl.valide) {
        erreurs.url_api = t("jetons.edr.erreur_url_api");
      } else {
        valeurs.url_api = checkUrl.valeur;
      }
      valeurs.lire_cves = Boolean(form?.lire_cves);
      valeurs.lire_logiciels = Boolean(form?.lire_logiciels);
      for (const cle of CHAMPS_REGLAGES_API) {
        const { min, max } = BORNES_REGLAGES_API_EDR[cle];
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
    }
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
      if (cle === "actif" || cle === "lire_cves" || cle === "lire_logiciels") {
        return Boolean(valeur) !== Boolean(enregistre?.[cle]);
      }
      if (cle === "mode") return String(valeur) !== String(enregistre?.mode ?? "csv");
      if (cle === "url_api") return String(valeur ?? "").trim() !== String(enregistre?.url_api ?? "").trim();
      if (cle === "types_materiel_suivis_ids") {
        const avant = normaliserIdsTypesEdr(enregistre?.types_materiel_suivis_ids);
        const apres = normaliserIdsTypesEdr(valeur);
        return avant.length !== apres.length || avant.some((v, i) => v !== apres[i]);
      }
      return valeur !== Number(enregistre?.[cle]);
    }),
  );
}

export function variablesEnvManquantesEdr(etatApi) {
  if (!etatApi) return [];
  const manquantes = [];
  if (!etatApi.hote_autorise_configure) {
    manquantes.push("KIKAN_EDR_HOTE_AUTORISE");
  }
  if (!etatApi.secrets_configures) {
    manquantes.push("KIKAN_EDR_CLIENT_ID", "KIKAN_EDR_CLIENT_SECRET", "KIKAN_EDR_ACCOUNT_ID");
  }
  return manquantes;
}

export function peutTesterOuSynchroniserApi(reglages, etatApi, { modifie = false, occupe = false } = {}) {
  if (!reglages || !etatApi || modifie || occupe) return false;
  if (reglages.mode !== "api" || !reglages.actif) return false;
  if (!String(reglages.url_api || "").trim() || !etatApi.url_configuree) return false;
  if (!etatApi.hote_autorise_configure || !etatApi.secrets_configures) return false;
  if (etatApi.en_cours) return false;
  return true;
}

export function estErreurAlerteChangeeApiEdr(err) {
  if (Number(err?.status) !== 409) return false;
  if (err?.code === "edr_api_alerte_changee") return true;
  const texte = String(err?.message || err?.detail || "");
  return /alerte/i.test(texte) || /alert has changed/i.test(texte);
}

export function messageErreurActionApiEdr(err, action = "synchroniser") {
  const status = Number(err?.status);
  if (status === 409) {
    return estErreurAlerteChangeeApiEdr(err)
      ? t("jetons.edr.api_erreur_409_alerte_changee")
      : t("jetons.edr.api_erreur_409");
  }
  if (status === 422) return t("jetons.edr.api_erreur_422");
  if (status === 429) {
    return action === "tester" ? t("jetons.edr.api_erreur_429_test") : t("jetons.edr.api_erreur_429_sync");
  }
  if (status === 503) return t("jetons.edr.api_erreur_503");
  return errorText(err);
}

function normaliserPartiesVidesEdr(valeur) {
  if (!Array.isArray(valeur)) return [];
  const vues = new Set();
  const res = [];
  for (const partie of valeur) {
    if ((partie === "cves" || partie === "logiciels") && !vues.has(partie)) {
      vues.add(partie);
      res.push(partie);
    }
  }
  return res;
}

export function messageAlerteReductionApi(alerte) {
  if (!alerte) return "";
  const disparues = alerte.disparues ?? 0;
  const actives = alerte.actives ?? 0;
  if (alerte.code === "fichier_vide") return t("jetons.edr.api_chute_fichier_vide", { disparues, actives });
  if (alerte.code === "chute_importante") {
    const parties = normaliserPartiesVidesEdr(alerte.parties_vides);
    const aCves = parties.includes("cves");
    const aLogiciels = parties.includes("logiciels");
    if (aCves && aLogiciels) return t("jetons.edr.api_chute_machines_et_cves_logiciels", { disparues, actives });
    if (aCves) return t("jetons.edr.api_chute_machines_et_cves", { disparues, actives });
    if (aLogiciels) return t("jetons.edr.api_chute_machines_et_logiciels", { disparues, actives });
    return t("jetons.edr.api_chute_machines", { disparues, actives });
  }
  if (alerte.code === "cves_vides") return t("jetons.edr.api_chute_cves", { actives });
  if (alerte.code === "logiciels_vides") return t("jetons.edr.api_chute_logiciels", { actives });
  if (alerte.code === "cves_et_logiciels_vides") return t("jetons.edr.api_chute_cves_et_logiciels", { actives });
  return t("jetons.edr.api_chute_generique", { disparues, actives });
}

export function afficherBadgesCompteApi(etatApi) {
  return Boolean(etatApi?.compte && etatApi.dernier_statut !== "erreur");
}

export function corpsSynchroApiEdr(confirmerDisparitions = false, alerte = null) {
  if (!confirmerDisparitions) {
    return { confirmer_disparitions: false };
  }
  if (
    !alerte
    || typeof alerte.code !== "string"
    || !alerte.code
    || !Number.isSafeInteger(alerte.disparues)
    || alerte.disparues < 0
    || !Number.isSafeInteger(alerte.actives)
    || alerte.actives < 0
  ) {
    return null;
  }
  const alerteConfirmee = {
    code: alerte.code,
    disparues: alerte.disparues,
    actives: alerte.actives,
  };
  const parties = normaliserPartiesVidesEdr(alerte.parties_vides);
  if (parties.length > 0) {
    alerteConfirmee.parties_vides = parties;
  }
  return {
    confirmer_disparitions: true,
    alerte_confirmee: alerteConfirmee,
  };
}

export function etatPartieCompteApi(etatApi, partie) {
  const cleRecue = partie === "cves" ? "etat_cves_recue" : "etat_logiciels_recue";
  const cleConservee = partie === "cves" ? "etat_cves" : "etat_logiciels";
  if (etatApi?.dernier_statut === "a_confirmer" && (etatApi?.[cleRecue] === "lue" || etatApi?.[cleRecue] === "non_lue")) {
    return etatApi[cleRecue];
  }
  return etatApi?.[cleConservee] === "lue" ? "lue" : "non_lue";
}

export function libelleBadgePartieEdr(partie, etatPartie, compte = 0) {
  if (etatPartie === "non_lue") {
    return t(partie === "cves" ? "jetons.edr.api_badge_cves_non_lue" : "jetons.edr.api_badge_logiciels_non_lue");
  }
  return tn(partie === "cves" ? "jetons.edr.nb_cves" : "jetons.edr.nb_logiciels", Number(compte || 0));
}

export function sourcesDuModeEdr(sources, mode) {
  if (!Array.isArray(sources)) return [];
  const cible = mode === "api" ? "api" : "csv";
  return sources.filter((s) => s?.mode === cible);
}

export function messageFinSynchroApi(etatApres, dernierEssaiAvant = null) {
  if (!etatApres) return null;
  if ((etatApres.dernier_essai_le ?? null) === (dernierEssaiAvant ?? null)) {
    return { type: "erreur", texte: t("jetons.edr.api_sync_rien_enregistre") };
  }
  if (etatApres.dernier_statut === "ok") {
    return { type: "ok", texte: t("jetons.edr.api_sync_ok") };
  }
  return null;
}

export function doitDemarrerSondageApi({ etatApi = null, erreur = null } = {}) {
  return Boolean(etatApi?.en_cours) || (Number(erreur?.status) === 409 && !estErreurAlerteChangeeApiEdr(erreur));
}

function attendreMs(ms, signal) {
  return new Promise((resolve) => {
    if (signal?.aborted) {
      resolve();
      return;
    }
    const id = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(id);
      resolve();
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

// Relit /edr/api/etat jusqu'a la fin de la synchronisation (en_cours === false),
// tolere jusqu'a maxErreursConsecutives erreurs reseau/serveur d'affilee avant d'arreter,
// avec arret propre si l'utilisateur quitte la page (signal.aborted).
export async function sonderEtatApiEdr({
  lireEtat,
  onEtat,
  onTermine,
  onErreur,
  intervalleMs = 2000,
  maxErreursConsecutives = 5,
  signal,
} = {}) {
  let erreursConsecutives = 0;
  while (!signal?.aborted) {
    let etat = null;
    try {
      etat = await lireEtat();
      erreursConsecutives = 0;
    } catch (ex) {
      if (signal?.aborted) return null;
      erreursConsecutives += 1;
      if (erreursConsecutives > maxErreursConsecutives) {
        if (typeof onErreur === "function") onErreur(ex);
        return null;
      }
      await attendreMs(intervalleMs, signal);
      continue;
    }
    if (signal?.aborted) return null;
    if (typeof onEtat === "function") onEtat(etat);
    if (!etat?.en_cours) {
      if (typeof onTermine === "function") onTermine(etat);
      return etat;
    }
    await attendreMs(intervalleMs, signal);
  }
  return null;
}

// Enregistre les seuls reglages modifies. Si la conservation change (ou en cas de 409 concurrent),
// relit la valeur serveur, fait confirmer la baisse avec la valeur actuelle et reprend si elle change encore.
export async function enregistrerReglagesEdr({ enregistre, saisie, lireServeur, confirmerBaisse, envoyer }) {
  const messageBaisse = (cleMessage) => ({ avant, apres, changeEntreTemps }) => {
    const base = t(cleMessage, { n: apres });
    return changeEntreTemps ? `${base} ${t("jetons.edr.confirm_baisse_conservation_actuelle", { avant })}` : base;
  };
  return enregistrerAvecBaisseConservation({
    corps: sansReglagesEdrInchanges(enregistre, saisie),
    champs: [
      ["conservation_jours", "jetons.edr.confirm_baisse_conservation_msg"],
      ["conservation_sans_lecture_jours", "jetons.edr.confirm_baisse_sans_lecture_msg"],
    ].map(([cle, cleMessage]) => ({
      cle,
      enregistreValeur: enregistre?.[cle],
      ...BORNES_REGLAGES_EDR[cle],
      messageBaisse: messageBaisse(cleMessage),
    })),
    relireAvantEnvoi: true,
    lireServeur,
    confirmerBaisse,
    envoyer,
  });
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

// --- Suivi du dernier utilisateur EDR (etape 7/10, C19-C25 et C29-C35) ---

export const BORNES_DERNIER_UTILISATEUR_EDR = Object.freeze({
  seuil_dernier_utilisateur_jours: { min: 1, max: 90, defaut: 7 },
  conservation_dernier_utilisateur_jours: { min: 1, max: 30, defaut: 30 },
});

export const COMPTES_IGNORES_DEFAUT_EDR = Object.freeze([
  "admin",
  "administrateur",
  "adm-*",
  "adm_*",
  "svc*",
]);

export const MAX_COMPTES_IGNORES_EDR = 50;
export const MAX_LONGUEUR_COMPTE_IGNORE_EDR = 64;

export function parserComptesIgnoresEdr(texte) {
  return String(texte ?? "")
    .split(/[,\r\n]+/)
    .map((m) => m.trim())
    .filter(Boolean);
}

export function validerReglagesDernierUtilisateurEdr(
  courant,
  { actifServeur = false, infoConfirmee = false } = {},
) {
  const erreurs = {};
  const seuilBrut = String(courant?.seuil_dernier_utilisateur_jours ?? "").trim();
  if (!/^\d+$/.test(seuilBrut) || Number(seuilBrut) < 1 || Number(seuilBrut) > 90) {
    erreurs.seuil_dernier_utilisateur_jours = "seuil";
  }
  const c = String(courant?.conservation_dernier_utilisateur_jours ?? "").trim();
  if (!/^\d+$/.test(c) || Number(c) < 1 || Number(c) > 30) {
    erreurs.conservation_dernier_utilisateur_jours = "conservation";
  }
  const motifs = parserComptesIgnoresEdr(courant?.comptes_ignores_texte ?? "");
  if (motifs.length > MAX_COMPTES_IGNORES_EDR) {
    erreurs.comptes_ignores = "trop_nombreux";
  } else if (
    motifs.some(
      (m) =>
        m.length > MAX_LONGUEUR_COMPTE_IGNORE_EDR
        || (m.includes("*") && !/^[^*]+\*$/.test(m)),
    )
  ) {
    erreurs.comptes_ignores = "invalide";
  }
  if (!actifServeur && Boolean(courant?.suivre_dernier_utilisateur) && !infoConfirmee) {
    erreurs.info_salaries = "confirmation_requise";
  }
  return { valide: Object.keys(erreurs).length === 0, erreurs, motifs };
}

// Choix du bloc (API ou CSV) et des messages d'etat sur l'onglet Import > EDR.
// Suit toujours le mode enregistre cote serveur (jamais une saisie non enregistree).
export function etatImportEdr(reglages, etatApi = null) {
  const mode = reglages?.mode === "api" ? "api" : "csv";
  const actif = Boolean(reglages?.actif);
  const conservationJours = Number(
    reglages?.conservation_jours ?? BORNES_REGLAGES_EDR.conservation_jours.defaut,
  );
  const varsManquantes = mode === "api" ? variablesEnvManquantesEdr(etatApi) : [];
  const urlApiManquante = mode === "api" && !String(reglages?.url_api || "").trim();
  const peutSynchroniserApi = mode === "api" && peutTesterOuSynchroniserApi(reglages, etatApi);
  const peutImporterCsv = mode === "csv";
  let raisonBlocageApi = null;
  if (mode === "api") {
    if (varsManquantes.length > 0) raisonBlocageApi = "vars_manquantes";
    else if (!actif) raisonBlocageApi = "desactivee";
    else if (urlApiManquante) raisonBlocageApi = "url_manquante";
  }
  return {
    mode,
    actif,
    conservationJours,
    varsManquantes,
    urlApiManquante,
    peutSynchroniserApi,
    peutImporterCsv,
    avertissementDesactive: !actif,
    avertissementCsvDesactive: !actif && mode === "csv",
    raisonBlocageApi,
  };
}
