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

// Logique d'affichage du domaine Support et portail (Tickets, fiche ticket, Mes tickets, Mon materiel) : fonctions pures,
// testees par support.test.js. Les regles metier (transitions permises, droits, niveaux de securite) restent au serveur ;
// ici, des libelles, des choix de presentation et la validation des parametres d'adresse.
import { compter, libelleSecuriteTicket, libelleStatutTicket, libelleSuspicion } from "./format.js";

export const PIECES_JOINTES_MAX = 5;
export const FORMATS_PIECES_JOINTES = ".png,.jpg,.jpeg,.webp,.pdf,.txt,.log";

export const estFinal = (statut) => statut === "ferme" || statut === "annule";

// Actions de statut proposees sur une fiche : une seule principale par etat ; « confirmer » demande une confirmation avant
// un etat final sans retour (annulation). Le serveur reste juge de chaque transition.
const TRANSITIONS_INFORMATIQUE = {
  nouveau: [
    { statut: "en_cours", label: "Prendre en charge", principal: true },
    { statut: "annule", label: "Annuler le ticket…", confirmer: true },
  ],
  en_cours: [
    { statut: "resolu", label: "Marquer résolu", principal: true },
    { statut: "en_attente", label: "Mettre en attente" },
  ],
  en_attente: [{ statut: "en_cours", label: "Reprendre en cours", principal: true }],
  resolu: [
    { statut: "ferme", label: "Fermer définitivement", principal: true },
    { statut: "en_cours", label: "Réouvrir" },
  ],
};

const TRANSITIONS_PORTAIL = {
  nouveau: [{ statut: "annule", label: "Annuler le ticket…", confirmer: true }],
  resolu: [
    { statut: "ferme", label: "Confirmer la clôture", principal: true },
    { statut: "en_cours", label: "Réouvrir" },
  ],
};

export function transitionsTicket(statut, { portail = false } = {}) {
  return (portail ? TRANSITIONS_PORTAIL : TRANSITIONS_INFORMATIQUE)[statut] || [];
}

export const messageTransition = (statut) => `Statut passé à « ${libelleStatutTicket(statut)} ».`;

// Changements de niveau de securite proposes a l'informatique selon le niveau courant (aucune action sur un ticket clos).
const ACTIONS_SECURITE = {
  aucun: [{ niveau: "signale", label: "Signaler un événement de sécurité" }],
  signale: [{ niveau: "incident", label: "Escalader en incident" }, { niveau: "sans_suite", label: "Classer sans suite" }],
  incident: [{ niveau: "sans_suite", label: "Rétrograder sans suite" }, { niveau: "signale", label: "Rétrograder en signalé" }],
  sans_suite: [{ niveau: "signale", label: "Reprendre en signalé" }, { niveau: "incident", label: "Escalader en incident" }],
};

export const actionsSecurite = (niveau) => ACTIONS_SECURITE[niveau] || [];
export const messageNiveauSecurite = (niveau) => `Niveau de sécurité passé à « ${libelleSecuriteTicket(niveau)} ».`;
// Signale ou incident : le dossier demande une attention (cadre rouge de la carte, badge en ton danger).
export const securiteActive = (niveau) => niveau === "signale" || niveau === "incident";

// Suspicion de securite posee par l'analyse d'un mail (champ « suspicion_securite », reserve a l'informatique : absent de la
// reponse du portail). « ecartee » : l'informatique a verifie et ecarte ; la nature n'est alors plus conservee par le serveur.
export const MESSAGE_SUSPICION_ECARTEE = "Suspicion écartée.";

export function etatSuspicion(ticket) {
  const code = ticket?.suspicion_securite;
  if (!code || code === "aucune") return null;
  if (code === "ecartee") return { etat: "ecartee" };
  return { etat: "posee", code, libelle: libelleSuspicion(code) };
}

// Le bouton « Ecarter la suspicion » : une suspicion posee, sur un ticket encore ouvert (le serveur reste juge du droit).
export const peutEcarterSuspicion = (ticket) => etatSuspicion(ticket)?.etat === "posee" && !estFinal(ticket.statut);

// Texte de l'encadre de la fiche. L'API ne fournit ni la date ni l'auteur de l'ecartement : aucune date n'est affichee.
export function descriptionSuspicion(ticket) {
  const etat = etatSuspicion(ticket);
  if (!etat) return null;
  if (etat.etat === "ecartee") {
    return "Écartée par l'informatique. L'analyse du mail ne la posera plus sur ce ticket ni sur le reste de sa campagne.";
  }
  const base = "Posée par l'analyse automatique du mail.";
  if (estFinal(ticket.statut)) return `${base} Le ticket est clos.`;
  if (ticket.niveau_securite !== "aucun") return base;
  return `${base} Aucun niveau de sécurité n'est appliqué : qualifiez le ticket, ou écartez la suspicion si le mail est légitime.`;
}

// Duree lisible (delais de prise en charge et de resolution) : « 42 s », « 12 min », « 3 h 05 min ».
export function formatDuree(sec) {
  if (sec === null || sec === undefined || Number.isNaN(Number(sec))) return "-";
  if (sec < 60) return `${sec} s`;
  const min = Math.round(sec / 60);
  if (min < 60) return `${min} min`;
  return `${Math.floor(min / 60)} h ${String(min % 60).padStart(2, "0")} min`;
}

const versDate = (iso) => new Date(iso.endsWith("Z") ? iso : `${iso}Z`);

// Date UTC du serveur vers la valeur d'un champ datetime-local (heure locale).
export function versSaisieLocale(iso) {
  if (!iso) return "";
  const d = versDate(iso);
  if (Number.isNaN(d.getTime())) return "";
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

// Suivi indicatif du delai de 72 h (RGPD art. 33) depuis la decouverte d'une violation.
export function texteDelai72h(iso, maintenant = Date.now()) {
  if (!iso) return null;
  const d = versDate(iso);
  if (Number.isNaN(d.getTime())) return null;
  const heures = Math.round((d.getTime() + 72 * 3600 * 1000 - maintenant) / (3600 * 1000));
  return heures >= 0 ? `environ ${heures} h restantes` : "délai indicatif de 72 h dépassé";
}

// Campagne de mails identiques : un ticket qui en regroupe plusieurs (nb_mails vient du serveur, jamais calcule ici).
export const estCampagne = (ticket) => Number(ticket?.nb_mails) > 1;
export const libelleMails = (n) => compter(n, "mail");

// Precision sous « Securite a qualifier » : combien de ces tickets sont des campagnes, et leur nombre de mails.
export function texteCampagnesSecurite(compteurs) {
  const n = Number(compteurs?.securite_campagnes) || 0;
  if (n === 0) return null;
  const mails = Number(compteurs.securite_campagnes_mails) || 0;
  return n === 1 ? `dont 1 campagne de ${libelleMails(mails)}` : `dont ${n} campagnes (${libelleMails(mails)})`;
}

export const tailleFichier = (octets) => `${Math.max(1, Math.round((Number(octets) || 0) / 1024))} Kio`;

export const peutAjouterPieceJointe = (ticket) =>
  !estFinal(ticket.statut) && (ticket.pieces_jointes || []).length < PIECES_JOINTES_MAX;

// Identifiant d'un materiel (identifiant interne, sinon numero de serie, sinon numero technique).
export const identifiantMateriel = (a) => a.identifiant_interne || a.numero_serie || `n° ${a.id}`;
export const nomMateriel = (a) => [a.marque, a.modele].filter(Boolean).join(" ") || a.type || "Matériel";

// Mention d'un echange : public (vu du salarie) ou note interne de l'informatique (jamais envoyee au portail par le serveur).
export const mentionMessage = (c) => (c.interne
  ? { texte: "Note interne IT - invisible du salarié", ton: "attention" }
  : { texte: "Public", ton: "neutre" });

// Filtres de la liste des tickets vers le corps de POST /tickets/recherche (seuls les filtres remplis partent). Le terme,
// souvent un nom de salarie, reste dans le corps : jamais dans l'adresse, les journaux d'acces ni l'historique du navigateur.
export function corpsRechercheTickets({ statut, nature, criticite, securite, suspicion, q } = {}) {
  const corps = {};
  if (statut) corps.statut = statut;
  if (nature) corps.nature = nature;
  if (criticite) corps.criticite = criticite;
  if (securite) corps.niveau_securite = securite;
  if (suspicion) corps.suspicion_securite = suspicion;
  if (q && q.trim()) corps.q = q.trim();
  return corps;
}

// Filtre « Suspicion » de la liste (informatique) : « active » (hameconnage ou vol) est une valeur du serveur, jamais stockee ; les autres
// sont les etats stockes. Libelles courts : « Active » tient dans un champ de 180 px.
export const SUSPICIONS_FILTRE = [["active", "Active"], ["phishing", "Hameçonnage"], ["vol", "Vol"], ["ecartee", "Écartée"]];
const NIVEAUX_SECURITE_SANS_SUSPICION = ["incident", "sans_suite"];

// Une valeur de « Suspicion » avec « Incident » ou « Sans suite » : ces deux niveaux ne s'obtiennent que par la qualification, qui
// remplace la suspicion (tickets.py, changer_niveau_securite), donc la liste est toujours vide. « Signale » n'en fait pas partie :
// un ticket peut y arriver par sa nature en gardant sa suspicion. Sert a le dire sous l'etat vide, sans bloquer la combinaison.
export const filtresSansResultatPossible = ({ suspicion, securite } = {}) =>
  SUSPICIONS_FILTRE.some(([valeur]) => valeur === suspicion) && NIVEAUX_SECURITE_SANS_SUSPICION.includes(securite);

// Materiel a preselectionner depuis le lien « Signaler un problème » de Mon materiel (?asset=) : un identifiant entier,
// parmi le materiel affecte au salarie (GET /mon-espace/materiel). Sinon "" : le parametre est ignore sans message.
export function materielPreselectionne(param, materiel = []) {
  if (typeof param !== "string" || !/^[1-9][0-9]{0,15}$/.test(param)) return "";
  return (Array.isArray(materiel) ? materiel : []).some((a) => String(a.id) === param) ? param : "";
}
