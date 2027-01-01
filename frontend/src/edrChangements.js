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

// Logique pure de l'ecran « Changements EDR » (PR 3 et PR 4/10) : selection, preselection prudente,
// validation avant acceptation (nouvelles machines, noms en lot, serie/rattachement/conflit a l'unite),
// gestion des conflits 409 et vue « Vus par Kikan seulement ».

export const MAX_LIGNES_ACCEPTATION = 200;
export const MAX_LIGNES_MARQUE_MODELE = 25;

export const GENRES_CHANGEMENT = [
  "nouvelle_machine",
  "nom_change",
  "serie_changee",
  "rattachement",
  "serie_double",
  "plus_vue",
  "utilisateur_different",
];

// PR 4/10 : nouvelles machines, noms changes, series, rattachements et conflits (plus_vue reste un signalement).
const GENRES_ACCEPTABLES = new Set([
  "nouvelle_machine",
  "nom_change",
  "serie_changee",
  "rattachement",
  "serie_double",
]);
const GENRES_GROUPABLES = new Set(["nouvelle_machine", "nom_change"]);

export const CATEGORIES_FILTRE = ["poste", "serveur", "mobile", "a_classer", "sans_serie"];

export function cleProposition(p) {
  return `${p.source_id}:${p.id_edr}:${p.genre}`;
}

export function preRemplirTypesProposes(propositions, typesParCleCourant = {}, typesActifs = []) {
  const actifs = new Set(Array.isArray(typesActifs) ? typesActifs : []);
  const suivant = {};
  for (const p of propositions || []) {
    if (!p || p.genre !== "nouvelle_machine" || p.masquee) continue;
    const cle = cleProposition(p);
    if (Object.prototype.hasOwnProperty.call(typesParCleCourant, cle)) {
      suivant[cle] = typesParCleCourant[cle];
    } else if (p.type_propose && (actifs.size === 0 || actifs.has(p.type_propose))) {
      suivant[cle] = p.type_propose;
    }
  }
  return suivant;
}

export function droitsChangementsEdr(role) {
  return role === "informatique";
}

export function estGenreAcceptable(genre) {
  return GENRES_ACCEPTABLES.has(genre);
}

export function estGenreGroupable(genre) {
  return GENRES_GROUPABLES.has(genre);
}

export function estGenreChoixFiche(p) {
  if (!p) return false;
  if (p.genre === "serie_double") return true;
  if (p.genre === "rattachement" && (p.candidats_asset_ids || []).length > 1) return true;
  return false;
}

// Jamais cochee d'avance pour un serveur, une machine virtuelle, un mobile sans serie ou une machine « A classer ».
export function estPreselectionnable(p) {
  if (!p || p.genre !== "nouvelle_machine") return false;
  if (p.preselectionnable !== true) return false;
  if (p.etat !== "absente") return false;
  if (p.categorie === "serveur" || p.categorie === "a_classer") return false;
  if (p.categorie === "mobile" && !p.numero_serie) return false;
  return true;
}

export function cocherAbsentesAffichees(selectionCourante, propositionsVisibles, limite = MAX_LIGNES_ACCEPTATION) {
  const suivant = new Set(selectionCourante);
  for (const p of propositionsVisibles) {
    if (suivant.size >= limite) break;
    if (estPreselectionnable(p)) {
      suivant.add(cleProposition(p));
    }
  }
  return suivant;
}

function normaliserRecherche(texte) {
  return String(texte || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

export function filtrerNouvelles(propositions, { categorie = "", recherche = "" } = {}) {
  const q = normaliserRecherche(recherche);
  return (propositions || []).filter((p) => {
    if (p.genre !== "nouvelle_machine") return false;
    if (categorie) {
      if (categorie === "sans_serie") {
        if (p.numero_serie) return false;
      } else if (p.categorie !== categorie) {
        return false;
      }
    }
    if (q) {
      const cible = normaliserRecherche(`${p.nom_hote || ""} ${p.numero_serie || ""}`);
      if (!cible.includes(q)) return false;
    }
    return true;
  });
}

export function filtrerEvolutions(propositions, genre = "") {
  return (propositions || []).filter((p) => {
    if (p.genre === "nouvelle_machine") return false;
    if (genre && p.genre !== genre) return false;
    return true;
  });
}

export function validerAcceptation(
  choisies,
  { typesParCle = {}, typeDefaut = "", entiteIdDefaut = null, limite = MAX_LIGNES_ACCEPTATION } = {},
) {
  if (!choisies || choisies.length === 0) {
    return { ok: false, code: "aucune", manquants: [] };
  }
  if (choisies.length > limite) {
    return { ok: false, code: "plafond", manquants: [] };
  }
  const entiteId = entiteIdDefaut ? Number(entiteIdDefaut) : null;
  if (!entiteId || !Number.isInteger(entiteId) || entiteId < 1) {
    return { ok: false, code: "entite", manquants: [] };
  }
  const manquants = [];
  const lignes = [];
  for (const p of choisies) {
    const cle = cleProposition(p);
    const typeChoisi = (typesParCle[cle] || typeDefaut || "").trim();
    if (!typeChoisi) {
      manquants.push(p.nom_hote || p.id_edr);
      continue;
    }
    lignes.push({
      source_id: p.source_id,
      id_edr: p.id_edr,
      genre: p.genre,
      empreinte: p.empreinte_acceptation || p.empreinte,
      type: typeChoisi,
      entite_id: entiteId,
    });
  }
  if (manquants.length > 0) {
    return { ok: false, code: "types", manquants };
  }
  return {
    ok: true,
    payload: {
      lignes,
      type_defaut: typeDefaut ? typeDefaut.trim() : null,
      entite_id_defaut: entiteId,
    },
  };
}

export function construirePaquetsAcceptation(
  payload,
  { completerMarqueModele = false, taillePaquet = MAX_LIGNES_MARQUE_MODELE } = {},
) {
  if (!payload || !Array.isArray(payload.lignes) || payload.lignes.length === 0) {
    return [];
  }
  if (!completerMarqueModele) {
    return [payload];
  }
  const taille = Math.max(1, Number(taillePaquet) || MAX_LIGNES_MARQUE_MODELE);
  const paquets = [];
  for (let i = 0; i < payload.lignes.length; i += taille) {
    paquets.push({
      ...payload,
      lignes: payload.lignes.slice(i, i + taille),
      completer_marque_modele: true,
    });
  }
  return paquets;
}

export function fusionnerBilansAcceptation(bilans) {
  const sortie = { nb_crees: 0, nb_appliques: 0, nb_conflits: 0, resultats: [] };
  for (const b of bilans || []) {
    if (!b) continue;
    sortie.nb_crees += Number(b.nb_crees || 0);
    sortie.nb_appliques += Number(b.nb_appliques || 0);
    sortie.nb_conflits += Number(b.nb_conflits || 0);
    if (Array.isArray(b.resultats)) {
      sortie.resultats.push(...b.resultats);
    }
  }
  return sortie;
}

export function validerAcceptationNoms(choisies, { limite = MAX_LIGNES_ACCEPTATION } = {}) {
  if (!choisies || choisies.length === 0) {
    return { ok: false, code: "aucune" };
  }
  if (choisies.length > limite) {
    return { ok: false, code: "plafond" };
  }
  const lignes = [];
  for (const p of choisies) {
    if (!p || p.genre !== "nom_change") {
      return { ok: false, code: "genre" };
    }
    lignes.push({
      source_id: p.source_id,
      id_edr: p.id_edr,
      genre: p.genre,
      empreinte: p.empreinte_acceptation || p.empreinte,
    });
  }
  return { ok: true, payload: { lignes } };
}

export function validerAcceptationEvolution(p, { assetIdChoisi = null } = {}) {
  if (!p || !estGenreAcceptable(p.genre) || p.genre === "nouvelle_machine") {
    return { ok: false, code: "genre" };
  }
  const ligne = {
    source_id: p.source_id,
    id_edr: p.id_edr,
    genre: p.genre,
    empreinte: p.empreinte_acceptation || p.empreinte,
  };
  if (estGenreChoixFiche(p)) {
    const id = assetIdChoisi ? Number(assetIdChoisi) : null;
    const cands = Array.isArray(p.candidats_asset_ids) ? p.candidats_asset_ids : [];
    if (!id || !Number.isInteger(id) || !cands.includes(id)) {
      return { ok: false, code: "fiche" };
    }
    ligne.asset_id = id;
  }
  return { ok: true, payload: { lignes: [ligne] } };
}

export function extraireBilanConflit409(err) {
  if (!err || err.status !== 409 || typeof err.message !== "string") return null;
  try {
    const data = JSON.parse(err.message);
    if (data && Array.isArray(data.resultats)) {
      return data;
    }
    return null;
  } catch {
    return null;
  }
}

// Indique si le serveur Kikan a repondu avec un code d'erreur applicatif explicite
// (par opposition a une coupure reseau, un 502/504 nginx ou une erreur sans reponse claire).
export function aCodeErreurKikan(err) {
  if (!err || typeof err.message !== "string") return false;
  try {
    const data = JSON.parse(err.message);
    return Boolean(data && typeof data === "object" && typeof data.code === "string" && data.code.trim() !== "");
  } catch {
    return false;
  }
}

export function appliquerPropositionsActuelles(propositions, resultats) {
  if (!Array.isArray(propositions) || !Array.isArray(resultats) || resultats.length === 0) {
    return propositions || [];
  }
  const parCle = new Map();
  const aRetirer = new Set();
  for (const r of resultats) {
    if (!r) continue;
    const cle = `${r.source_id}:${r.id_edr}:${r.genre}`;
    if (r.statut === "cree" || r.statut === "applique") {
      aRetirer.add(cle);
    } else if (r.statut === "conflit") {
      if (r.proposition_actuelle) {
        parCle.set(cle, r.proposition_actuelle);
      } else {
        aRetirer.add(cle);
      }
    }
  }
  if (parCle.size === 0 && aRetirer.size === 0) return propositions;
  const sortie = [];
  for (const p of propositions) {
    const cle = cleProposition(p);
    if (aRetirer.has(cle)) continue;
    sortie.push(parCle.get(cle) || p);
  }
  return sortie;
}

export function retirerLignesTraiteesSelection(selectionCourante, resultats) {
  const suivant = new Set(selectionCourante);
  for (const r of resultats || []) {
    if (!r) continue;
    if (r.statut === "cree" || r.statut === "applique" || r.statut === "conflit") {
      suivant.delete(`${r.source_id}:${r.id_edr}:${r.genre}`);
    }
  }
  return suivant;
}

export function estConflitChangement(bilan) {
  const conflits = (bilan?.resultats || []).filter((r) => r?.statut === "conflit");
  if (conflits.length === 0) return false;
  return conflits.every((r) => normaliserRecherche(r.message).includes("a change"));
}

export function doitChargerKikanSeulement({ vue, sourceActive, kikanData, chargementKikan, erreurKikan }) {
  return vue === "ecarts" && Boolean(sourceActive) && !kikanData && !chargementKikan && !erreurKikan;
}

export function fichesKikanPourProposition(p, assetsParId) {
  if (!p) return [];
  const ids = [];
  const vus = new Set();
  const ajouter = (id) => {
    if (id == null || vus.has(id)) return;
    vus.add(id);
    ids.push(id);
  };
  if (Array.isArray(p.candidats_asset_ids) && p.candidats_asset_ids.length > 0) {
    for (const id of p.candidats_asset_ids) ajouter(id);
  } else if (p.asset_id != null) {
    ajouter(p.asset_id);
  }
  return ids.map((id) => {
    const asset = assetsParId instanceof Map ? assetsParId.get(id) : assetsParId?.[id];
    return {
      id,
      nom: asset?.identifiant_interne || null,
    };
  });
}

export function identifiantInterneFiche(p, assetsParId) {
  if (!p || p.asset_id == null) return null;
  if (p.identifiant_interne_actuel) return p.identifiant_interne_actuel;
  const id = Number(p.asset_id);
  const asset = assetsParId instanceof Map ? assetsParId.get(id) : assetsParId?.[id];
  return asset?.identifiant_interne || null;
}

export function cleResumeBilan(geste) {
  return geste === "evolutions"
    ? "materiel.edr.bilan_resume_appliquees"
    : "materiel.edr.bilan_resume";
}

export function libelleMachineDecision(decision, propositions) {
  if (!decision) return "";
  const idNorm = String(decision.id_edr || "").toLowerCase();
  let repli = null;
  for (const p of propositions || []) {
    if (!p || p.source_id !== decision.source_id) continue;
    if (String(p.id_edr || "").toLowerCase() !== idNorm) continue;
    if (p.nom_hote) {
      if (p.genre === decision.genre) return p.nom_hote;
      if (repli == null) repli = p.nom_hote;
    }
  }
  return repli || decision.id_edr || "";
}

export function calculerVusParKikanSeulement(assets, rattachees, propositions, typesSuivisNoms) {
  const typesNorm = new Set((typesSuivisNoms || []).map((n) => String(n || "").trim().toLowerCase()).filter(Boolean));
  if (typesNorm.size === 0) return [];
  const rattachesIds = new Set((rattachees || []).map((r) => r.asset_id));
  const plusVueParAsset = new Map();
  const candidatsIds = new Set();
  for (const p of propositions || []) {
    if (p.genre === "plus_vue" && p.asset_id != null) {
      if (!plusVueParAsset.has(p.asset_id)) {
        plusVueParAsset.set(p.asset_id, p);
      }
    } else if (p.genre === "rattachement" || p.genre === "serie_double") {
      if (p.asset_id != null) candidatsIds.add(p.asset_id);
      for (const cid of p.candidats_asset_ids || []) {
        if (cid != null) candidatsIds.add(cid);
      }
    }
  }
  const ecarts = [];
  for (const a of assets || []) {
    if (a.statut === "reforme") continue;
    if (!typesNorm.has(String(a.type || "").trim().toLowerCase())) continue;
    const plusVue = plusVueParAsset.get(a.id);
    if (plusVue) {
      ecarts.push({
        asset: a,
        etat_vue: "plus_vue",
        derniere_vue_le: plusVue.derniere_vue_le || plusVue.avant || null,
        jours_absence: plusVue.jours_absence ?? null,
      });
    } else if (!rattachesIds.has(a.id)) {
      const etat_vue = candidatsIds.has(a.id) ? "rattachement_a_confirmer" : "absente_source";
      ecarts.push({
        asset: a,
        etat_vue,
        derniere_vue_le: null,
        jours_absence: null,
      });
    }
  }
  return ecarts;
}

// Determine la navigation et le libelle du geste principal pour une proposition "utilisateur_different".
// Un materiel au statut "rendu" n'est pas liste dans /remises (filtre stock) : on ouvre sa fiche materiel.
export function cibleActionUtilisateurDifferent(p) {
  if (!p || p.genre !== "utilisateur_different" || p.asset_id == null || p.utilisateur_reconnu_id == null) {
    return null;
  }
  if (p.attributaire_actuel_id != null) {
    return {
      to: "/renouveler",
      state: { prefillEchange: { userId: p.attributaire_actuel_id, assetId: p.asset_id } },
      cleLibelle: "materiel.edr.preparer_echange",
    };
  }
  if (p.asset_statut === "rendu") {
    return {
      to: `/materiel?asset=${p.asset_id}`,
      state: undefined,
      cleLibelle: "materiel.edr.voir_fiche",
    };
  }
  return {
    to: "/remises",
    state: { prefillRemise: { userId: p.utilisateur_reconnu_id, assetId: p.asset_id } },
    cleLibelle: "materiel.edr.preparer_remise",
  };
}
