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

// Domaine Personnes (lot 5 de la charte) : recherche locale, libelles, ce que chaque role voit et peut lancer, et absence
// de style en ligne dans ses ecrans (preparation du retrait de 'unsafe-inline' de la CSP).
import { afterEach, test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { LANGUE_DEFAUT, definirLangue, t, tn } from "./i18n.js";
import {
  INFO_DERNIERE_ACTIVITE, choixStatutSalarie, colonnesTriSalaries,
  filtrerListeSalaries, filtrerSalaries, formaterDerniereActivite, infoDerniereActivite, libelleEntite, messageAutorisation, nomSalarie,
  nombreFiltresActifs, pucesFiltresSalaries, regleActive, salarieVerrouille, statsStatutsSalaries, tonDeClasse,
} from "./personnes.js";
import { codesStatut, statut } from "./statuts.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

// Donnees fictives.
const SALARIES = [
  { id: 1, prenom: "Élodie", nom: "Exemple", matricule: "M-0001", statut: "actif", entite_id: 10, service: "Paie" },
  { id: 2, prenom: "Jean", nom: "Fictif", matricule: "M-0002", statut: "prevu", entite_id: 20, service: "Informatique", date_arrivee: "2026-06-10" },
  { id: 3, prenom: "Zoé", nom: "Démo", matricule: null, statut: "sorti", entite_id: 10, service: "Paie" },
];

test("recherche locale : nom, prénom ou matricule, sans casse ni accents, tous les mots", () => {
  assert.deepEqual(filtrerSalaries(SALARIES, "").map((u) => u.id), [1, 2, 3]);
  assert.deepEqual(filtrerSalaries(SALARIES, "   ").map((u) => u.id), [1, 2, 3]);
  assert.deepEqual(filtrerSalaries(SALARIES, "elodie").map((u) => u.id), [1]);
  assert.deepEqual(filtrerSalaries(SALARIES, "DEMO").map((u) => u.id), [3]);
  assert.deepEqual(filtrerSalaries(SALARIES, "m-0002").map((u) => u.id), [2]);
  assert.deepEqual(filtrerSalaries(SALARIES, "jean fictif").map((u) => u.id), [2]);
  assert.deepEqual(filtrerSalaries(SALARIES, "jean exemple"), []);
});

test("recherche locale : les autres champs (e-mail, service) ne sont pas cherchés, comme côté serveur", () => {
  const avecEmail = [{ id: 9, prenom: "Ana", nom: "Test", email: "secret@exemple.test", service: "Paie" }];
  assert.deepEqual(filtrerSalaries(avecEmail, "secret"), []);
  assert.deepEqual(filtrerSalaries(avecEmail, "paie"), []);
});

test("nom affiché : prénom puis nom, numéro à défaut", () => {
  assert.equal(nomSalarie(SALARIES[0]), "Élodie Exemple");
  assert.equal(nomSalarie({ id: 4, nom: "Seul" }), "Seul");
  assert.equal(nomSalarie({ id: 5 }), "Salarié n° 5");
});

test("statut de la fiche : prévu et actif à la saisie, en départ et sorti figés", () => {
  assert.deepEqual(choixStatutSalarie(null), [["prevu", "Prévu"], ["actif", "Actif"]]);
  assert.deepEqual(choixStatutSalarie("actif").map(([c]) => c), ["prevu", "actif"]);
  assert.deepEqual(choixStatutSalarie("sorti"), [["sorti", "Sorti"]]);
  assert.deepEqual(choixStatutSalarie("en_depart"), [["en_depart", "En départ"]]);
  assert.ok(salarieVerrouille("sorti") && salarieVerrouille("en_depart"));
  assert.ok(!salarieVerrouille("actif") && !salarieVerrouille("prevu") && !salarieVerrouille(undefined));
});

test("fiche 360° et action principale : testes dans ficheSalarie.test.js (ongletsFiche, actionPrincipaleFiche, lignesResumeFiche)", () => {
  assert.ok(Array.isArray(SALARIES) && SALARIES.length > 0);
});

test("pastilles de la revue : ton de la charte d'après la classe calculée, neutre sinon", () => {
  assert.equal(tonDeClasse("badge ok"), "ok");
  assert.equal(tonDeClasse("badge warn"), "attention");
  assert.equal(tonDeClasse("badge bad"), "danger");
  assert.equal(tonDeClasse("badge info"), "info");
  assert.equal(tonDeClasse("badge"), "neutre");
  assert.equal(tonDeClasse(undefined), "neutre");
});

test("statuts de la revue des accès : libellé et ton pour chaque code", () => {
  assert.deepEqual(codesStatut("decision_revue"), ["a_traiter", "maintenu", "a_retirer"]);
  assert.deepEqual(statut("decision_revue", "a_retirer"), { libelle: "À retirer", ton: "danger" });
  assert.deepEqual(statut("revue", "cloturee"), { libelle: "Clôturée", ton: "ok" });
  assert.deepEqual(statut("revue", "en_cours"), { libelle: "En cours", ton: "info" });
  assert.deepEqual(codesStatut("salarie"), ["prevu", "actif", "en_depart", "sorti"]);
});

test("libellé d'une entité : code puis nom", () => {
  assert.equal(libelleEntite({ code: "DEMO-1", nom: "Filiale fictive" }), "DEMO-1 - Filiale fictive");
});

// Ecrans du domaine Personnes migres a la charte : aucun style en ligne (attribut style de React) ni classe d'avant
// (bouton .ghost, .danger, mise en page .row, .grid, .check), pour pouvoir retirer 'unsafe-inline' de style-src a la fin
// du lot 5. Les composants partages qu'ils utilisent sont verifies aussi.
const ECRANS_PERSONNES = [
  "pages/Users.jsx", "pages/Entites.jsx", "pages/Acces.jsx", "pages/Revues.jsx",
  "components/Pagination.jsx", "components/charte/Tableau.jsx",
];
const ici = dirname(fileURLToPath(import.meta.url));

for (const fichier of ECRANS_PERSONNES) {
  test(`${fichier} : ni style en ligne ni classe d'avant`, () => {
    const source = readFileSync(join(ici, fichier), "utf-8");
    assert.ok(!/\bstyle=\{/.test(source), "attribut style={...} trouvé");
    // Classe d'avant : mot entier entre guillemets ou espaces (k-badge, k-btn-danger ne comptent pas), gabarits compris.
    assert.ok(!/className=[{`"][^"`]*(?<=["`\s])(ghost|danger|tiles|tile|row|check|grid|badge)(?=["`\s])/.test(source), "classe d'avant trouvée");
    assert.ok(!/<button\b/.test(source), "bouton natif : utiliser le composant Bouton");
    assert.ok(!/ConfirmButton/.test(source), "ConfirmButton : utiliser le dialogue de suppression ou la confirmation commune");
  });
}

// Le terme cherche dans Utilisateurs ne part plus au serveur dans l'adresse (GET /users?q=) : il resterait dans les
// journaux d'acces. La liste du perimetre est chargee une fois et filtree dans le navigateur.
test("Utilisateurs : la recherche ne passe jamais dans une adresse", () => {
  const source = readFileSync(join(ici, "pages/Users.jsx"), "utf-8");
  assert.ok(!/\/users\?q=/.test(source), "GET /users?q= trouvé");
  assert.ok(!/params\.get\("q"\)/.test(source), "lecture d'un nom dans l'adresse (?q=) trouvée");
  assert.ok(/api\.get\("\/users"\)/.test(source), "chargement de la liste attendu");
});

// Role lecture minimise (GET /users sans service, poste, dates ni derniere activite) : l'ecran n'en fait ni colonne, ni
// tri, ni ligne de fiche. Une colonne de tirets laisserait croire que la donnee est vide.
test("tri des salariés : le rôle lecture ne trie que sur ce qu'il reçoit, Dernière activité Kikan seulement si présent", () => {
  assert.deepEqual(colonnesTriSalaries(false).map(([c]) => c), ["matricule", "nom_tri", "filiale", "statut"]);
  assert.deepEqual(colonnesTriSalaries(false, true).map(([c]) => c), ["matricule", "nom_tri", "filiale", "statut"]);
  assert.deepEqual(colonnesTriSalaries(true).map(([c]) => c),
    ["matricule", "nom_tri", "filiale", "service", "poste", "statut", "date_arrivee"]);
  assert.deepEqual(colonnesTriSalaries(true, true).map(([c]) => c),
    ["matricule", "nom_tri", "filiale", "service", "poste", "statut", "date_arrivee", "derniere_activite"]);
});

test("dernière activité Kikan : « Pas encore » si nulle, date française sinon, infobulle sans contenu", () => {
  assert.equal(formaterDerniereActivite(null), "Pas encore");
  assert.equal(formaterDerniereActivite(undefined), "Pas encore");
  assert.equal(formaterDerniereActivite(""), "Pas encore");
  assert.equal(formaterDerniereActivite("2026-04-12"), "12/04/2026");
  assert.ok(INFO_DERNIERE_ACTIVITE.toLowerCase().includes("sans contenu"));
});

test("tuiles de statut : décompte sur présents, pourcentages, dates masquées au rôle lecture", () => {
  const jeu = [
    ...SALARIES,
    { id: 4, prenom: "Luc", nom: "Depart", statut: "en_depart", date_sortie: "2026-07-01" },
  ];
  const det = statsStatutsSalaries(jeu, { detaille: true });
  assert.equal(det.presents, 3);
  assert.equal(det.sortis, 1);
  assert.equal(det.tuiles[0].valeur, 1);
  assert.equal(det.tuiles[0].denominateur, 3);
  assert.equal(det.tuiles[0].pct, 33);
  assert.equal(det.tuiles[1].aide, "prochaine le 10/06/2026");
  assert.equal(det.tuiles[2].aide, "prochain le 01/07/2026");
  assert.equal(det.tuiles[2].ton, "accent");

  const lect = statsStatutsSalaries(jeu, { detaille: false });
  assert.equal(lect.prochaineArrivee, null);
  assert.equal(lect.prochainDepart, null);
  assert.ok(!JSON.stringify(lect).includes("2026"));

  const vide = statsStatutsSalaries([], { detaille: true });
  assert.equal(vide.presents, 0);
  assert.deepEqual(vide.tuiles.map((t) => t.pct), [0, 0, 0]);
});

test("filtres de la liste des salariés : sortis exclus par défaut, tuile, entité, service (si détaillé) et puces", () => {
  assert.deepEqual(filtrerListeSalaries(SALARIES, {}).map((u) => u.id), [1, 2]);
  assert.deepEqual(filtrerListeSalaries(SALARIES, { afficherSortis: true }).map((u) => u.id), [1, 2, 3]);
  assert.deepEqual(filtrerListeSalaries(SALARIES, { statut: "prevu" }).map((u) => u.id), [2]);
  assert.deepEqual(filtrerListeSalaries(SALARIES, { entiteId: "10" }).map((u) => u.id), [1]);
  assert.deepEqual(filtrerListeSalaries(SALARIES, { service: "Paie", detaille: true }).map((u) => u.id), [1]);
  // Le filtre service est ignore quand le role ne voit pas les services.
  assert.deepEqual(filtrerListeSalaries(SALARIES, { service: "Paie", detaille: false }).map((u) => u.id), [1, 2]);

  const entites = [{ id: 10, nom: "Nord fictif" }];
  assert.deepEqual(pucesFiltresSalaries({ entiteId: "10", service: "Paie", afficherSortis: true, entites, detaille: true, estEtroit: false }), [
    { cle: "service", libelle: "Service : Paie" },
    { cle: "sortis", libelle: "Sortis inclus" },
  ]);
  assert.deepEqual(pucesFiltresSalaries({ entiteId: "10", service: "Paie", afficherSortis: true, entites, detaille: false, estEtroit: true }), [
    { cle: "entite", libelle: "Entité : Nord fictif" },
    { cle: "sortis", libelle: "Sortis inclus" },
  ]);
  assert.equal(nombreFiltresActifs({ entiteId: "10", service: "Paie", afficherSortis: true, entites, detaille: true, estEtroit: true }), 3);
});

test("en anglais, libelles, colonnes, tuiles et puces de personnes.js passent en en-GB", () => {
  definirLangue("en");
  assert.equal(nomSalarie({ id: 5 }), "Employee no. 5");
  assert.equal(formaterDerniereActivite(null), "Not yet");
  assert.equal(infoDerniereActivite(), "Date of the latest Kikan event, without content");
  assert.deepEqual(colonnesTriSalaries(false).map(([, l]) => l), ["Employee ID", "Name", "Subsidiary", "Status"]);
  const stats = statsStatutsSalaries(SALARIES, { detaille: true });
  assert.equal(stats.tuiles[0].libelle, "Active");
  assert.equal(stats.tuiles[1].aide, "next on 10/06/2026");
  const entites = [{ id: 10, nom: "North" }];
  assert.deepEqual(pucesFiltresSalaries({ entiteId: "10", service: "Payroll", afficherSortis: true, entites, detaille: true, estEtroit: true }), [
    { cle: "entite", libelle: "Entity: North" },
    { cle: "service", libelle: "Department: Payroll" },
    { cle: "sortis", libelle: "Leavers included" },
  ]);
});

test("première connexion à valider : filtre et puce seulement si le serveur donne l'état", () => {
  const etat = (a_valider) => ({ liee: false, jusqu_au: null, a_valider });
  const liste = [{ ...SALARIES[0], premiere_liaison: etat(true) }, { ...SALARIES[1], premiere_liaison: etat(false) }];
  assert.equal(regleActive(liste), true);
  assert.equal(regleActive(SALARIES), false);
  assert.equal(regleActive(null), false);
  assert.deepEqual(filtrerListeSalaries(liste, { premiereConnexion: true }).map((u) => u.id), [1]);
  assert.deepEqual(filtrerListeSalaries(liste, {}).map((u) => u.id), [1, 2]);
  assert.deepEqual(pucesFiltresSalaries({ premiereConnexion: true }), [{ cle: "premiere_connexion", libelle: "Première connexion à valider" }]);
});

test("autorisation en lot : nombres, motifs courants, puis les autres motifs", () => {
  const message = (nb_autorises, ignores_par_motif) => messageAutorisation({
    nb_autorises, ignores_par_motif, nb_ignores: Object.values(ignores_par_motif).reduce((a, b) => a + b, 0) });
  assert.equal(message(10, { deja_lie: 1, sans_email: 1 }),
    "10 salariés autorisés, 2 ignorés (déjà liés, partis, sans adresse e-mail ou délai encore en cours).");
  assert.equal(message(1, {}), "1 salarié autorisé.");
  assert.equal(message(0, { parti: 1, introuvable: 2 }),
    "0 salarié autorisé, 1 ignoré (déjà liés, partis, sans adresse e-mail ou délai encore en cours). Autres salariés ignorés : introuvable (2).");
  assert.equal(message(3, { sans_matricule: 1 }), "3 salariés autorisés. Autres salariés ignorés : sans matricule (1).");
  definirLangue("en");
  assert.equal(message(2, { delai_en_cours: 1 }),
    "2 employees allowed, 1 skipped (already linked, left, no email address or time limit still running).");
});

test("confirmation de premiere connexion : e-mail et matricule a verifier, seul et en lot, FR et EN", () => {
  const textes = (jours) => [
    tn("comptes.users.premiere_msg", jours, { nom: "Alex Fictif" }),
    tn("comptes.users.premiere_lot_msg", jours),
  ];
  assert.deepEqual(textes(7), [
    "Vérifiez d'abord que Alex Fictif travaille toujours ici et que l'adresse e-mail et le matricule de sa fiche sont bien les siens. L'autorisation vaut 7 jours et une seule connexion. Elle est inscrite au journal.",
    "Vérifiez d'abord que chacun travaille toujours ici et que l'adresse e-mail et le matricule de sa fiche sont bien les siens. L'autorisation vaut 7 jours et une seule connexion par salarié. Elle est inscrite au journal.",
  ]);
  assert.match(textes(1)[0], /vaut 1 jour et une seule connexion/);
  assert.match(textes(14)[1], /vaut 14 jours et une seule connexion/);
  definirLangue("en");
  for (const texte of textes(7)) assert.match(texte, /that the email address and employee ID on their profile are really theirs\./);
  assert.match(textes(1)[0], /lasts 1 day and covers a single sign-in/);
  assert.match(textes(14)[1], /lasts 14 days and covers a single sign-in/);
});
