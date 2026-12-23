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

// Tests du formulaire de modification d'un salarie : node --test frontend/src/ficheSalarie.test.js (aucune dependance).
import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
import { LANGUE_DEFAUT, definirLangue } from "./i18n.js";
import {
  CHAMPS_FORMULAIRE, actionPrincipaleFiche, chargeurDeFiche, ficheComplete, formulaireSalarie, libelleOngletFiche,
  lignesResumeFiche, lireContactFiche, ongletsFiche, premiereConnexionFiche, routeParcoursFiche,
} from "./ficheSalarie.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

const complete = {
  id: 4, matricule: "ZZ-004", acronyme: "ZZF", nom: "Fictif", prenom: "Alex", entite_id: 2, service: "Compta",
  code_poste: "ZZP", email: "alex.fictif@exemple.test", statut: "actif", date_arrivee: "2026-01-05", date_sortie: null,
  compteur_documents: 3, cree_le: "2026-01-01T00:00:00", maj_le: "2026-01-02T00:00:00",
};
// Forme de la liste GET /users pour rh et lecture : sans e-mail, acronyme ni champs techniques.
const reduite = { id: 4, matricule: "ZZ-004", nom: "Fictif", prenom: "Alex", entite_id: 2, service: "Compta",
  code_poste: "ZZP", statut: "actif", date_arrivee: "2026-01-05", date_sortie: null };

test("le formulaire reprend tous les champs de la fiche complete", () => {
  const f = formulaireSalarie(complete);
  assert.equal(f.email, "alex.fictif@exemple.test");
  assert.equal(f.acronyme, "ZZF");
  assert.equal(f.entite_id, 2);
  assert.equal(f.date_sortie, "");
  assert.deepEqual(Object.keys(f).sort(), [...CHAMPS_FORMULAIRE].sort());
});

test("le formulaire ne porte pas les champs techniques", () => {
  const f = formulaireSalarie(complete);
  for (const k of ["id", "compteur_documents", "cree_le", "maj_le"]) assert.ok(!(k in f), k);
});

test("une ligne de liste reduite n'est pas une fiche complete", () => {
  assert.equal(ficheComplete(reduite), false);
  assert.equal(ficheComplete(complete), true);
  assert.equal(ficheComplete(null), false);
});

test("une fiche complete sans e-mail (null) reste complete", () => {
  assert.equal(ficheComplete({ ...complete, email: null, acronyme: null }), true);
});

test("entite absente : chaine vide, pas undefined", () => {
  assert.equal(formulaireSalarie({ ...complete, entite_id: null }).entite_id, "");
});

// Lecture simulee : chaque demande attend que le test la resolve ou la rejette, dans l'ordre choisi.
function lectureManuelle() {
  const attentes = new Map();
  const lire = (id) => new Promise((resolve, reject) => attentes.set(id, { resolve, reject }));
  return { lire, attentes };
}

test("deux clics rapides : la premiere reponse arrivee en retard est ignoree", async () => {
  const { lire, attentes } = lectureManuelle();
  const chargeur = chargeurDeFiche(lire);
  const premier = chargeur.charger(1);
  const second = chargeur.charger(2);
  attentes.get(2).resolve({ ...complete, id: 2 });
  attentes.get(1).resolve({ ...complete, id: 1 });
  assert.deepEqual(await premier, { etat: "perimee" });
  const r = await second;
  assert.equal(r.etat, "ok");
  assert.equal(r.fiche.id, 2);
});

test("echec de lecture : erreur rendue (le formulaire se referme), pas de fiche", async () => {
  const { lire, attentes } = lectureManuelle();
  const chargeur = chargeurDeFiche(lire);
  const demande = chargeur.charger(1);
  const panne = new Error("Salarié introuvable");
  attentes.get(1).reject(panne);
  assert.deepEqual(await demande, { etat: "erreur", erreur: panne });
});

test("echec d'une demande perimee : ignore aussi", async () => {
  const { lire, attentes } = lectureManuelle();
  const chargeur = chargeurDeFiche(lire);
  const premier = chargeur.charger(1);
  const second = chargeur.charger(2);
  attentes.get(1).reject(new Error("panne"));
  attentes.get(2).resolve({ ...complete, id: 2 });
  assert.deepEqual(await premier, { etat: "perimee" });
  assert.equal((await second).etat, "ok");
});

test("fiche reduite recue : incomplete, jamais ouverte en modification", async () => {
  const chargeur = chargeurDeFiche(async () => reduite);
  assert.deepEqual(await chargeur.charger(4), { etat: "incomplete" });
});

test("Annuler pendant la lecture : la reponse arrivee ensuite est ignoree", async () => {
  const { lire, attentes } = lectureManuelle();
  const chargeur = chargeurDeFiche(lire);
  const demande = chargeur.charger(1);
  chargeur.abandonner();
  attentes.get(1).resolve(complete);
  assert.deepEqual(await demande, { etat: "perimee" });
});

// ---- Fiche 360° (lot D3) ----

test("fiche 360° : onglets bornés au rôle (un onglet non permis n'existe pas)", () => {
  assert.deepEqual(ongletsFiche("informatique"), ["resume", "materiel", "acces", "parcours", "tickets"]);
  assert.deepEqual(ongletsFiche("rh"), ["resume", "materiel", "acces", "parcours"]);
  assert.deepEqual(ongletsFiche("lecture"), ["resume", "materiel"]);
  assert.deepEqual(ongletsFiche("demandeur"), ["resume", "materiel"]);
  assert.equal(libelleOngletFiche("resume"), "Résumé");
  assert.equal(libelleOngletFiche("materiel"), "Matériel");
  assert.equal(libelleOngletFiche("acces"), "Accès");
  assert.equal(libelleOngletFiche("parcours"), "Parcours");
  assert.equal(libelleOngletFiche("tickets"), "Tickets");
});

test("fiche 360° : route du parcours selon l'état (arrivée si prévu, départ sinon)", () => {
  assert.equal(routeParcoursFiche({ id: 3, statut: "prevu" }), "/arrivee/3");
  assert.equal(routeParcoursFiche({ id: 4, statut: "actif" }), "/parcours/depart/4");
  assert.equal(routeParcoursFiche({ id: 5, statut: "en_depart" }), "/parcours/depart/5");
  assert.equal(routeParcoursFiche({ id: 6, statut: "sorti" }), "/parcours/depart/6");
});

test("action principale : lecture aucune, selon l'état pour rh et informatique", () => {
  assert.equal(actionPrincipaleFiche({ id: 3, statut: "actif" }, "lecture"), null);
  assert.equal(actionPrincipaleFiche({ id: 3, statut: "sorti" }, "informatique"), null);
  assert.deepEqual(actionPrincipaleFiche({ id: 3, statut: "prevu" }, "rh"),
    { libelle: "Continuer l'arrivée", type: "lien", to: "/arrivee/3" });
  assert.deepEqual(actionPrincipaleFiche({ id: 4, statut: "en_depart" }, "informatique"),
    { libelle: "Suivre le départ", type: "lien", to: "/depart/4" });
  assert.deepEqual(actionPrincipaleFiche({ id: 5, statut: "actif" }, "informatique"),
    { libelle: "Remettre du matériel", type: "lien", to: "/remises?user=5" });
  assert.deepEqual(actionPrincipaleFiche({ id: 5, statut: "actif" }, "rh"), { libelle: "Modifier la fiche", type: "modifier" });
});

test("résumé de la fiche : courriel et acronyme réservés à l'informatique, même si la ligne les porte", () => {
  const u = { id: 7, matricule: "M-7", acronyme: "ABC", email: "a.b@exemple.test", service: "Paie", date_arrivee: "2026-01-05", date_sortie: "2026-12-31" };
  const info = lignesResumeFiche(u, { role: "informatique", entite: "Filiale fictive", poste: "Comptable" }).map(([l]) => l);
  assert.deepEqual(info, ["Matricule", "Acronyme", "E-mail", "Filiale / entité", "Service", "Poste", "Arrivée", "Sortie"]);
  const rh = lignesResumeFiche(u, { role: "rh", entite: "Filiale fictive", poste: "Comptable" }).map(([l]) => l);
  assert.deepEqual(rh, ["Matricule", "Filiale / entité", "Service", "Poste", "Arrivée", "Sortie"]);
  assert.ok(!JSON.stringify(rh).includes("exemple.test") && !JSON.stringify(rh).includes("ABC"));
});

test("résumé de la fiche, role lecture : ni service, ni poste, ni dates, ni courriel, même si la ligne les portait", () => {
  const u = { id: 7, matricule: "ZZ0412", email: "durand@exemple.test", service: "ZZ Compta", date_arrivee: "2025-02-03", date_sortie: "2026-12-15" };
  const fiche = lignesResumeFiche(u, { role: "lecture", entite: "ZZ Nord", poste: "ZZ Comptable" });
  assert.deepEqual(fiche, [["Matricule", "ZZ0412", true], ["Filiale / entité", "ZZ Nord", false]]);
  const texte = JSON.stringify(fiche);
  for (const fuite of ["ZZ Compta", "ZZ Comptable", "2025", "2026", "exemple.test", "Arrivée", "Sortie"]) assert.ok(!texte.includes(fuite), fuite);
});

test("résumé de la fiche : champ absent de la ligne non affiché (pas de faux tiret), dernière activité seulement si reçue", () => {
  const ligneRh = { id: 9, matricule: "M-9", service: "Paie", statut: "actif", date_arrivee: "2026-01-05", date_sortie: null };
  const rh = lignesResumeFiche(ligneRh, { role: "rh", entite: "Filiale fictive", poste: "" }).map(([l]) => l);
  assert.deepEqual(rh, ["Matricule", "Filiale / entité", "Service", "Poste", "Arrivée", "Sortie"]);
  const avecActivite = lignesResumeFiche({ ...ligneRh, derniere_activite: "2026-11-30" }, { role: "rh", entite: "", poste: "" }).map(([l]) => l);
  assert.ok(avecActivite.includes("Dernière activité Kikan"));
  const lecture = lignesResumeFiche({ ...ligneRh, derniere_activite: "2026-11-30" }, { role: "lecture", entite: "", poste: "" }).map(([l]) => l);
  assert.ok(!lecture.includes("Dernière activité Kikan"));
});

test("en anglais, onglets, action principale et resume de la fiche 360 passent en en-GB", () => {
  definirLangue("en");
  assert.equal(libelleOngletFiche("resume"), "Summary");
  assert.equal(libelleOngletFiche("materiel"), "Equipment");
  assert.equal(actionPrincipaleFiche({ id: 5, statut: "actif" }, "informatique").libelle, "Hand over equipment");
  assert.equal(actionPrincipaleFiche({ id: 5, statut: "prevu" }, "rh").libelle, "Continue onboarding");
  const lignes = lignesResumeFiche({ id: 9, matricule: "M-9", service: "Payroll", statut: "actif", date_arrivee: "2026-01-05", date_sortie: null, derniere_activite: null }, { role: "rh", entite: "North", poste: "Analyst" });
  assert.deepEqual(lignes.map(([l]) => l), ["Employee ID", "Subsidiary / entity", "Department", "Role", "Start date", "Leave date", "Last Kikan activity"]);
  assert.equal(lignes[6][1], "Not yet");
});

// La liste GET /users ne porte plus l'e-mail ni l'acronyme : l'informatique les lit dans la fiche a l'ouverture du panneau.
const resume = (u) => lignesResumeFiche(u, { role: "informatique", entite: "ZZ Nord", poste: "" });

test("panneau, informatique : e-mail et acronyme affiches une fois la fiche lue", async () => {
  const contact = await lireContactFiche(async (id) => ({ ...complete, id }), 4);
  assert.equal(contact.etat, "ok");
  const valeurs = Object.fromEntries(resume({ ...reduite, ...contact.champs }));
  assert.equal(valeurs["E-mail"], "alex.fictif@exemple.test");
  assert.equal(valeurs["Acronyme"], "ZZF");
});

test("panneau : seuls l'e-mail et l'acronyme sont repris de la fiche, la ligne de liste garde le reste", async () => {
  const contact = await lireContactFiche(async () => ({ ...complete, nom: "Autre" }), 4);
  assert.deepEqual(contact.champs, { acronyme: "ZZF", email: "alex.fictif@exemple.test" });
});

test("panneau : lecture en echec (reseau ou 404) : champs de la liste gardes, aucun e-mail ni acronyme vide", async () => {
  const erreur = new Error("Utilisateur introuvable");
  const contact = await lireContactFiche(async () => { throw erreur; }, 4);
  assert.deepEqual(contact, { etat: "erreur", erreur, champs: {} });
  const libelles = resume({ ...reduite, ...contact.champs }).map(([l]) => l);
  assert.ok(!libelles.includes("E-mail") && !libelles.includes("Acronyme"));
  assert.ok(libelles.includes("Matricule") && libelles.includes("Service"));
});

test("panneau : fiche recue sans e-mail ni acronyme (vue reduite) : incomplete, rien d'affiche", async () => {
  const contact = await lireContactFiche(async () => reduite, 4);
  assert.deepEqual(contact, { etat: "incomplete", champs: {} });
});

test("première connexion : permise, à valider, ou aucune ligne", () => {
  const ligne = (premiere_liaison) => premiereConnexionFiche({ ...reduite, premiere_liaison });
  assert.deepEqual(ligne({ liee: false, jusqu_au: "2027-03-23", a_valider: false }), { texte: "Permise jusqu'au 23/03/2027", aValider: false });
  assert.deepEqual(ligne({ liee: false, jusqu_au: null, a_valider: true }), { texte: "À valider par l'informatique", aValider: true });
  assert.equal(ligne({ liee: true, jusqu_au: null, a_valider: false }), null);
  assert.equal(ligne({ liee: false, jusqu_au: null, a_valider: false }), null);
  assert.equal(premiereConnexionFiche(reduite), null);
});
