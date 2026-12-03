/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Mistral, Mistral AI).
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

// Recus des demandes d'assistant (lot E3) : lecture du journal d'audit chaine presentee comme des recus lisibles.
// Aucune donnee nouvelle : chaque recu est une ligne du journal existant (GET /audit?assistant=true). Ces fonctions pures
// se testent sans navigateur (node --test frontend/src/recus.test.js).

// Type de demande, lisible, deduit de l'action du journal. Ordre : cycle de confirmation d'abord, puis simulations,
// refus, lectures, et enfin les ecritures (tout le reste).
const CYCLE_CONFIRMATION = {
  confirmation_creee: "Demande préparée",
  confirmation_validee: "Demande confirmée",
  confirmation_refusee: "Demande refusée",
  confirmation_signalee: "Demande signalée",
  confirmation_expiree: "Demande expirée",
  confirmation_annulee: "Demande annulée",
  confirmation_acces_refuse: "Consultation refusée",
};

const LECTURES = /_(lue|lues|lu|lus)$/;
const REFUS = /(^|_)refuse(e|s)?$/;
const SIMULATIONS = /_simulation$/;

export function typeDemande(ligne) {
  const action = String(ligne?.action || "");
  if (CYCLE_CONFIRMATION[action]) return CYCLE_CONFIRMATION[action];
  if (SIMULATIONS.test(action)) return "Simulation";
  if (action === "jeton_api_adresse_refusee" || REFUS.test(action)) return "Accès refusé";
  if (LECTURES.test(action)) return "Lecture";
  return "Écriture";
}

// Resultat du recu : ce qui est arrive a la demande. Le mot vient du statut et du compte qui a confirme (lot 0c),
// jamais d'une deduction : une simulation ne dit pas « exécuté », une demande en attente ne dit pas « refusé ».
export function resultatRecu(ligne) {
  const action = String(ligne?.action || "");
  const statut = ligne?.status;
  const par = ligne?.confirme_par;
  if (statut === 401 || statut === 403) return { libelle: `Refusé (HTTP ${statut})`, ton: "danger" };
  if (action === "confirmation_creee") return { libelle: "En attente de confirmation", ton: "info" };
  if (action === "confirmation_expiree") return { libelle: "Expiré sans confirmation", ton: "attention" };
  if (action === "confirmation_annulee") return { libelle: "Annulée avant confirmation", ton: "neutre" };
  if (action === "confirmation_signalee") {
    return { libelle: par ? `Signalé par ${par}` : "Signalé", ton: "danger" };
  }
  if (action === "confirmation_refusee" || action === "confirmation_acces_refuse") {
    return { libelle: par ? `Refusé par ${par}` : "Refusé", ton: "neutre" };
  }
  if (SIMULATIONS.test(action)) return { libelle: "Simulé, rien écrit", ton: "info" };
  if (par) return { libelle: `Confirmé par ${par}, exécuté`, ton: "ok" };
  if (statut === 200) return { libelle: "Exécuté", ton: "ok" };
  if (statut === 201) return { libelle: "Créé", ton: "ok" };
  if (statut === 204) return { libelle: "Exécuté", ton: "ok" };
  if (statut == null || statut === "") return { libelle: "-", ton: "neutre" };
  return { libelle: `HTTP ${statut}`, ton: "neutre" };
}

// Empreinte raccourcie : 8 caracteres de la valeur reelle du journal (HMAC-SHA-256 chaine). Jamais de valeur inventee :
// une ligne anterieure au chainage n'a pas d'empreinte et l'affiche tel quel.
export const LONGUEUR_EMPREINTE = 8;

export function empreinteCourte(valeur) {
  const s = String(valeur ?? "").trim();
  return s ? s.slice(0, LONGUEUR_EMPREINTE) : "-";
}

// Ligne de journal -> recu affichable. `rang` sert de cle stable quand l'identifiant manque.
export function recusDepuis(lignes) {
  return (Array.isArray(lignes) ? lignes : []).map((ligne, i) => ({
    id: ligne.id ?? `rang-${i}`,
    ts: ligne.ts,
    acteur: ligne.actor || "-",
    action: ligne.action || "-",
    cible: ligne.target || "",
    type: typeDemande(ligne),
    ...resultatRecu(ligne),
    empreinte: empreinteCourte(ligne.chaine_empreinte),
    empreintePrecedente: empreinteCourte(ligne.chaine_precedent),
    chainee: Boolean(ligne.chaine_empreinte),
  }));
}

// Etat de la chaine, en mot et en icone (jamais la couleur seule), a partir du rapport de GET /audit/integrite
// resume par resumeIntegrite (auditIntegrite.js). Le mot reprend celui du contrat du lot E3 : vérifiée / rompue.
export function etatChaine(vue) {
  if (!vue) return null;
  if (vue.alerte) return { ton: "danger", icone: "info", mot: "Chaîne rompue", alerte: true };
  if (vue.ton === "ok") return { ton: "ok", icone: "ok", mot: "Chaîne vérifiée", alerte: false };
  return { ton: "neutre", icone: "info", mot: "Chaîne non vérifiable", alerte: false };
}

// Phrase d'etat sous le mot : compteurs du rapport et, pour une rupture, la ligne designee.
export function phraseChaine(vue) {
  if (!vue) return "";
  const parties = [vue.detail, vue.siemTexte].filter(Boolean);
  return parties.join(" - ");
}
