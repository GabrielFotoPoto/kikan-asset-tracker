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

import { instantUtc, secondesRestantes } from "./confirmations.js";

// Regles pures de l'ecran "Confier a un assistant" (issue #486) : seuils d'annonce, temps restant, motif de fin.
// Le code de delegation n'apparait ici nulle part : il ne vit que dans l'etat du composant, jamais dans ces fonctions.

export const DUREE_DELEGATION_MIN = 30;
export const SEUILS_ANNONCE_SECONDES = [600, 300, 60];   // 10, 5 et 1 minute : jamais une annonce par seconde
export const PROCHE_SECONDES = 300;                        // sous ce seuil, "Moins de 5 minutes" s'ecrit a l'ecran
export const RELECTURE_DELEGATIONS_MS = 15000;
// Ecart toléré entre l'horloge du poste et celle du serveur avant de dire "coupee" au lieu de "prise fin".
export const TOLERANCE_HORLOGE_SECONDES = 45;
// Une delegation ne se dit "limitee par la session" que si elle finit nettement avant les 30 minutes : une horloge du poste
// en avance de quelques minutes ne doit pas faire croire a une fin de session.
export const MARGE_SESSION_SECONDES = 300;

// Seuil franchi entre deux lectures du temps restant (le plus urgent si plusieurs), en minutes ; null si aucun.
export function seuilFranchi(avantSecondes, apresSecondes) {
  if (avantSecondes == null) return null;
  const franchis = SEUILS_ANNONCE_SECONDES.filter((s) => avantSecondes > s && apresSecondes <= s);
  return franchis.length ? Math.min(...franchis) / 60 : null;
}

export function phraseSeuil(minutes, nomAssistant) {
  const duree = minutes === 1 ? "1 minute" : `${minutes} minutes`;
  return `Il reste ${duree} avant la fin de la délégation de ${nomAssistant}.`;
}

// Temps restant lisible : "24 min 10 s", "45 s".
export function tempsRestant(secondes) {
  const s = Math.max(0, Math.floor(secondes));
  const minutes = Math.floor(s / 60);
  return minutes > 0 ? `${minutes} min ${String(s % 60).padStart(2, "0")} s` : `${s} s`;
}

// Part du temps restant sur la duree maximale (barre de progression), bornee a 0..100.
export function partRestante(secondes) {
  return Math.min(100, Math.max(0, Math.round((secondes / (DUREE_DELEGATION_MIN * 60)) * 100)));
}

// A l'ouverture, une fin avant les 30 minutes pleines est celle de la session (le serveur ne raccourcit que pour cette raison).
export function limiteeParLaSession(expireLe, maintenantMs) {
  const restant = secondesRestantes(expireLe, maintenantMs);
  return restant < DUREE_DELEGATION_MIN * 60 - MARGE_SESSION_SECONDES;
}

// Choix conserve apres une relecture de la liste des assistants : seulement s'il y figure encore (jamais un assistant revoque).
export function choixApresRelecture(choixActuel, assistants) {
  return assistants.some((a) => a.id === choixActuel) ? choixActuel : null;
}

// Lectures de GET /delegations qui se croisent (relecture reguliere, retour sur l'onglet, apres une creation ou une fin) :
// une reponse n'est acceptee que si elle est plus recente que la derniere appliquee et lancee apres la derniere ecriture.
// Sinon une reponse perimee remettrait a l'ecran une delegation deja remplacee ou terminee, et la lecture suivante la dirait
// "coupee". Une lecture depassee par une autre encore en cours reste acceptee : un serveur lent ne fige pas l'ecran.
export function creerGardeLectures() {
  let derniere = 0;
  let derniereAppliquee = 0;
  let finEcriture = 0;
  let ecritures = 0;
  const perimee = (numero) => ecritures > 0 || numero <= finEcriture || numero <= derniereAppliquee;
  return {
    debut: () => ++derniere,
    perimee,
    accepter(numero) {
      if (perimee(numero)) return false;
      derniereAppliquee = numero;
      return true;
    },
    async pendant(ecriture) {
      ecritures += 1;
      try {
        return await ecriture();
      } finally {
        ecritures -= 1;
        finEcriture = derniere;
      }
    },
  };
}

// Compare la delegation vue a l'ecran avec la derniere lecture du serveur. Une delegation absente de la lecture a pris fin :
// par la personne (finDemandee), par l'echeance (heure atteinte, a l'ecart d'horloge pres) ou par Kikan (coupee).
export function genreDeFin(delegation, finDemandee, maintenantMs) {
  if (finDemandee) return "terminee";
  const fin = instantUtc(delegation.expire_le);
  return !Number.isNaN(fin) && maintenantMs >= fin - TOLERANCE_HORLOGE_SECONDES * 1000 ? "expiree" : "coupee";
}

export function rapprocher(vues, lues, finsDemandees, maintenantMs) {
  const ids = new Set(lues.map((d) => d.id));
  return vues.filter((d) => !ids.has(d.id))
    .map((d) => ({ cle: d.id, genre: genreDeFin(d, finsDemandees.has(d.id), maintenantMs), nom: d.assistant.nom }));
}

// Au rechargement, les fins lues du serveur (GET /delegations/terminees, quelques minutes) redonnent le meme message qu'avant :
// le motif vient du serveur, pas de l'horloge du poste. Une seule fin par assistant (la plus recente), et aucune pour un
// assistant qui a de nouveau une delegation en cours. Un motif inconnu se lit "coupee", jamais affiche tel quel.
export function finsAuRechargement(terminees, actives) {
  const dejaActifs = new Set(actives.map((d) => d.assistant.id));
  const recentes = new Map();
  for (const t of terminees || []) {
    const courante = recentes.get(t.assistant.id);
    if (!courante || instantUtc(t.fin_le) > instantUtc(courante.fin_le)) recentes.set(t.assistant.id, t);
  }
  return [...recentes.values()].filter((t) => !dejaActifs.has(t.assistant.id))
    .map((t) => ({ cle: t.id, genre: Object.hasOwn(MESSAGES_FIN, t.motif) ? t.motif : "coupee", nom: t.assistant.nom }));
}

const MESSAGES_FIN = {
  expiree: {
    titre: (nom) => `La délégation de « ${nom} » a pris fin.`,
    texte: "Les 30 minutes sont écoulées (ou votre session s'est terminée). L'assistant ne peut plus rien lire pour vous ; ses demandes non validées sont annulées.",
    attention: false,
  },
  coupee: {
    titre: (nom) => `La délégation de « ${nom} » a été coupée.`,
    texte: "Votre session s'est terminée ou l'assistant a été révoqué. Rien n'a été écrit sans votre clic.",
    attention: true,
  },
  terminee: {
    titre: (nom) => `Vous avez mis fin à la délégation de « ${nom} ».`,
    texte: "L'assistant ne peut plus rien lire pour vous. Les demandes qu'il avait préparées et qui attendaient votre clic sont annulées.",
    attention: false,
  },
};

export function messageFin(fin) {
  const m = MESSAGES_FIN[fin.genre];
  return { titre: m.titre(fin.nom), texte: m.texte, attention: m.attention };
}

export const MESSAGE_INDISPONIBLE = {
  titre: "Cet assistant n'est pas disponible.",
  texte: "Il a peut-être été révoqué, être arrivé à échéance ou ne plus être autorisé pour votre profil. Choisissez-en un autre ou contactez l'informatique.",
};

export const MESSAGE_AUCUN_ASSISTANT = {
  titre: "Aucun assistant n'est disponible pour votre profil.",
  texte: "Demandez à l'informatique d'autoriser un assistant pour votre rôle (page Intégrations, jetons assistant).",
};

export const AVERTISSEMENT_ECRAN = "Ne partagez pas votre écran et ne le photographiez pas.";
