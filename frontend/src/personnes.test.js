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
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  actionsSalarie, choixStatutSalarie, colonnesTriSalaries, ficheSalarie, filtresSalariesActifs, filtrerListeSalaries,
  filtrerSalaries, libelleEntite, nomSalarie, relatifDerniereActivite, salarieVerrouille, tonDeClasse, tuilesSalaries,
} from "./personnes.js";
import { codesStatut, statut } from "./statuts.js";

// Donnees fictives.
const SALARIES = [
  { id: 1, prenom: "Élodie", nom: "Exemple", matricule: "M-0001", statut: "actif" },
  { id: 2, prenom: "Jean", nom: "Fictif", matricule: "M-0002", statut: "prevu" },
  { id: 3, prenom: "Zoé", nom: "Démo", matricule: null, statut: "sorti" },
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

test("actions de l'inspecteur : lecture n'a aucune action", () => {
  const a = actionsSalarie(SALARIES[0], { ecrit: false, informatique: false });
  assert.ok(Object.values(a).every((v) => v === false));
});

test("actions de l'inspecteur : RH modifie et ouvre parcours et besoins, sans renouveler, compte portail ni suppression", () => {
  const a = actionsSalarie(SALARIES[0], { ecrit: true, informatique: false });
  assert.deepEqual(a, { modifier: true, parcours: true, besoins: true, renouveler: false, comptePortail: false, supprimer: false });
});

test("actions de l'inspecteur : informatique a tout pour un actif, ni parcours ni renouvellement pour un sorti", () => {
  assert.ok(Object.values(actionsSalarie(SALARIES[0], { ecrit: true, informatique: true })).every(Boolean));
  const sorti = actionsSalarie(SALARIES[2], { ecrit: true, informatique: true });
  assert.equal(sorti.parcours, false);
  assert.equal(sorti.renouveler, false);
  assert.equal(sorti.comptePortail, false);
  assert.equal(sorti.supprimer, true);
  const prevu = actionsSalarie(SALARIES[1], { ecrit: true, informatique: true });
  assert.equal(prevu.parcours, true);
  assert.equal(prevu.comptePortail, false);
});

test("fiche de l'inspecteur : e-mail, acronyme et date de sortie réservés aux rôles qui modifient les salariés", () => {
  const u = { id: 7, matricule: "M-7", acronyme: "ABC", email: "a.b@exemple.test", service: "Paie", date_arrivee: "2026-01-05", date_sortie: "2026-12-31" };
  const lecture = ficheSalarie(u, { ecrit: false, detaille: false, entite: "Filiale fictive", poste: "Comptable" });
  const libelles = lecture.map(([l]) => l);
  assert.deepEqual(libelles, ["Matricule", "Filiale / entité"]);
  assert.ok(!JSON.stringify(lecture).includes("exemple.test"));
  const rh = ficheSalarie(u, { ecrit: true, detaille: true, entite: "Filiale fictive", poste: "Comptable" }).map(([l]) => l);
  assert.ok(rh.includes("E-mail") && rh.includes("Acronyme") && rh.includes("Sortie"));
});

test("fiche de l'inspecteur : identifiants en chasse fixe, dates au format français, tiret si vide", () => {
  const fiche = ficheSalarie({ id: 8, matricule: "M-8", acronyme: null, email: null, date_arrivee: "2026-03-02" }, { ecrit: true, detaille: true, entite: "", poste: "" });
  const parLibelle = Object.fromEntries(fiche.map(([l, v, id]) => [l, { v, id }]));
  assert.deepEqual(parLibelle.Matricule, { v: "M-8", id: true });
  assert.deepEqual(parLibelle.Acronyme, { v: "-", id: true });
  assert.equal(parLibelle["E-mail"].id, false);
  assert.equal(parLibelle["Arrivée"].v, "02/03/2026");
  assert.equal(parLibelle.Sortie.v, "-");
  assert.equal(parLibelle["Filiale / entité"].v, "-");
});

test("fiche de l'inspecteur pour les RH : e-mail et acronyme absents de la liste minimisée non affichés (pas de faux tiret)", () => {
  const ligneRh = { id: 9, matricule: "M-9", nom: "Fictif", prenom: "Alex", service: "Paie", statut: "actif", date_arrivee: "2026-01-05", date_sortie: null };
  const libelles = ficheSalarie(ligneRh, { ecrit: true, detaille: true, entite: "Filiale fictive", poste: "" }).map(([l]) => l);
  assert.deepEqual(libelles, ["Matricule", "Filiale / entité", "Service", "Poste", "Arrivée", "Sortie"]);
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

// Role lecture minimise (GET /users sans service, poste ni dates) : l'ecran n'en fait ni colonne, ni tri, ni ligne de
// fiche. Une colonne de tirets laisserait croire que la donnee est vide. Le predicat voitServiceEtDates est teste dans
// lectureMinimisee.test.js.
test("tri des salariés : le rôle lecture ne trie que sur ce qu'il reçoit", () => {
  assert.deepEqual(colonnesTriSalaries(false).map(([c]) => c), ["matricule", "nom_tri", "filiale", "statut"]);
  assert.deepEqual(colonnesTriSalaries(true).map(([c]) => c),
    ["matricule", "nom_tri", "filiale", "service", "poste", "statut", "date_arrivee"]);
  // Derniere activite (Nuit, lot D1) : colonne et tri proposés seulement si la liste porte le champ.
  assert.deepEqual(colonnesTriSalaries(true, true).map(([c]) => c),
    ["matricule", "nom_tri", "filiale", "service", "poste", "statut", "date_arrivee", "derniere_activite"]);
  assert.equal(colonnesTriSalaries(true).some(([c]) => c === "derniere_activite"), false);
  assert.equal(colonnesTriSalaries(true, true).find(([c]) => c === "derniere_activite")[1], "Dernière activité Kikan");
});

// Tuiles de synthese (Nuit, lot D2) : compteur par statut present, denominateur sans les sortis, part en pourcent,
// phrases d'aide sans date pour le role lecture (le serveur ne lui envoie pas les dates de la fiche).
test("tuiles de synthese : chiffre, denominateur des présents, part et phrases selon le rôle", () => {
  const salaries = [
    { id: 1, statut: "actif" }, { id: 2, statut: "actif" }, { id: 3, statut: "actif" },
    { id: 4, statut: "prevu", date_arrivee: "2027-01-11" }, { id: 5, statut: "en_depart", date_sortie: "2026-12-20" },
    { id: 6, statut: "sorti", date_sortie: "2026-11-01" },
  ];
  const detaillees = tuilesSalaries(salaries, true);
  assert.deepEqual(detaillees.map((t) => [t.statut, t.n, t.sur, t.pct]),
    [["actif", 3, 5, 60], ["prevu", 1, 5, 20], ["en_depart", 1, 5, 20]]);
  assert.deepEqual(detaillees.map((t) => t.aide),
    ["présents dans votre périmètre", "prochaine le 11/01/2027", "prochain le 20/12/2026"]);
  assert.equal(detaillees[2].ton, "accent");
  // Role lecture : pas de date dans les phrases (le serveur ne les envoie pas).
  const minimal = tuilesSalaries(salaries, false);
  assert.deepEqual(minimal.map((t) => t.aide), ["présents dans votre périmètre", "arrivées à venir", "départs en cours"]);
  // Perimetre vide : trois tuiles a zero, aucune division par zero.
  assert.deepEqual(tuilesSalaries([], true).map((t) => [t.n, t.sur, t.pct]), [[0, 0, 0], [0, 0, 0], [0, 0, 0]]);
  assert.deepEqual(tuilesSalaries([{ id: 1, statut: "sorti" }], true).map((t) => [t.n, t.sur, t.pct]),
    [[0, 0, 0], [0, 0, 0], [0, 0, 0]]);
  // Aucune date d'arrivee connue malgre le role detaille.
  assert.equal(tuilesSalaries([{ id: 1, statut: "prevu" }], true)[1].aide, "aucune à venir");
  assert.equal(tuilesSalaries([{ id: 1, statut: "en_depart" }], true)[2].aide, "aucun à venir");
});

test("filtres de la liste : statut des tuiles, entité, service, sortis inclus (les exclus par défaut)", () => {
  const salaries = [
    { id: 1, statut: "actif", entite_id: 10, service: "ZZ Compta" },
    { id: 2, statut: "prevu", entite_id: 11, service: "ZZ Compta" },
    { id: 3, statut: "en_depart", entite_id: 10, service: "ZZ Silo" },
    { id: 4, statut: "sorti", entite_id: 10, service: "ZZ Compta" },
  ];
  assert.deepEqual(filtrerListeSalaries(salaries).map((u) => u.id), [1, 2, 3]);  // sortis exclus par defaut
  assert.deepEqual(filtrerListeSalaries(salaries, { sortis: true }).map((u) => u.id), [1, 2, 3, 4]);
  assert.deepEqual(filtrerListeSalaries(salaries, { statut: "actif" }).map((u) => u.id), [1]);
  assert.deepEqual(filtrerListeSalaries(salaries, { entite: "11" }).map((u) => u.id), [2]);
  assert.deepEqual(filtrerListeSalaries(salaries, { service: "ZZ Silo" }).map((u) => u.id), [3]);
  assert.deepEqual(filtrerListeSalaries(salaries, { statut: "actif", entite: 10, service: "ZZ Compta" }).map((u) => u.id), [1]);
  assert.deepEqual(filtrerListeSalaries([], { sortis: true }), []);
  // Un filtre de statut presente l'emporte sur la case des sortis (aucune tuile « Sortis »).
  assert.deepEqual(filtrerListeSalaries(salaries, { statut: "actif", sortis: true }).map((u) => u.id), [1]);
});

test("filtres actifs : puces retirables avec libellés en toutes lettres, la recherche n'en fait pas partie", () => {
  const entites = [{ id: 10, nom: "ZZ Nord" }, { id: 11, nom: "ZZ Sud" }];
  assert.deepEqual(filtresSalariesActifs({}, entites), []);
  assert.deepEqual(filtresSalariesActifs({ statut: "actif", entite: 10, service: "ZZ Compta", sortis: true }, entites), [
    { cle: "statut", texte: "Statut : Actif" },
    { cle: "entite", texte: "Entité : ZZ Nord" },
    { cle: "service", texte: "Service : ZZ Compta" },
    { cle: "sortis", texte: "Sortis inclus" },
  ]);
  // Entite inconnue de la liste : l'identifiant reste lisible plutot qu'une puce vide.
  assert.deepEqual(filtresSalariesActifs({ entite: "99" }, entites), [{ cle: "entite", texte: "Entité : 99" }]);
});

// Derniere activite (Nuit, lot D2) : anciennete en relatif sur la date locale du dernier evenement, jamais le contenu.
test("dernière activité : relatif court, null ou vide = pas encore d'événement", () => {
  const ref = new Date(2026, 11, 3);  // 3 decembre 2026
  assert.equal(relatifDerniereActivite(null, ref), "");
  assert.equal(relatifDerniereActivite(undefined, ref), "");
  assert.equal(relatifDerniereActivite("", ref), "");
  assert.equal(relatifDerniereActivite("pas-une-date", ref), "");
  assert.equal(relatifDerniereActivite("2026-12-03", ref), "aujourd'hui");
  assert.equal(relatifDerniereActivite("2026-12-02", ref), "hier");
  assert.equal(relatifDerniereActivite("2026-11-29", ref), "il y a 4 j");
  assert.equal(relatifDerniereActivite("2026-11-19", ref), "il y a 2 sem.");
  assert.equal(relatifDerniereActivite("2026-04-03", ref), "il y a 8 mois");
  // Le jour de demain (fuseau) ne devient pas negatif.
  assert.equal(relatifDerniereActivite("2026-12-04", ref), "aujourd'hui");
});

test("fiche de l'inspecteur pour la lecture : ni service, ni poste, ni dates, même si la ligne les portait", () => {
  const u = { id: 7, matricule: "ZZ0412", nom: "Durand", prenom: "Camille", service: "ZZ Compta", date_arrivee: "2025-02-03", date_sortie: "2026-12-15" };
  const fiche = ficheSalarie(u, { ecrit: false, detaille: false, entite: "ZZ Nord", poste: "ZZ Comptable" });
  assert.deepEqual(fiche, [["Matricule", "ZZ0412", true], ["Filiale / entité", "ZZ Nord", false]]);
  const texte = JSON.stringify(fiche);
  for (const fuite of ["ZZ Compta", "ZZ Comptable", "2025", "2026", "Arrivée", "Sortie"]) assert.ok(!texte.includes(fuite), fuite);
});

test("fiche de l'inspecteur : rh et informatique inchangés (service, poste, arrivée, sortie)", () => {
  const u = { id: 7, matricule: "ZZ0412", service: "ZZ Compta", date_arrivee: "2025-02-03", date_sortie: "2026-12-15" };
  const libelles = ficheSalarie(u, { ecrit: true, detaille: true, entite: "ZZ Nord", poste: "ZZ Comptable" }).map(([l]) => l);
  assert.deepEqual(libelles, ["Matricule", "Filiale / entité", "Service", "Poste", "Arrivée", "Sortie"]);
});
