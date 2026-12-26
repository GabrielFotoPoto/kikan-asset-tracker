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

// Domaine Support et portail (lot 5 de la charte) : libelles, actions proposees, parametres d'adresse, et absence de style
// en ligne dans ses ecrans (preparation du retrait de 'unsafe-inline' de la CSP). Donnees fictives.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { LANGUE_DEFAUT, definirLangue, t, tn } from "./i18n.js";
import { statut } from "./statuts.js";
import {
  actionsSecurite, delaiAppliqueCorrectif, descriptionSuspicion, estFinal, formatDuree, identifiantMateriel, lienHttps, maxPiecesJointes, materielPreselectionne, mentionMessage, messageNiveauSecurite,
  corpsRechercheTickets, estCampagne, expediteurInconnu, filtresSansResultatPossible, libelleMails, messageTransition, nomMateriel, peutAjouterPieceJointe, securiteActive, tailleFichier, texteCampagnesSecurite, texteDelai72h,
  texteEcheanceCorrectif, tonEcheanceCorrectif, SUSPICIONS_FILTRE, transitionsTicket, versSaisieLocale,
} from "./support.js";

test("transitions de l'informatique : une seule action principale par état, rien sur un ticket clos", () => {
  for (const s of ["nouveau", "en_cours", "en_attente", "resolu"]) {
    assert.equal(transitionsTicket(s).filter((a) => a.principal).length, 1, s);
  }
  assert.deepEqual(transitionsTicket("ferme"), []);
  assert.deepEqual(transitionsTicket("annule"), []);
  assert.deepEqual(transitionsTicket("inconnu"), []);
  assert.deepEqual(transitionsTicket("en_cours").map((a) => a.statut), ["resolu", "en_attente"]);
});

test("l'annulation demande une confirmation, dans les deux espaces", () => {
  const annuler = transitionsTicket("nouveau").find((a) => a.statut === "annule");
  assert.equal(annuler.confirmer, true);
  assert.equal(annuler.label, "Annuler le ticket…");
  const annulerPortail = transitionsTicket("nouveau", { portail: true }).find((a) => a.statut === "annule");
  assert.equal(annulerPortail.confirmer, true);
});

test("portail : le salarié annule un ticket nouveau, confirme ou rouvre un ticket résolu, rien d'autre", () => {
  assert.deepEqual(transitionsTicket("nouveau", { portail: true }).map((a) => a.statut), ["annule"]);
  assert.deepEqual(transitionsTicket("resolu", { portail: true }).map((a) => [a.statut, Boolean(a.principal)]),
    [["ferme", true], ["en_cours", false]]);
  for (const s of ["en_cours", "en_attente", "ferme", "annule"]) assert.deepEqual(transitionsTicket(s, { portail: true }), [], s);
});

test("messages : le statut et le niveau en toutes lettres, jamais le code", () => {
  assert.equal(messageTransition("en_cours"), "Statut passé à « En cours ».");
  assert.equal(messageTransition("resolu"), "Statut passé à « Résolu ».");
  assert.equal(messageNiveauSecurite("sans_suite"), "Niveau de sécurité passé à « Sans suite ».");
});

test("niveaux de sécurité : actions proposées et niveaux qui demandent une attention", () => {
  assert.deepEqual(actionsSecurite("aucun").map((a) => a.niveau), ["signale"]);
  assert.deepEqual(actionsSecurite("signale").map((a) => a.niveau), ["incident", "sans_suite"]);
  assert.deepEqual(actionsSecurite("incident").map((a) => a.niveau), ["sans_suite", "signale"]);
  assert.deepEqual(actionsSecurite("sans_suite").map((a) => a.niveau), ["signale", "incident"]);
  assert.deepEqual(actionsSecurite("x"), []);
  assert.equal(securiteActive("signale"), true);
  assert.equal(securiteActive("incident"), true);
  assert.equal(securiteActive("sans_suite"), false);
  assert.equal(securiteActive("aucun"), false);
});

test("statuts, criticités et niveaux de sécurité en libellés avec un ton", () => {
  assert.deepEqual(statut("ticket", "en_attente"), { libelle: "En attente", ton: "attention" });
  assert.deepEqual(statut("ticket_criticite", "critique"), { libelle: "Critique", ton: "danger" });
  assert.deepEqual(statut("ticket_criticite", "moyenne"), { libelle: "Moyenne", ton: "attention" });
  assert.deepEqual(statut("ticket_criticite", "faible"), { libelle: "Faible", ton: "neutre" });
  assert.deepEqual(statut("ticket_securite", "signale"), { libelle: "Signalé", ton: "danger" });
  assert.deepEqual(statut("ticket_securite", "sans_suite"), { libelle: "Sans suite", ton: "neutre" });
});

test("durées, tailles de fichier et délai de 72 h", () => {
  assert.equal(formatDuree(null), "-");
  assert.equal(formatDuree(undefined), "-");
  assert.equal(formatDuree(42), "42 s");
  assert.equal(formatDuree(720), "12 min");
  assert.equal(formatDuree(3 * 3600 + 5 * 60), "3 h 05 min");
  assert.equal(tailleFichier(10), "1 Kio");
  assert.equal(tailleFichier(245760), "240 Kio");
  assert.equal(tailleFichier(undefined), "1 Kio");
  const decouverte = "2026-11-30T08:00:00";
  const t0 = Date.parse("2026-11-30T08:00:00Z");
  assert.equal(texteDelai72h(decouverte, t0 + 2 * 3600 * 1000), "environ 70 h restantes");
  assert.equal(texteDelai72h(`${decouverte}Z`, t0 + 73 * 3600 * 1000), "délai indicatif de 72 h dépassé");
  assert.equal(texteDelai72h(null), null);
  assert.equal(texteDelai72h("pas une date"), null);
});

test("date du serveur (UTC) vers un champ datetime-local", () => {
  assert.equal(versSaisieLocale(null), "");
  assert.equal(versSaisieLocale("n'importe quoi"), "");
  assert.match(versSaisieLocale("2026-11-30T08:05:00"), /^2026-11-30T\d{2}:05$/);
});

test("pièces jointes : cinq au plus, aucune sur un ticket clos", () => {
  const pj = (n) => Array.from({ length: n }, (_, i) => ({ id: i }));
  assert.equal(peutAjouterPieceJointe({ statut: "en_cours", pieces_jointes: pj(4) }), true);
  assert.equal(peutAjouterPieceJointe({ statut: "en_cours", pieces_jointes: pj(5) }), false);
  assert.equal(peutAjouterPieceJointe({ statut: "en_cours" }), true);
  assert.equal(peutAjouterPieceJointe({ statut: "ferme", pieces_jointes: [] }), false);
  assert.equal(peutAjouterPieceJointe({ statut: "annule", pieces_jointes: [] }), false);
  assert.equal(estFinal("resolu"), false);
});

test("A25 : maximum de pièces jointes lu sur le ticket, cinq par défaut", () => {
  const pj = (n) => Array.from({ length: n }, (_, i) => ({ id: i }));
  assert.equal(maxPiecesJointes({}), 5);
  assert.equal(maxPiecesJointes({ pj_max_par_ticket: 8 }), 8);
  assert.equal(peutAjouterPieceJointe({ statut: "en_cours", pieces_jointes: pj(7), pj_max_par_ticket: 8 }), true);
  assert.equal(peutAjouterPieceJointe({ statut: "en_cours", pieces_jointes: pj(8), pj_max_par_ticket: 8 }), false);
  assert.equal(peutAjouterPieceJointe({ statut: "ferme", pieces_jointes: [], pj_max_par_ticket: 8 }), false);
});

test("échanges : une note interne le dit en toutes lettres", () => {
  assert.deepEqual(mentionMessage({ interne: true }), { texte: "Note interne IT - invisible du salarié", ton: "attention" });
  assert.deepEqual(mentionMessage({ interne: false }), { texte: "Public", ton: "neutre" });
});

test("matériel : identifiant et nom affichés", () => {
  assert.equal(identifiantMateriel({ id: 3, identifiant_interne: "PC-0142", numero_serie: "SN-1" }), "PC-0142");
  assert.equal(identifiantMateriel({ id: 3, numero_serie: "SN-1" }), "SN-1");
  assert.equal(identifiantMateriel({ id: 3 }), "n° 3");
  assert.equal(nomMateriel({ marque: "Marque fictive", modele: "Modèle 14" }), "Marque fictive Modèle 14");
  assert.equal(nomMateriel({ type: "Écran" }), "Écran");
  assert.equal(nomMateriel({}), "Matériel");
});

test("filtres de la liste vers le corps de la recherche : seuls les filtres remplis partent", () => {
  assert.deepEqual(corpsRechercheTickets(), {});
  assert.deepEqual(corpsRechercheTickets({ statut: "", nature: "", criticite: "", securite: "", suspicion: "", q: "" }), {});
  assert.deepEqual(corpsRechercheTickets({ statut: "en_cours", securite: "incident", q: "  Nom Fictif  " }),
    { statut: "en_cours", niveau_securite: "incident", q: "Nom Fictif" });
  assert.deepEqual(corpsRechercheTickets({ nature: "panne_materiel", criticite: "haute", q: "   " }),
    { nature: "panne_materiel", criticite: "haute" });
});

test("filtre Suspicion : la valeur du serveur part dans suspicion_securite, « Toutes » n'envoie rien, les filtres s'ajoutent", () => {
  for (const valeur of ["active", "phishing", "vol", "ecartee"]) {
    assert.deepEqual(corpsRechercheTickets({ suspicion: valeur }), { suspicion_securite: valeur }, valeur);
  }
  assert.deepEqual(corpsRechercheTickets({ suspicion: "" }), {});
  assert.deepEqual(corpsRechercheTickets({ suspicion: "active", statut: "nouveau", criticite: "haute" }),
    { statut: "nouveau", criticite: "haute", suspicion_securite: "active" });
});

test("filtre Suspicion : l'explication ne concerne que les combinaisons toujours vides (Incident ou Sans suite)", () => {
  for (const suspicion of ["active", "phishing", "vol", "ecartee"]) {
    for (const securite of ["incident", "sans_suite"]) {
      assert.equal(filtresSansResultatPossible({ suspicion, securite }), true, `${suspicion} + ${securite}`);
    }
    for (const securite of ["", "aucun", "signale"]) {
      assert.equal(filtresSansResultatPossible({ suspicion, securite }), false, `${suspicion} + ${securite}`);
    }
  }
  assert.equal(filtresSansResultatPossible({ suspicion: "", securite: "incident" }), false);
  assert.equal(filtresSansResultatPossible({ suspicion: "bidon", securite: "incident" }), false);
  assert.equal(filtresSansResultatPossible(), false);
});

test("Tickets : un champ « Suspicion » étiqueté, Toutes d'abord, cinq options dans l'ordre validé", () => {
  const source = readFileSync(join(ici, "pages/Tickets.jsx"), "utf-8");
  const champ = source.match(/<Champ libelle=\{t\("tickets\.liste\.filtre_suspicion"\)\}[\s\S]*?<\/Champ>/);
  assert.ok(champ, "champ Suspicion absent");
  assert.equal(t("tickets.liste.filtre_suspicion"), "Suspicion");
  assert.ok(/element="select"/.test(champ[0]) && /value=\{filtres\.suspicion\}/.test(champ[0]), "select lié au filtre");
  assert.ok(/<option value="">\{t\("tickets\.liste\.filtre_toutes"\)\}<\/option>/.test(champ[0]), "option Toutes");
  assert.equal(t("tickets.liste.filtre_toutes"), "Toutes");
  assert.deepEqual(SUSPICIONS_FILTRE.map(([k]) => k), ["active", "phishing", "vol", "ecartee"]);
  assert.deepEqual(SUSPICIONS_FILTRE.map(([, v]) => v), ["Active", "Hameçonnage", "Vol", "Écartée"]);
  assert.ok(source.indexOf('libelle={t("tickets.liste.filtre_securite")}') < source.indexOf('libelle={t("tickets.liste.filtre_suspicion")}'), "Suspicion à côté de Sécurité");
});

test("traduction anglaise (lot L9, tickets) : libelles, pluriels et support.js", () => {
  try {
    definirLangue("en");
    assert.equal(transitionsTicket("nouveau")[0].label, "Take on");
    assert.equal(actionsSecurite("aucun")[0].label, "Report security event");
    assert.equal(descriptionSuspicion({ statut: "nouveau", niveau_securite: "aucun", suspicion_securite: "phishing" }),
      "Flagged by automatic email analysis. No security level is applied: classify the ticket, or dismiss the suspicion if the email is legitimate.");
    assert.deepEqual(SUSPICIONS_FILTRE.map(([, v]) => v), ["Active", "Phishing", "Theft", "Dismissed"]);
    assert.equal(libelleMails(0), "0 emails");
    assert.equal(libelleMails(1), "1 email");
    assert.equal(texteCampagnesSecurite({ securite_campagnes: 1, securite_campagnes_mails: 3 }), "including 1 campaign of 3 emails");
    assert.equal(mentionMessage({ interne: true }).texte, "IT internal note - hidden from employee");
    assert.equal(tn("tickets.liste.compteur", 0), "0 tickets");
    assert.equal(tn("tickets.liste.compteur", 1), "1 ticket");
  } finally {
    definirLangue(LANGUE_DEFAUT);
  }
});

// Le seul « suspicion » du portail est la phrase d'urgence (suspicion de compromission, dite par le salarié lui-même) : rien du
// marqueur ni du filtre de l'informatique (champ du serveur, badge, filtre, aide) n'y apparait.
test("portail salarié : ni filtre, ni marqueur, ni champ de suspicion de sécurité dans Mes tickets", () => {
  for (const fichier of ["pages/MesTickets.jsx", "pages/MonTicketDetail.jsx"]) {
    const source = readFileSync(join(ici, fichier), "utf-8");
    assert.ok(!/suspicion_securite|BadgeSuspicion|etatSuspicion|SUSPICIONS_FILTRE|libelle="Suspicion"/.test(source), fichier + " : marqueur ou filtre de suspicion");
    assert.ok(!/k-filtres|<select/.test(source), fichier + " : filtres trouvés");
  }
});

// Le terme cherche dans Tickets (souvent un nom de salarie) ne part plus dans l'adresse (GET /tickets?q=) : il resterait
// dans les journaux d'acces et l'historique du navigateur. Il part dans le corps de POST /tickets/recherche.
test("Tickets : la recherche ne passe jamais dans une adresse", () => {
  const source = readFileSync(join(ici, "pages/Tickets.jsx"), "utf-8");
  assert.ok(!/\/tickets\?[^"`]*q=/.test(source), "GET /tickets?q= trouvé");
  assert.ok(!/URLSearchParams/.test(source), "filtres mis dans une adresse");
  assert.ok(/api\.post\("\/tickets\/recherche", corpsRechercheTickets\(/.test(source), "recherche par POST attendue");
  const support = readFileSync(join(ici, "support.js"), "utf-8");
  assert.ok(!/qs\.set\("q"/.test(support), "terme mis dans une adresse par support.js");
});

test("lien « Signaler un problème » : seul un matériel affecté au salarié est préchoisi", () => {
  const materiel = [{ id: 12 }, { id: 40 }];
  assert.equal(materielPreselectionne("12", materiel), "12");
  for (const p of [null, "", "abc", "12.0", "012", "-1", "99", "1e3", "12 ", "9".repeat(17)]) {
    assert.equal(materielPreselectionne(p, materiel), "", String(p));
  }
  assert.equal(materielPreselectionne("12", null), "");
});

// Ecrans du domaine Support et portail migres a la charte : aucun style en ligne (attribut style de React) ni classe
// d'avant, pour pouvoir retirer 'unsafe-inline' de style-src a la fin du lot 5. Le composant partage des fiches aussi.
const ECRANS_SUPPORT = [
  "pages/Tickets.jsx", "pages/TicketDetail.jsx", "pages/MesTickets.jsx", "pages/MonTicketDetail.jsx", "pages/MonMateriel.jsx",
  "components/FicheTicket.jsx",
];
const ici = dirname(fileURLToPath(import.meta.url));

for (const fichier of ECRANS_SUPPORT) {
  test(`${fichier} : ni style en ligne ni classe d'avant`, () => {
    const source = readFileSync(join(ici, fichier), "utf-8");
    assert.ok(!/\bstyle=\{/.test(source), "attribut style={...} trouvé");
    assert.ok(!/className=[{`"][^"`]*(?<=["`\s])(ghost|danger|tiles|tile|row|check|grid|badge|warn|chip|btn-petit|depot-fichier|filtres|table-scroll|badge-group)(?=["`\s])/.test(source),
      "classe d'avant trouvée");
    assert.ok(!/<button\b/.test(source), "bouton natif : utiliser le composant Bouton");
    assert.ok(!/<table\b/.test(source), "tableau natif : utiliser le composant Tableau");
    assert.ok(!/ConfirmButton/.test(source), "ConfirmButton : utiliser le dialogue de suppression ou la confirmation commune");
  });
}

// Les classes retirees de styles.css ne doivent plus etre definies (elles n'ont plus d'utilisateur).
test("styles.css : les classes d'avant du domaine sont retirées", () => {
  const css = readFileSync(join(ici, "styles.css"), "utf-8");
  for (const classe of ["chip", "btn-petit", "depot-fichier", "filtres", "badge-group"]) {
    assert.ok(!new RegExp(`(^|[\\s,}])\\.${classe}\\b(?!-)`, "m").test(css), `.${classe} encore définie`);
  }
});

test("campagne : un ticket qui regroupe plusieurs mails, la precision de Securite a qualifier", () => {
  assert.equal(estCampagne({ nb_mails: 1 }), false);
  assert.equal(estCampagne({ nb_mails: 37 }), true);
  assert.equal(estCampagne({}), false);
  assert.equal(libelleMails(1), "1 mail");
  assert.equal(libelleMails(37), "37 mails");
  assert.equal(texteCampagnesSecurite({ securite_campagnes: 0, securite_campagnes_mails: 0 }), null);
  assert.equal(texteCampagnesSecurite({}), null);
  assert.equal(texteCampagnesSecurite({ securite_campagnes: 1, securite_campagnes_mails: 37 }), "dont 1 campagne de 37 mails");
  assert.equal(texteCampagnesSecurite({ securite_campagnes: 2, securite_campagnes_mails: 52 }), "dont 2 campagnes (52 mails)");
});

test("expediteur inconnu : canal e-mail sans demandeur seulement", () => {
  assert.equal(expediteurInconnu({ canal: "email", user_id: null }), true);
  assert.equal(expediteurInconnu({ canal: "email", user_id: 3 }), false);
  assert.equal(expediteurInconnu({ canal: "it", user_id: null }), false);
});

// Memes exemples que backend/tests/test_correctifs_fiche.py : l'ecran applique la regle du serveur a la valeur brute, car new URL la normalise.
test("correctif : seul un lien accepte par le serveur est cliquable", () => {
  for (const lien of [
    "https://editeur.exemple.test/avis?a=1#b", "HTTPS://editeur.exemple.test", "https://editeur.exemple.test:8443/a@b",
    "https://editeur.exemple.test/\u00e9", "https://editeur.exemple.test/" + "a".repeat(471),
  ]) {
    assert.equal(lienHttps(lien), lien);
  }
  for (const lien of [
    "http://editeur.exemple.test/avis", "javascript:alert(1)", "//editeur.exemple.test/avis", "editeur.exemple.test",
    "https://", "https:///avis", "https:editeur.exemple.test/", "https:/editeur.exemple.test/", "https://:443/",
    "https://zz:zz@editeur.exemple.test/", "https://zz@editeur.exemple.test/", "https://@editeur.exemple.test/",
    "https://editeur.exemple.test\\@autre.exemple.test/", "https://editeur.exemple.test/a\\b", "https:\\\\editeur.exemple.test/",
    "https://editeur.exemple.test/a b", "https://editeur.exemple.test/a\u00a0b", "https://editeur.exemple.test/a\u2028b",
    "https://editeur.exemple.test/a\nb", "https://editeur.exemple.test/a\tb", "https://editeur.exemple.test/a\u0000b",
    "https://editeur.exemple.test/\u202eb", "https://editeur.exemple.test/\u200bb", "https://editeur.exemple.test/\ufeffb",
    "https://editeur.exemple.test:abc/", "https://editeur.exemple.test:99999/", "https://[::1/",
    "\thttps://editeur.exemple.test/", "https://editeur.exemple.test/\n", "\u00a0https://editeur.exemple.test/",
    "https://editeur.exemple.test/\u200b", "https://editeur.exemple.test/\u3000",
    "https://editeur.exemple.test/" + "a".repeat(472), "https://editeur.exemple.test/" + "a".repeat(471) + " ", "", null,
  ]) {
    assert.equal(lienHttps(lien), null, JSON.stringify(lien));
  }
  for (const lien of ["  https://editeur.exemple.test/ ", "https://editeur.exemple.test/" + " ".repeat(471)]) {
    assert.equal(lienHttps(lien), "https://editeur.exemple.test/");
  }
});

test("correctif : echeance en jours restants, aujourd'hui, depassee et delai applique", () => {
  assert.equal(texteEcheanceCorrectif(null), null);
  assert.equal(texteEcheanceCorrectif({ actif: false, jours_restants: 5 }), null);
  assert.equal(texteEcheanceCorrectif({ actif: true, jours_restants: 10, alerte_avant_jours: 4 }), "10 jours restants");
  assert.equal(texteEcheanceCorrectif({ actif: true, jours_restants: 1, alerte_avant_jours: 4 }), "1 jour restant");
  assert.equal(texteEcheanceCorrectif({ actif: true, jours_restants: 0, alerte_avant_jours: 4 }), "Échéance aujourd'hui");
  assert.equal(texteEcheanceCorrectif({ actif: true, jours_restants: -1, alerte_avant_jours: 4 }), "Dépassé de 1 jour");
  assert.equal(texteEcheanceCorrectif({ actif: true, jours_restants: -5, alerte_avant_jours: 4 }), "Dépassé de 5 jours");
  assert.equal(tonEcheanceCorrectif({ actif: true, jours_restants: 10, alerte_avant_jours: 4 }), "info");
  assert.equal(tonEcheanceCorrectif({ actif: true, jours_restants: 4, alerte_avant_jours: 4 }), "attention");
  assert.equal(tonEcheanceCorrectif({ actif: true, jours_restants: -1, alerte_avant_jours: 4 }), "danger");
  assert.equal(delaiAppliqueCorrectif({ importance_choisie: null, delai_court_jours: 14, delai_long_jours: 30 }), 14);
  assert.equal(delaiAppliqueCorrectif({ importance_choisie: "haute", delai_court_jours: 14, delai_long_jours: 30 }), 14);
  assert.equal(delaiAppliqueCorrectif({ importance_choisie: "moyenne", delai_court_jours: 14, delai_long_jours: 30 }), 30);
  assert.equal(delaiAppliqueCorrectif({ importance_choisie: "faible", delai_court_jours: 14, delai_long_jours: 30 }), 30);
});

test("corpsRechercheTickets : inclut type_ticket seulement si renseigne", () => {
  assert.deepEqual(corpsRechercheTickets({ type_ticket: "correctif", limit: 20, offset: 0 }), {
    type_ticket: "correctif",
    limit: 20,
    offset: 0,
  });
  assert.deepEqual(corpsRechercheTickets({ type_ticket: "demande" }), { type_ticket: "demande" });
  assert.deepEqual(corpsRechercheTickets({ type_ticket: "" }), {});
});

test("correctif : ticket resolu, ferme ou annule en FR et EN (singulier et pluriel)", () => {
  const corAvant = { actif: true, jours_restants: 9, alerte_avant_jours: 4 };
  const corJour = { actif: true, jours_restants: 0, alerte_avant_jours: 4 };
  const corRetard1 = { actif: true, jours_restants: -1, alerte_avant_jours: 4 };
  const corRetard3 = { actif: true, jours_restants: -3, alerte_avant_jours: 4 };

  try {
    definirLangue("fr");
    assert.equal(texteEcheanceCorrectif(corAvant, "resolu"), "Délai tenu");
    assert.equal(texteEcheanceCorrectif(corJour, "resolu"), "Délai tenu");
    assert.equal(texteEcheanceCorrectif(corAvant, "ferme"), "Délai tenu");
    assert.equal(texteEcheanceCorrectif(corRetard1, "resolu"), "Résolu avec 1 jour de retard");
    assert.equal(texteEcheanceCorrectif(corRetard3, "resolu"), "Résolu avec 3 jours de retard");
    assert.equal(texteEcheanceCorrectif(corRetard1, "ferme"), "Fermé avec 1 jour de retard");
    assert.equal(texteEcheanceCorrectif(corRetard3, "ferme"), "Fermé avec 3 jours de retard");
    assert.equal(texteEcheanceCorrectif(corAvant, "annule"), null);
    assert.equal(texteEcheanceCorrectif(corRetard3, "annule"), null);
    assert.equal(texteEcheanceCorrectif(corAvant, "en_cours"), "9 jours restants");
    assert.equal(tonEcheanceCorrectif(corAvant, "resolu"), "ok");
    assert.equal(tonEcheanceCorrectif(corRetard3, "resolu"), "danger");
    assert.equal(tonEcheanceCorrectif(corAvant, "annule"), "neutre");
    assert.equal(tonEcheanceCorrectif({ actif: true, jours_restants: 3, alerte_avant_jours: 4 }, "en_cours"), "attention");

    definirLangue("en");
    assert.equal(texteEcheanceCorrectif(corAvant, "resolu"), "Deadline met");
    assert.equal(texteEcheanceCorrectif(corAvant, "ferme"), "Deadline met");
    assert.equal(texteEcheanceCorrectif(corRetard1, "resolu"), "Resolved 1 day late");
    assert.equal(texteEcheanceCorrectif(corRetard3, "resolu"), "Resolved 3 days late");
    assert.equal(texteEcheanceCorrectif(corRetard1, "ferme"), "Closed 1 day late");
    assert.equal(texteEcheanceCorrectif(corRetard3, "ferme"), "Closed 3 days late");
    assert.equal(texteEcheanceCorrectif(corAvant, "annule"), null);
    assert.equal(texteEcheanceCorrectif(corAvant, "en_cours"), "9 days remaining");
  } finally {
    definirLangue(LANGUE_DEFAUT);
  }
});
