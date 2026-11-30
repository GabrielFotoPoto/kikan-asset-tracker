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
  actionsSalarie, choixStatutSalarie, colonnesTriSalaries, ficheSalarie, filtrerSalaries, libelleEntite, nomSalarie,
  salarieVerrouille, tonDeClasse, voitServiceEtDates,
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
// fiche. Une colonne de tirets laisserait croire que la donnee est vide.
test("service, poste et dates : réservés aux rôles rh et informatique (refus par défaut)", () => {
  assert.equal(voitServiceEtDates("rh"), true);
  assert.equal(voitServiceEtDates("informatique"), true);
  for (const role of ["lecture", "demandeur", "", undefined, null, "RH"]) assert.equal(voitServiceEtDates(role), false, String(role));
});

test("tri des salariés : le rôle lecture ne trie que sur ce qu'il reçoit", () => {
  assert.deepEqual(colonnesTriSalaries(false).map(([c]) => c), ["matricule", "nom_tri", "filiale", "statut"]);
  assert.deepEqual(colonnesTriSalaries(true).map(([c]) => c),
    ["matricule", "nom_tri", "filiale", "service", "poste", "statut", "date_arrivee"]);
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

// Les trois ecrans de la PR decident avec le meme predicat que le serveur (pas de test de role recopie a la main).
for (const fichier of ["pages/Users.jsx", "pages/Dashboard.jsx", "pages/Departures.jsx"]) {
  test(`${fichier} : colonnes de service et de dates soumises à voitServiceEtDates`, () => {
    const source = readFileSync(join(ici, fichier), "utf-8");
    assert.ok(/voitServiceEtDates\(user\.role\)/.test(source), "voitServiceEtDates(user.role) attendu");
  });
}
