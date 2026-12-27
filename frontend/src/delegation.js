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
import { t, tn } from "./i18n.js";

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

// Seuils d'annonce adaptes a la duree reglee (jamais un seuil >= duree totale, ex. 10 min pour une delegation de 5 min).
export function seuilsAnnonceSecondes(dureeMin = DUREE_DELEGATION_MIN) {
  const totalSec = Math.max(1, Number(dureeMin) || DUREE_DELEGATION_MIN) * 60;
  return SEUILS_ANNONCE_SECONDES.filter((s) => s < totalSec);
}

// Seuil "fin proche" adapte : 5 min par defaut, 1 min si la delegation dure 5 min au plus.
export function seuilProcheSecondes(dureeMin = DUREE_DELEGATION_MIN) {
  const d = Math.max(1, Number(dureeMin) || DUREE_DELEGATION_MIN);
  return d <= 5 ? 60 : PROCHE_SECONDES;
}

// Seuil franchi entre deux lectures du temps restant (le plus urgent si plusieurs), en minutes ; null si aucun.
export function seuilFranchi(avantSecondes, apresSecondes, dureeMin = DUREE_DELEGATION_MIN) {
  if (avantSecondes == null) return null;
  const franchis = seuilsAnnonceSecondes(dureeMin).filter((s) => avantSecondes > s && apresSecondes <= s);
  return franchis.length ? Math.min(...franchis) / 60 : null;
}

export function phraseSeuil(minutes, nomAssistant) {
  return tn("parcours.delegation.seuil", minutes, { nom: nomAssistant });
}

// Temps restant lisible : "24 min 10 s", "45 s".
export function tempsRestant(secondes) {
  const s = Math.max(0, Math.floor(secondes));
  const minutes = Math.floor(s / 60);
  return minutes > 0 ? `${minutes} min ${String(s % 60).padStart(2, "0")} s` : `${s} s`;
}

// Part du temps restant sur la duree maximale (barre de progression), bornee a 0..100.
export function partRestante(secondes, dureeMin = DUREE_DELEGATION_MIN) {
  const totalSec = Math.max(1, Number(dureeMin) || DUREE_DELEGATION_MIN) * 60;
  return Math.min(100, Math.max(0, Math.round((secondes / totalSec) * 100)));
}

// A l'ouverture, une fin nettement avant la duree pleine est celle de la session (le serveur ne raccourcit que pour cette raison).
export function limiteeParLaSession(expireLe, maintenantMs, dureeMin = DUREE_DELEGATION_MIN) {
  const totalSec = Math.max(1, Number(dureeMin) || DUREE_DELEGATION_MIN) * 60;
  const marge = Math.min(MARGE_SESSION_SECONDES, Math.floor(totalSec / 3));
  const restant = secondesRestantes(expireLe, maintenantMs);
  return restant < totalSec - marge;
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
  expiree: { titre: "parcours.delegation.fin_expiree_titre", texte: "parcours.delegation.fin_expiree_texte", attention: false },
  coupee: { titre: "parcours.delegation.fin_coupee_titre", texte: "parcours.delegation.fin_coupee_texte", attention: true },
  terminee: { titre: "parcours.delegation.fin_terminee_titre", texte: "parcours.delegation.fin_terminee_texte", attention: false },
};

export function messageFin(fin, dureeMin = DUREE_DELEGATION_MIN) {
  const m = MESSAGES_FIN[fin.genre];
  return {
    titre: t(m.titre, { nom: fin.nom }),
    texte: t(m.texte, { minutes: dureeMin }),
    attention: m.attention,
  };
}

export const MESSAGE_INDISPONIBLE = {
  get titre() { return t("parcours.delegation.indisponible_titre"); },
  get texte() { return t("parcours.delegation.indisponible_texte"); },
};

export const MESSAGE_AUCUN_ASSISTANT = {
  get titre() { return t("parcours.delegation.aucun_titre"); },
  get texte() { return t("parcours.delegation.aucun_texte"); },
};

export const avertissementEcran = () => t("parcours.delegation.avertissement_ecran");
