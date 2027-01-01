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

// Logique pure de l'ecran « Changements EDR » (PR 3/10) : selection, preselection prudente,
// validation avant acceptation (plafond 200), gestion des conflits 409 et vue « Vus par Kikan seulement ».

export const MAX_LIGNES_ACCEPTATION = 200;

export const GENRES_CHANGEMENT = [
  "nouvelle_machine",
  "nom_change",
  "serie_changee",
  "rattachement",
  "serie_double",
  "plus_vue",
];

// PR 3/10 : seule l'acceptation des nouvelles machines est active cote serveur (nom, serie, rattachement, conflit en PR 4).
const GENRES_ACCEPTABLES = new Set(["nouvelle_machine"]);

export const CATEGORIES_FILTRE = ["poste", "serveur", "mobile", "a_classer", "sans_serie"];

export function cleProposition(p) {
  return `${p.source_id}:${p.id_edr}:${p.genre}`;
}

export function droitsChangementsEdr(role) {
  return role === "informatique";
}

export function estGenreAcceptable(genre) {
  return GENRES_ACCEPTABLES.has(genre);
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
      empreinte: p.empreinte,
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

export function appliquerPropositionsActuelles(propositions, resultats) {
  if (!Array.isArray(propositions) || !Array.isArray(resultats) || resultats.length === 0) {
    return propositions || [];
  }
  const parCle = new Map();
  for (const r of resultats) {
    if (r?.statut === "conflit" && r.proposition_actuelle) {
      parCle.set(`${r.source_id}:${r.id_edr}:${r.genre}`, r.proposition_actuelle);
    }
  }
  if (parCle.size === 0) return propositions;
  return propositions.map((p) => parCle.get(cleProposition(p)) || p);
}

export function calculerVusParKikanSeulement(assets, rattachees, propositions, typesSuivisNoms) {
  const typesNorm = new Set((typesSuivisNoms || []).map((n) => String(n || "").trim().toLowerCase()).filter(Boolean));
  if (typesNorm.size === 0) return [];
  const rattachesIds = new Set((rattachees || []).map((r) => r.asset_id));
  const plusVueParAsset = new Map();
  for (const p of propositions || []) {
    if (p.genre === "plus_vue" && p.asset_id != null) {
      plusVueParAsset.set(p.asset_id, p);
    }
  }
  const ecarts = [];
  for (const a of assets || []) {
    if (a.statut === "reforme") continue;
    if (!typesNorm.has(String(a.type || "").trim().toLowerCase())) continue;
    const plusVue = plusVueParAsset.get(a.id);
    if (!rattachesIds.has(a.id)) {
      ecarts.push({
        asset: a,
        jamais_vue: !plusVue,
        derniere_vue_le: plusVue?.derniere_vue_le || null,
        jours_absence: plusVue?.jours_absence ?? null,
      });
    } else if (plusVue) {
      ecarts.push({
        asset: a,
        jamais_vue: false,
        derniere_vue_le: plusVue.derniere_vue_le || null,
        jours_absence: plusVue.jours_absence ?? null,
      });
    }
  }
  return ecarts;
}
