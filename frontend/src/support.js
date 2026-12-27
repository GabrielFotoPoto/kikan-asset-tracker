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
import { formaterNombre, libelleSecuriteTicket, libelleStatutTicket, libelleSuspicion } from "./format.js";
import { t, tn } from "./i18n.js";

export const PIECES_JOINTES_MAX_DEFAUT = 5;
export const FORMATS_PIECES_JOINTES = ".png,.jpg,.jpeg,.webp,.pdf,.txt,.log";

export const estFinal = (statut) => statut === "ferme" || statut === "annule";

// Actions de statut proposees sur une fiche : une seule principale par etat ; « confirmer » demande une confirmation avant
// un etat final sans retour (annulation). Le serveur reste juge de chaque transition.
const TRANSITIONS_INFORMATIQUE = {
  nouveau: [
    { statut: "en_cours", cle: "tickets.transition.prendre_en_charge", principal: true },
    { statut: "annule", cle: "tickets.transition.annuler", confirmer: true },
  ],
  en_cours: [
    { statut: "resolu", cle: "tickets.transition.marquer_resolu", principal: true },
    { statut: "en_attente", cle: "tickets.transition.mettre_en_attente" },
  ],
  en_attente: [{ statut: "en_cours", cle: "tickets.transition.reprendre", principal: true }],
  resolu: [
    { statut: "ferme", cle: "tickets.transition.fermer_definitivement", principal: true },
    { statut: "en_cours", cle: "tickets.transition.reouvrir" },
  ],
};

const TRANSITIONS_PORTAIL = {
  nouveau: [{ statut: "annule", cle: "tickets.transition.annuler", confirmer: true }],
  resolu: [
    { statut: "ferme", cle: "tickets.transition.confirmer_cloture", principal: true },
    { statut: "en_cours", cle: "tickets.transition.reouvrir" },
  ],
};

export function transitionsTicket(statut, { portail = false } = {}) {
  const liste = (portail ? TRANSITIONS_PORTAIL : TRANSITIONS_INFORMATIQUE)[statut] || [];
  return liste.map(({ cle, ...reste }) => ({ ...reste, label: t(cle) }));
}

export const messageTransition = (statut) => t("tickets.transition.message", { statut: libelleStatutTicket(statut) });

// Changements de niveau de securite proposes a l'informatique selon le niveau courant (aucune action sur un ticket clos).
const ACTIONS_SECURITE = {
  aucun: [{ niveau: "signale", cle: "tickets.securite.action.signaler" }],
  signale: [{ niveau: "incident", cle: "tickets.securite.action.escalader" }, { niveau: "sans_suite", cle: "tickets.securite.action.classer_sans_suite" }],
  incident: [{ niveau: "sans_suite", cle: "tickets.securite.action.retrograder_sans_suite" }, { niveau: "signale", cle: "tickets.securite.action.retrograder_signale" }],
  sans_suite: [{ niveau: "signale", cle: "tickets.securite.action.reprendre_signale" }, { niveau: "incident", cle: "tickets.securite.action.escalader" }],
};

export const actionsSecurite = (niveau) => (ACTIONS_SECURITE[niveau] || []).map(({ cle, ...reste }) => ({ ...reste, label: t(cle) }));
export const messageNiveauSecurite = (niveau) => t("tickets.securite.message_niveau", { niveau: libelleSecuriteTicket(niveau) });
// Signale ou incident : le dossier demande une attention (cadre rouge de la carte, badge en ton danger).
export const securiteActive = (niveau) => niveau === "signale" || niveau === "incident";

// Suspicion de securite posee par l'analyse d'un mail (champ « suspicion_securite », reserve a l'informatique : absent de la
// reponse du portail). « ecartee » : l'informatique a verifie et ecarte ; la nature n'est alors plus conservee par le serveur.
export const MESSAGE_SUSPICION_ECARTEE = "Suspicion écartée.";
export const messageSuspicionEcartee = () => t("tickets.suspicion.msg_ecartee");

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
    return t("tickets.suspicion.desc_ecartee");
  }
  if (estFinal(ticket.statut)) return t("tickets.suspicion.desc_auto_clos");
  if (ticket.niveau_securite !== "aucun") return t("tickets.suspicion.desc_auto");
  return t("tickets.suspicion.desc_auto_a_qualifier");
}

// Duree lisible (delais de prise en charge et de resolution) : « 42 s », « 12 min », « 3 h 05 min ».
export function formatDuree(sec) {
  if (sec === null || sec === undefined || Number.isNaN(Number(sec))) return "-";
  if (sec < 60) return t("tickets.duree.sec", { n: sec });
  const min = Math.round(sec / 60);
  if (min < 60) return t("tickets.duree.min", { n: min });
  return t("tickets.duree.heure_min", { h: Math.floor(min / 60), m: String(min % 60).padStart(2, "0") });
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
  return heures >= 0 ? t("tickets.securite.delai_restant", { heures }) : t("tickets.securite.delai_depasse");
}

// Campagne de mails identiques : un ticket qui en regroupe plusieurs (nb_mails vient du serveur, jamais calcule ici).
export const estCampagne = (ticket) => Number(ticket?.nb_mails) > 1;
// Mail sans salarie correspondant : a ne pas confondre avec un ticket interne de l'informatique.
export const expediteurInconnu = (ticket) => ticket?.canal === "email" && !ticket.user_id;
export const libelleMails = (n) => tn("tickets.campagne.mails", Number(n) || 0);

// Precision sous « Securite a qualifier » : combien de ces tickets sont des campagnes, et leur nombre de mails.
export function texteCampagnesSecurite(compteurs) {
  const n = Number(compteurs?.securite_campagnes) || 0;
  if (n === 0) return null;
  const mails = Number(compteurs.securite_campagnes_mails) || 0;
  return tn("tickets.campagne.dont", n, { mails: libelleMails(mails) });
}

export const tailleFichier = (octets) => t("tickets.pj.taille_kio", { n: Math.max(1, Math.round((Number(octets) || 0) / 1024)) });

export const maxPiecesJointes = (ticket) => {
  const n = Number(ticket?.pj_max_par_ticket);
  return Number.isInteger(n) && n >= 1 ? n : PIECES_JOINTES_MAX_DEFAUT;
};

export const peutAjouterPieceJointe = (ticket) =>
  !estFinal(ticket.statut) && (ticket.pieces_jointes || []).length < maxPiecesJointes(ticket);

// Identifiant d'un materiel (identifiant interne, sinon numero de serie, sinon numero technique).
export const identifiantMateriel = (a) => a.identifiant_interne || a.numero_serie || t("tickets.materiel.numero", { id: a.id });
export const nomMateriel = (a) => [a.marque, a.modele].filter(Boolean).join(" ") || a.type || t("tickets.materiel.defaut");

// Mention d'un echange : public (vu du salarie) ou note interne de l'informatique (jamais envoyee au portail par le serveur).
export const mentionMessage = (c) => (c.interne
  ? { texte: t("tickets.message.interne"), ton: "attention" }
  : { texte: t("tickets.message.public"), ton: "neutre" });

// Filtres de la liste des tickets vers le corps de POST /tickets/recherche (seuls les filtres remplis partent). Le terme,
// souvent un nom de salarie, reste dans le corps : jamais dans l'adresse, les journaux d'acces ni l'historique du navigateur.
export function corpsRechercheTickets({ statut, nature, criticite, securite, suspicion, type_ticket, q, limit, offset } = {}) {
  const corps = {};
  if (statut) corps.statut = statut;
  if (nature) corps.nature = nature;
  if (criticite) corps.criticite = criticite;
  if (securite) corps.niveau_securite = securite;
  if (suspicion) corps.suspicion_securite = suspicion;
  if (type_ticket) corps.type_ticket = type_ticket;
  if (q && q.trim()) corps.q = q.trim();
  if (limit !== undefined) corps.limit = limit;
  if (offset !== undefined) corps.offset = offset;
  return corps;
}

// Numero de page valide (>= 1) pour eviter un decalage negatif envoye a l'API depuis une adresse modifiee a la main.
export const pageValide = (page) => Math.max(1, Math.floor(Number(page)) || 1);

// Adresse de GET /tickets paginee (portail salarie).
export function urlListeTickets({ limit, offset } = {}) {
  const p = new URLSearchParams();
  if (limit !== undefined) p.set("limit", String(limit));
  if (offset !== undefined) p.set("offset", String(offset));
  const qs = p.toString();
  return qs ? `/tickets?${qs}` : "/tickets";
}

// Si la page demandee depasse la derniere page existante (ex. ?page=99), renvoie cette derniere page pour rediriger
// plutot que d'afficher une liste vide ; sinon null.
export function dernierePageDepassee(total, page, taille) {
  if (!total || total <= 0) return null;
  const derniere = Math.max(1, Math.ceil(total / taille));
  return page > derniere ? derniere : null;
}

// Filtre « Suspicion » de la liste (informatique) : « active » (hameconnage ou vol) est une valeur du serveur, jamais stockee ; les autres
// sont les etats stockes. Libelles courts : « Active » tient dans un champ de 180 px.
const paireSuspicion = (code, cle) => ({
  0: code,
  get 1() { return t(cle); },
  length: 2,
  *[Symbol.iterator]() { yield code; yield t(cle); },
});
export const SUSPICIONS_FILTRE = [
  paireSuspicion("active", "tickets.suspicion.filtre_active"),
  paireSuspicion("phishing", "tickets.suspicion.filtre_phishing"),
  paireSuspicion("vol", "tickets.suspicion.filtre_vol"),
  paireSuspicion("ecartee", "tickets.suspicion.filtre_ecartee"),
];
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

// Lien d'un avis, pret a cliquer, ou null s'il ne respecte pas la regle du serveur (correctifs.valider_lien). Controle sans new URL,
// qui normalise (barres obliques inverses, sauts de ligne) avant de lire ; seuls les espaces ordinaires des bords sont retires.
export function lienHttps(lien) {
  const brut = lien || "";
  const propre = brut.replace(/^ +| +$/g, "");
  const valide = [...brut].length <= 500 && !/[\s\\\p{C}]/u.test(propre) && /^https:\/\/[^/?#@]+([/?#]|$)/i.test(propre)
    && URL.canParse(propre);
  return valide ? propre : null;
}

// Suivi de correctif : libelle court (« 10 jours restants », « Delai tenu », « Resolu avec 3 jours de retard ») et ton du badge.
export function texteEcheanceCorrectif(correctif, statut) {
  if (!correctif || !correctif.actif || statut === "annule") return null;
  const j = Number(correctif.jours_restants);
  if (Number.isNaN(j)) return null;
  if (statut === "resolu" || statut === "ferme") {
    if (j >= 0) return t("tickets.correctif.delai_tenu");
    return tn(statut === "ferme" ? "tickets.correctif.ferme_retard" : "tickets.correctif.resolu_retard", Math.abs(j));
  }
  if (j < 0) return tn("tickets.correctif.depasse", Math.abs(j));
  if (j === 0) return t("tickets.correctif.aujourdhui");
  return tn("tickets.correctif.jours_restants", j);
}

export function tonEcheanceCorrectif(correctif, statut) {
  if (!correctif || !correctif.actif || statut === "annule") return "neutre";
  const j = Number(correctif.jours_restants);
  if (statut === "resolu" || statut === "ferme") return j < 0 ? "danger" : "ok";
  if (j < 0) return "danger";
  if (j <= Number(correctif.alerte_avant_jours ?? 0)) return "attention";
  return "info";
}

export function delaiAppliqueCorrectif(correctif) {
  if (!correctif) return null;
  return (correctif.importance_choisie === "moyenne" || correctif.importance_choisie === "faible")
    ? correctif.delai_long_jours
    : correctif.delai_court_jours;
}

// Import CERT-FR. Les identifiants viennent d'un contenu distant : seul un identifiant bien forme devient un lien.
export function lienCve(cve) {
  return /^CVE-\d{4}-\d{4,}$/.test(cve) ? `https://www.cve.org/CVERecord?id=${cve}` : null;
}

export const HOTE_CERTFR_DEFAUT = "cert.cyber.gouv.fr";
export const SEUIL_CVES_VISIBLES = 50;
const ANCIEN_PLAFOND_AVIS = 200;
const CHAMPS_TOTAUX_AVIS = new Set(["cves_total", "produits_total"]);

export const estChampTotalAvis = (champ) => CHAMPS_TOTAUX_AVIS.has(champ);

export const estMajTotauxSeule = (differences) =>
  Array.isArray(differences) && differences.length > 0
  && differences.every((d) => estChampTotalAvis(d.champ) && (d.avant === null || d.avant === undefined || d.avant === ""));

export function libelleValeurDifference(champ, valeur) {
  if (valeur === null || valeur === undefined || valeur === "") {
    return t(estChampTotalAvis(champ) ? "tickets.certfr.non_enregistre" : "tickets.certfr.non_fourni");
  }
  if (estChampTotalAvis(champ) && /^\d+$/.test(String(valeur))) {
    return formaterNombre(Number(valeur));
  }
  return String(valeur);
}

// Indique si une liste d'avis (CVE ou produits) est connue tronquee ou potentiellement tronquee (ancienne copie a 200).
export function avisIncomplet(gardes, total) {
  if (typeof total === "number" && total > gardes) {
    return { etat: "tronque", gardes, total };
  }
  if (total == null && gardes === ANCIEN_PLAFOND_AVIS) {
    return { etat: "peut_etre_incomplet" };
  }
  return null;
}

const texteElementAvis = (e) => (typeof e === "string" ? e
  : [e.date_publication ?? e.date, e.titre ?? e.description, e.url].filter(Boolean).join(" - "));

// Ce qui change entre la copie gardee et l'avis relu : elements ajoutes et retires d'une liste, avant et apres d'un texte.
export function differencesAvis(differences) {
  return differences.map(({ champ, avant, apres }) => {
    if (!Array.isArray(avant) && !Array.isArray(apres)) return { champ, liste: false, avant: avant ?? "", apres: apres ?? "" };
    const anciens = (avant ?? []).map(texteElementAvis);
    const nouveaux = (apres ?? []).map(texteElementAvis);
    const ensembleAnciens = new Set(anciens);
    const ensembleNouveaux = new Set(nouveaux);
    return {
      champ, liste: true,
      ajoutes: nouveaux.filter((e) => !ensembleAnciens.has(e)),
      retires: anciens.filter((e) => !ensembleNouveaux.has(e)),
    };
  });
}

export function testRequisHoteCertFr({ saisi, enregistre, teste }) {
  const hote = saisi.trim().toLowerCase();
  return hote !== enregistre && hote !== HOTE_CERTFR_DEFAUT && hote !== teste;
}

export function codeErreur(ex) {
  try {
    return JSON.parse(ex.message)?.code ?? null;
  } catch {
    return null;
  }
}
