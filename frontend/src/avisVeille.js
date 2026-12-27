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

// Vue « Avis a valider » de la veille CERT-FR (lot 9c) : textes et regles sans JSX, verifies par node --test.
import { formaterDate, formaterDateHeure, libelleStatutTicket } from "./format.js";
import { t, tn } from "./i18n.js";

const HEURE_MS = 60 * 60 * 1000;
const JOUR_MS = 24 * 60 * 60 * 1000;

// Durees reglables : memes bornes que le serveur, qui les controle.
export const DUREES_VEILLE = [
  { cle: "correctif_veille_intervalle_heures", defaut: 6, min: 1, max: 24 },
  { cle: "correctif_veille_alerte_heures", defaut: 48, min: 24, max: 168 },
  { cle: "correctif_veille_conservation_jours", defaut: 90, min: 30, max: 365 },
];

// Conserver moins longtemps efface des avis : l'ecran le fait confirmer.
export const conservationReduite = (enregistre, saisie) =>
  saisie.correctif_veille_conservation_jours < enregistre.correctif_veille_conservation_jours;

// Une duree inchangee depuis le chargement n'est pas renvoyee : elle annulerait le reglage fait depuis une autre page.
export const sansDureesInchangees = (enregistre, saisie) => Object.fromEntries(Object.entries(saisie)
  .filter(([cle, valeur]) => !DUREES_VEILLE.some((duree) => duree.cle === cle) || valeur !== enregistre[cle]));

function estErreurBaisseConservation(ex) {
  if (!ex || ex.status !== 409) return false;
  try { return JSON.parse(ex.message).code === "baisse_conservation_confirmation_requise"; } catch { return false; }
}

// Seuls les reglages modifies de la carte correctifs/veille sont envoyes (y compris les mots suivis normalises).
export function sansReglagesCorrectifsInchanges(enregistre, saisie) {
  const corps = {};
  for (const [cle, valeur] of Object.entries(saisie)) {
    if (cle === "correctif_veille_mots") {
      const avant = motsSaisis(enregistre?.[cle] ?? "");
      const apres = motsSaisis(valeur ?? "");
      if (avant.length !== apres.length || avant.some((m, i) => m !== apres[i])) {
        corps[cle] = apres;
      }
      continue;
    }
    if (valeur !== enregistre?.[cle]) corps[cle] = valeur;
  }
  return corps;
}

const MAX_REPRISES_VEILLE = 5;

// Enregistre les seuls reglages modifies de la veille CERT-FR. En cas de baisse de la conservation
// (locale ou concurrente refusee par le serveur en 409), relit la valeur actuelle et fait confirmer avant d'ecrire.
export async function enregistrerCorrectifsVeille({ enregistre, saisie, lireServeur, confirmerBaisse, envoyer }) {
  const corps = sansReglagesCorrectifsInchanges(enregistre, saisie);
  if (Object.keys(corps).length === 0) return { enregistre: false, annule: false, maj: null };
  if (!("correctif_veille_conservation_jours" in corps)) {
    const maj = await envoyer(corps);
    return { enregistre: true, annule: false, maj };
  }
  const cible = corps.correctif_veille_conservation_jours;
  let envoi = { ...corps };
  let refLocale = Number(enregistre?.correctif_veille_conservation_jours);
  let forcerConfirmation = Number.isFinite(refLocale) && cible < refLocale;

  for (let essai = 0; essai < MAX_REPRISES_VEILLE; essai += 1) {
    if (forcerConfirmation) {
      const frais = await lireServeur();
      const avant = Number(frais.correctif_veille_conservation_jours);
      if (Number.isFinite(avant) && cible < avant) {
        const base = tn("parametrage.tickets.veille_conservation_confirmer", cible);
        const changeEntreTemps = avant !== refLocale;
        const message = changeEntreTemps
          ? `${base} ${t("parametrage.tickets.veille_conservation_actuelle", { avant })}`
          : base;
        const ok = await confirmerBaisse({ avant, apres: cible, changeEntreTemps, message });
        if (!ok) return { enregistre: false, annule: true, maj: frais };
        envoi = { ...corps, correctif_veille_conservation_jours_actuelle: avant };
        refLocale = avant;
      } else {
        envoi = { ...corps };
      }
      forcerConfirmation = false;
    }
    try {
      const maj = await envoyer(envoi);
      return { enregistre: true, annule: false, maj };
    } catch (ex) {
      if (!estErreurBaisseConservation(ex) || essai + 1 >= MAX_REPRISES_VEILLE) throw ex;
      forcerConfirmation = true;
    }
  }
  return { enregistre: false, annule: false, maj: null };
}

const prochaineLecture = (veille) =>
  new Date(new Date(veille.derniere_lecture).getTime() + veille.intervalle_heures * HEURE_MS);

const MOTIFS = {
  redirection: "adresse_changee", introuvable: "adresse_changee",
  format_inattendu: "format", type_non_json: "format", trop_volumineux: "format", json_invalide: "format",
  adresse_refusee: "adresse_refusee", hote_invalide: "adresse_refusee",
};

export const motifEchecVeille = (code) => (Object.hasOwn(MOTIFS, code) ? MOTIFS[code] : "injoignable");

// Produits suivis saisis en un champ ; le serveur controle leur nombre et leur longueur.
export const motsSaisis = (texte) => texte.split(/[,;\r\n]/).map((mot) => mot.trim()).filter(Boolean);

// Message apres « Créer le ticket ». Un ticket existant ferme ou sorti du suivi ne traite peut-etre plus la faille.
export function messageTicket({ reference: ticket, echeance, statut, suivi_actif: suivi }, reference) {
  if (!suivi) return { attention: true, texte: t("tickets.avis.ticket_hors_suivi", { reference, ticket, statut: libelleStatutTicket(statut) }) };
  if (statut === "ferme") return { attention: true, texte: t("tickets.avis.ticket_ferme", { reference, ticket }) };
  return { attention: false, texte: t("tickets.avis.ticket_suit", { reference, ticket, date: formaterDate(echeance) }) };
}

// La vue n'existe que si la veille tourne ou s'il reste des avis a traiter ou a retablir.
export const avisDisponible = ({ active, aValider, ecartes }) => Boolean(active || aValider > 0 || ecartes > 0);

// `disponible` vaut null tant que le serveur n'a pas repondu : l'adresse demandee est alors suivie.
export const vueTickets = (demandee, disponible) => (demandee === "avis" && disponible !== false ? "avis" : "tickets");

const dateEtHeure = (iso) => {
  const [date, heure] = formaterDateHeure(iso).split(" ");
  return { date, heure };
};

export function enteteLecture(veille, maintenant = new Date()) {
  if (!veille.active || veille.erreur) return null;
  if (!veille.derniere_lecture) return t("tickets.avis.premiere_lecture");
  const { date, heure } = dateEtHeure(veille.derniere_lecture);
  const suivante = prochaineLecture(veille);
  const prochaine = dateEtHeure(suivante.toISOString()).heure;
  const aujourdhui = date === dateEtHeure(maintenant.toISOString()).date;
  return aujourdhui ? t("tickets.avis.derniere_aujourdhui", { heure, prochaine })
    : t("tickets.avis.derniere_le", { date, heure, prochaine });
}

// Un reglage change ne filtre qu'a la lecture suivante ; son heure n'est annoncee que si elle est a venir.
export function textePriseEnCompte(veille, maintenant = new Date()) {
  if (!veille?.active) return null;
  const suivante = !veille.erreur && veille.derniere_lecture && prochaineLecture(veille);
  if (!suivante || suivante <= maintenant) return t("tickets.avis.prise_en_compte");
  return t("tickets.avis.prise_en_compte_vers", { heure: dateEtHeure(suivante.toISOString()).heure });
}

export function alerteLecture(veille, maintenant = new Date()) {
  if (!veille.active || !veille.erreur) return null;
  const motif = t(`tickets.avis.echec.${motifEchecVeille(veille.erreur)}`);
  if (!veille.derniere_lecture) {
    return { titre: t("tickets.avis.echec_recent", { motif }), derniere: t("tickets.avis.jamais_reussie") };
  }
  const jours = Math.floor((maintenant - new Date(veille.derniere_lecture)) / JOUR_MS);
  return {
    titre: jours > 0 ? tn("tickets.avis.echec_depuis", jours, { motif }) : t("tickets.avis.echec_recent", { motif }),
    derniere: t("tickets.avis.derniere_reussie", dateEtHeure(veille.derniere_lecture)),
  };
}

export function texteNonLus(nonLus) {
  if (!nonLus?.nombre) return null;
  const { nombre, references, au_moins: auMoins } = nonLus;
  const liste = references.join(", ") + (nombre > references.length ? "…" : "");
  const texte = tn("tickets.avis.non_lus", nombre, { references: liste }).replace(/…\.$/, "…");
  return auMoins ? t("tickets.avis.non_lus_au_moins", { texte }) : texte;
}

export const rangApresRetrait = (rang, restants) => (restants > 0 ? Math.min(Math.max(rang, 0), restants - 1) : null);
