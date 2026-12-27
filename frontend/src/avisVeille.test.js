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

import assert from "node:assert/strict";
import test from "node:test";
import {
  alerteLecture, avisDisponible, enteteLecture, messageTicket, motifEchecVeille, motsSaisis, rangApresRetrait, texteNonLus, textePriseEnCompte,
  vueTickets, DUREES_VEILLE, conservationReduite, enregistrerCorrectifsVeille, sansDureesInchangees, sansReglagesCorrectifsInchanges,
} from "./avisVeille.js";

const MAINTENANT = new Date(2026, 11, 22, 12, 0);
const iso = (jour, heure, minute = 0) => new Date(2026, 11, jour, heure, minute).toISOString();

test("la vue des avis existe si la veille est active ou s'il reste des avis, a valider ou ecartes", () => {
  assert.equal(avisDisponible({ active: true, aValider: 0, ecartes: 0 }), true);
  assert.equal(avisDisponible({ active: false, aValider: 1, ecartes: 0 }), true);
  assert.equal(avisDisponible({ active: false, aValider: 0, ecartes: 1 }), true);
  assert.equal(avisDisponible({ active: false, aValider: 0, ecartes: 0 }), false);
});

test("vue demandee par l'adresse : avis tant que sa disponibilite n'est pas connue ou vraie, sinon tickets", () => {
  assert.equal(vueTickets("avis", null), "avis");
  assert.equal(vueTickets("avis", true), "avis");
  assert.equal(vueTickets("avis", false), "tickets");
  assert.equal(vueTickets(null, true), "tickets");
  assert.equal(vueTickets("correctifs", true), "tickets");
});

test("entete de lecture : derniere lecture et prochaine six heures apres", () => {
  const veille = { active: true, erreur: null, derniere_lecture: iso(22, 8, 10), intervalle_heures: 6 };
  assert.equal(enteteLecture(veille, MAINTENANT), "Dernière lecture aujourd'hui à 08:10. Prochaine vers 14:10.");
  assert.equal(enteteLecture({ ...veille, derniere_lecture: iso(20, 8, 10) }, MAINTENANT),
    "Dernière lecture le 20/12/2026 à 08:10. Prochaine vers 14:10.");
});

test("entete de lecture : rien a dire en echec ou veille inactive, attente avant la premiere lecture", () => {
  assert.equal(enteteLecture({ active: false, erreur: null, derniere_lecture: iso(22, 8), intervalle_heures: 6 }, MAINTENANT), null);
  assert.equal(enteteLecture({ active: true, erreur: "injoignable", derniere_lecture: iso(19, 8) }, MAINTENANT), null);
  assert.equal(enteteLecture({ active: true, erreur: null, derniere_lecture: null }, MAINTENANT),
    "Première lecture dans les prochaines minutes.");
});

test("motif d'echec en clair pour chaque code du serveur, jamais le code brut", () => {
  for (const code of ["delai_depasse", "injoignable", "erreur_http"]) assert.equal(motifEchecVeille(code), "injoignable");
  for (const code of ["redirection", "introuvable"]) assert.equal(motifEchecVeille(code), "adresse_changee");
  for (const code of ["format_inattendu", "type_non_json", "trop_volumineux", "json_invalide"]) assert.equal(motifEchecVeille(code), "format");
  for (const code of ["adresse_refusee", "hote_invalide"]) assert.equal(motifEchecVeille(code), "adresse_refusee");
  assert.equal(motifEchecVeille("inconnu"), "injoignable");
});

test("alerte de lecture : motif, anciennete et derniere lecture reussie", () => {
  assert.equal(alerteLecture({ active: true, erreur: null }, MAINTENANT), null);
  assert.equal(alerteLecture({ active: false, erreur: "injoignable" }, MAINTENANT), null);
  assert.deepEqual(alerteLecture({ active: true, erreur: "injoignable", derniere_lecture: iso(19, 8, 10) }, MAINTENANT), {
    titre: "Le CERT-FR ne répond pas depuis 3 jours.", derniere: "Dernière lecture réussie le 19/12/2026 à 08:10.",
  });
  assert.deepEqual(alerteLecture({ active: true, erreur: "format_inattendu", derniere_lecture: null }, MAINTENANT), {
    titre: "La réponse du CERT-FR a été rejetée (format ou taille).", derniere: "Aucune lecture réussie pour l'instant.",
  });
});

test("numeros peut-etre non lus : nombre et references, « au moins » quand le decompte est incomplet", () => {
  assert.equal(texteNonLus({ nombre: 0, references: [] }), null);
  assert.equal(texteNonLus({ nombre: 1, references: ["CERTFR-2026-AVI-9002"] }),
    "1 avis n'a peut-être pas été lu : CERTFR-2026-AVI-9002.");
  assert.equal(texteNonLus({ nombre: 8, au_moins: true, references: ["CERTFR-2026-AVI-9002", "CERTFR-2026-AVI-9003"] }),
    "Au moins 8 avis n'ont peut-être pas été lus : CERTFR-2026-AVI-9002, CERTFR-2026-AVI-9003…");
});

test("apres un retrait, le focus va a la ligne suivante, sinon a la derniere, sinon au titre", () => {
  assert.equal(rangApresRetrait(0, 2), 0);
  assert.equal(rangApresRetrait(2, 2), 1);
  assert.equal(rangApresRetrait(0, 0), null);
});

test("ticket deja existant : ferme ou sorti du suivi, le message le dit et passe en attention", () => {
  const reponse = { reference: "TKT-2026-0007", echeance: "2027-01-05", statut: "nouveau", suivi_actif: true };
  const avis = "CERTFR-2026-AVI-990001";
  const suivi = messageTicket(reponse, avis);
  assert.equal(suivi.attention, false);
  assert.match(suivi.texte, /suivi par le ticket TKT-2026-0007. Échéance le 05\/01\/2027/);
  const ferme = messageTicket({ ...reponse, statut: "ferme" }, avis);
  assert.equal(ferme.attention, true);
  assert.match(ferme.texte, /TKT-2026-0007, déjà fermé : aucun nouveau ticket/);
  const sorti = messageTicket({ ...reponse, statut: "en_cours", suivi_actif: false }, avis);
  assert.equal(sorti.attention, true);
  assert.match(sorti.texte, /TKT-2026-0007 \(En cours\), sorti du suivi des correctifs : aucun nouveau ticket/);
});

test("produits suivis : mots séparés par des virgules, blancs et vides retirés", () => {
  assert.deepEqual(motsSaisis(" produit demo a,produit demo b , ,"), ["produit demo a", "produit demo b"]);
  assert.deepEqual(motsSaisis("  "), []);
});

test("produits suivis : points-virgules et retours à la ligne séparent aussi les mots", () => {
  assert.deepEqual(motsSaisis("exchange; fortinet\nproxmox"), ["exchange", "fortinet", "proxmox"]);
});

test("produits suivis : un changement est annoncé pour la prochaine lecture", () => {
  const veille = { active: true, erreur: null, derniere_lecture: "2026-12-22T07:00:00Z", intervalle_heures: 6 };
  const avant = new Date("2026-12-22T09:00:00Z");
  assert.match(textePriseEnCompte(veille, avant), /^Pris en compte à la prochaine lecture, vers \d\d:00\.$/);
  const sansHeure = "Pris en compte à la prochaine lecture.";
  assert.equal(textePriseEnCompte({ ...veille, derniere_lecture: null }, avant), sansHeure);
  assert.equal(textePriseEnCompte({ ...veille, erreur: "injoignable" }, avant), sansHeure);
  assert.equal(textePriseEnCompte(veille, new Date("2026-12-22T14:00:00Z")), sansHeure);
  assert.equal(textePriseEnCompte({ ...veille, active: false }, avant), null);
  assert.equal(textePriseEnCompte(null, avant), null);
});

test("la prochaine lecture annoncee suit l'intervalle regle", () => {
  const veille = { active: true, erreur: null, derniere_lecture: iso(22, 8, 10), intervalle_heures: 2 };
  assert.equal(enteteLecture(veille, MAINTENANT), "Dernière lecture aujourd'hui à 08:10. Prochaine vers 10:10.");
});

test("les durees de la veille : valeurs par defaut et bornes affichees", () => {
  assert.deepEqual(DUREES_VEILLE.map((d) => [d.cle, d.defaut, d.min, d.max]), [
    ["correctif_veille_intervalle_heures", 6, 1, 24],
    ["correctif_veille_alerte_heures", 48, 24, 168],
    ["correctif_veille_conservation_jours", 90, 30, 365],
  ]);
});

test("seule une conservation reduite demande confirmation", () => {
  const enregistre = { correctif_veille_conservation_jours: 90 };
  assert.equal(conservationReduite(enregistre, { correctif_veille_conservation_jours: 30 }), true);
  assert.equal(conservationReduite(enregistre, { correctif_veille_conservation_jours: 90 }), false);
  assert.equal(conservationReduite(enregistre, { correctif_veille_conservation_jours: 120 }), false);
});

test("seules les durees modifiees sont envoyees : une page ancienne n'annule pas le reglage d'une autre", () => {
  const lu = { correctif_delai_court_jours: 14, correctif_veille_intervalle_heures: 6,
    correctif_veille_alerte_heures: 48, correctif_veille_conservation_jours: 90 };
  assert.deepEqual(sansDureesInchangees(lu, { ...lu, correctif_delai_court_jours: 10 }), { correctif_delai_court_jours: 10 });
  assert.deepEqual(sansDureesInchangees(lu, { ...lu, correctif_veille_intervalle_heures: 12 }),
    { correctif_delai_court_jours: 14, correctif_veille_intervalle_heures: 12 });
});

test("veille C2 : sansReglagesCorrectifsInchanges n'envoie que les champs modifies de la carte", () => {
  const lu = {
    correctif_delai_court_jours: 14, correctif_delai_long_jours: 30, correctif_alerte_avant_jours: 3,
    correctif_import_certfr: true, correctif_certfr_hote: "www.cert.ssi.gouv.fr",
    correctif_veille_intervalle_heures: 6, correctif_veille_alerte_heures: 48,
    correctif_veille_conservation_jours: 90, correctif_veille_mots: "nginx, postgres",
  };
  assert.deepEqual(
    sansReglagesCorrectifsInchanges(lu, { ...lu, correctif_veille_conservation_jours: 120 }),
    { correctif_veille_conservation_jours: 120 },
  );
  assert.deepEqual(
    sansReglagesCorrectifsInchanges(lu, { ...lu, correctif_veille_mots: "nginx, redis" }),
    { correctif_veille_mots: ["nginx", "redis"] },
  );
});

test("veille C1+C3+C5 : baisse concurrente (90->180 par A, B saisit 120, puis 180->240 avant clic)", async () => {
  const err409 = () => {
    const e = new Error(JSON.stringify({
      detail: "La durée de conservation a changé ou nécessite une confirmation : rechargez et confirmez la baisse",
      code: "baisse_conservation_confirmation_requise",
    }));
    e.status = 409;
    return e;
  };
  const enregistre = {
    correctif_delai_court_jours: 14, correctif_delai_long_jours: 30, correctif_alerte_avant_jours: 3,
    correctif_import_certfr: true, correctif_certfr_hote: "www.cert.ssi.gouv.fr",
    correctif_veille_intervalle_heures: 6, correctif_veille_alerte_heures: 48,
    correctif_veille_conservation_jours: 90, correctif_veille_mots: "",
  };
  let valeurServeur = 180;
  const messages = [];
  const envoyes = [];
  const res = await enregistrerCorrectifsVeille({
    enregistre,
    saisie: { ...enregistre, correctif_veille_conservation_jours: 120 },
    lireServeur: async () => ({ ...enregistre, correctif_veille_conservation_jours: valeurServeur }),
    confirmerBaisse: async ({ avant, message }) => {
      messages.push({ avant, message });
      if (avant === 180) valeurServeur = 240;
      return true;
    },
    envoyer: async (corps) => {
      envoyes.push(corps);
      if (corps.correctif_veille_conservation_jours < valeurServeur
        && corps.correctif_veille_conservation_jours_actuelle !== valeurServeur) {
        throw err409();
      }
      valeurServeur = corps.correctif_veille_conservation_jours;
      return { ...enregistre, correctif_veille_conservation_jours: valeurServeur };
    },
  });
  assert.equal(res.enregistre, true);
  assert.deepEqual(messages.map((m) => m.avant), [180, 240]);
  assert.match(messages[0].message, /180/);
  assert.match(messages[1].message, /240/);
  assert.deepEqual(envoyes, [
    { correctif_veille_conservation_jours: 120 },
    { correctif_veille_conservation_jours: 120, correctif_veille_conservation_jours_actuelle: 180 },
    { correctif_veille_conservation_jours: 120, correctif_veille_conservation_jours_actuelle: 240 },
  ]);
});

test("veille retouche 1+2 : sans changement retourne sansChangement true, annulation retourne maj frais", async () => {
  const enregistre = {
    correctif_delai_court_jours: 14, correctif_delai_long_jours: 30, correctif_alerte_avant_jours: 3,
    correctif_import_certfr: true, correctif_certfr_hote: "www.cert.ssi.gouv.fr",
    correctif_veille_intervalle_heures: 6, correctif_veille_alerte_heures: 48,
    correctif_veille_conservation_jours: 90, correctif_veille_mots: "",
  };
  let puts = 0;
  const resRien = await enregistrerCorrectifsVeille({
    enregistre,
    saisie: { ...enregistre },
    lireServeur: async () => enregistre,
    confirmerBaisse: async () => true,
    envoyer: async () => { puts += 1; return enregistre; },
  });
  assert.equal(resRien.enregistre, false);
  assert.equal(resRien.annule, false);
  assert.equal(resRien.sansChangement, true);
  assert.equal(puts, 0);

  const err409 = new Error(JSON.stringify({ code: "baisse_conservation_confirmation_requise" }));
  err409.status = 409;
  const frais = { ...enregistre, correctif_delai_court_jours: 20, correctif_veille_conservation_jours: 180 };
  const resAnnule = await enregistrerCorrectifsVeille({
    enregistre,
    saisie: { ...enregistre, correctif_veille_conservation_jours: 120 },
    lireServeur: async () => frais,
    confirmerBaisse: async () => false,
    envoyer: async () => { throw err409; },
  });
  assert.equal(resAnnule.enregistre, false);
  assert.equal(resAnnule.annule, true);
  assert.equal(resAnnule.maj.correctif_delai_court_jours, 20);
});
