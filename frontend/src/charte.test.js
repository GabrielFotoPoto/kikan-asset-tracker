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

// Logique de la charte : raccourcis clavier, theme, statuts, icones de menu, anneau SVG et mise en forme de la palette (fonctions pures).
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  actionListe, enregistrerLettres, estOuverturePalette, estSaisie, estValidation, lettresActives, validationClavier,
  libelleTouche, rangSuivant,
} from "./raccourcis.js";
import { appliquerTheme, attributTheme, CHOIX_THEME, lireTheme } from "./theme.js";
import { statut, TONS } from "./statuts.js";
import { annonceResultats, groupesPalette, optionSuivante } from "./palette.js";
import { ICONES_MENU, formesIconeMenu, pourcentageAnneau, nomAccessibleAnneau } from "./iconesMenu.js";
import { ACCUEIL, A_VALIDER, SECTIONS } from "./nav.js";
import { readFileSync } from "node:fs";

const stockage = (init = {}) => {
  const d = { ...init };
  return { getItem: (k) => (k in d ? d[k] : null), setItem: (k, v) => { d[k] = String(v); }, removeItem: (k) => { delete d[k]; }, d };
};
const casse = { getItem() { throw new Error("prive"); }, setItem() { throw new Error("prive"); }, removeItem() { throw new Error("prive"); } };
const champ = (tagName, type) => ({ tagName, type });
const touche = (key, extra = {}) => ({ key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, target: champ("TR"), ...extra });

test("une saisie garde ses lettres ; une case, un bouton ou une ligne non", () => {
  assert.ok(estSaisie(champ("INPUT", "text")));
  assert.ok(estSaisie(champ("INPUT", "")));
  assert.ok(estSaisie(champ("TEXTAREA")));
  assert.ok(estSaisie(champ("SELECT")));
  assert.ok(estSaisie({ tagName: "DIV", isContentEditable: true }));
  assert.ok(!estSaisie(champ("INPUT", "checkbox")));
  assert.ok(!estSaisie(champ("BUTTON")));
  assert.ok(!estSaisie(champ("TR")));
  assert.ok(!estSaisie(null));
});

test("Ctrl K et Cmd K ouvrent la palette ; Alt ou Maj non", () => {
  assert.ok(estOuverturePalette(touche("k", { ctrlKey: true })));
  assert.ok(estOuverturePalette(touche("K", { metaKey: true })));
  assert.ok(!estOuverturePalette(touche("k", { ctrlKey: true, altKey: true })));
  assert.ok(!estOuverturePalette(touche("k", { ctrlKey: true, shiftKey: true })));
  assert.ok(!estOuverturePalette(touche("k")));
});

const formulaire = (bouton, attr = null) => ({ getAttribute: (k) => (k === "data-ctrl-entree" ? attr : null), querySelector: () => bouton });
const dans = (form) => ({ tagName: "INPUT", closest: (s) => (s === "form" ? form : null) });

test("Ctrl Entree valide le formulaire qui contient le focus, par son bouton d'envoi", () => {
  const bouton = { disabled: false };
  const form = formulaire(bouton);
  assert.deepEqual(validationClavier(touche("Enter", { ctrlKey: true, target: dans(form) })), { form, bouton });
  assert.equal(validationClavier(touche("Enter", { ctrlKey: true, target: { tagName: "DIV", closest: () => null } })), null);
  assert.equal(validationClavier(touche("Enter", { target: dans(form) })), null);
  assert.ok(estValidation(touche("Enter", { metaKey: true })));
});

test("Ctrl Entree ne fait rien : bouton desactive ou absent, touche maintenue, suppression", () => {
  assert.equal(validationClavier(touche("Enter", { ctrlKey: true, target: dans(formulaire({ disabled: true })) })), null);
  assert.equal(validationClavier(touche("Enter", { ctrlKey: true, target: dans(formulaire(null)) })), null);
  assert.equal(validationClavier(touche("Enter", { ctrlKey: true, repeat: true, target: dans(formulaire({ disabled: false })) })), null);
  assert.equal(validationClavier(touche("Enter", { ctrlKey: true, target: dans(formulaire({ disabled: false }, "non")) })), null);
});

test("liste : fleches toujours, lettres seulement si activees et hors saisie", () => {
  assert.equal(actionListe(touche("ArrowDown"), { lettres: false }), "suivant");
  assert.equal(actionListe(touche("Home"), { lettres: false }), "premier");
  assert.equal(actionListe(touche("Enter"), { lettres: false }), "ouvrir");
  assert.equal(actionListe(touche("j"), { lettres: true }), "suivant");
  assert.equal(actionListe(touche("k"), { lettres: true }), "precedent");
  assert.equal(actionListe(touche("e"), { lettres: true }), "modifier");
  assert.equal(actionListe(touche("r"), { lettres: true }), "actualiser");
  assert.equal(actionListe(touche("j"), { lettres: false }), null);
  assert.equal(actionListe(touche("J", { shiftKey: true }), { lettres: true }), null);
  assert.equal(actionListe(touche("j", { target: champ("INPUT", "search") }), { lettres: true }), null);
  assert.equal(actionListe(touche("j", { ctrlKey: true }), { lettres: true }), null);
  assert.equal(actionListe(touche("x"), { lettres: true }), null);
});

test("rang suivant borne aux extremites", () => {
  assert.equal(rangSuivant("suivant", 2, 3), 2);
  assert.equal(rangSuivant("suivant", -1, 3), 0);
  assert.equal(rangSuivant("precedent", 0, 3), 0);
  assert.equal(rangSuivant("dernier", 0, 3), 2);
  assert.equal(rangSuivant("premier", 2, 3), 0);
  assert.equal(rangSuivant("suivant", 0, 0), -1);
});

test("lettres seules : actives par defaut, desactivables, et sures en navigation privee", () => {
  const s = stockage();
  assert.ok(lettresActives(s));
  enregistrerLettres(false, s);
  assert.equal(s.d.kikan_raccourcis_lettres, "non");
  assert.ok(!lettresActives(s));
  enregistrerLettres(true, s);
  assert.ok(lettresActives(s));
  assert.ok(lettresActives(casse));
  assert.doesNotThrow(() => enregistrerLettres(false, casse));
});

test("libelle des touches : Cmd sur Mac, Ctrl ailleurs", () => {
  assert.equal(libelleTouche("Ctrl K", "MacIntel"), "Cmd K");
  assert.equal(libelleTouche("Ctrl Entrée", "Win32"), "Ctrl Entrée");
});

test("theme : le systeme par defaut, le theme sombre s'intitule Nuit, choix valides seulement", () => {
  assert.deepEqual(CHOIX_THEME, [["systeme", "Système"], ["clair", "Clair"], ["sombre", "Nuit"]]);
  assert.equal(lireTheme(stockage()), "systeme");
  assert.equal(lireTheme(stockage({ kikan_theme: "sombre" })), "sombre");
  assert.equal(lireTheme(stockage({ kikan_theme: "<script>" })), "systeme");
  assert.equal(lireTheme(casse), "systeme");
  assert.equal(attributTheme("clair"), "light");
  assert.equal(attributTheme("sombre"), "dark");
  assert.equal(attributTheme("systeme"), null);
});

test("theme : appliquer pose ou retire data-theme et memorise le choix", () => {
  const attrs = {};
  const racine = { setAttribute: (k, v) => { attrs[k] = v; }, removeAttribute: (k) => { delete attrs[k]; } };
  const s = stockage();
  appliquerTheme("sombre", racine, s);
  assert.equal(attrs["data-theme"], "dark");
  assert.equal(s.d.kikan_theme, "sombre");
  appliquerTheme("systeme", racine, s);
  assert.equal(attrs["data-theme"], undefined);
  assert.equal(s.d.kikan_theme, undefined);
  assert.doesNotThrow(() => appliquerTheme("clair", racine, casse));
});

test("statuts : libelle lisible et ton de la charte ; inconnu en neutre", () => {
  assert.deepEqual(statut("materiel", "non_restitue"), { libelle: "Non restitué", ton: "danger" });
  assert.deepEqual(statut("salarie", "en_depart"), { libelle: "En départ", ton: "attention" });
  assert.deepEqual(statut("ticket", "resolu"), { libelle: "Résolu", ton: "ok" });
  assert.deepEqual(statut("materiel", "inconnu"), { libelle: "inconnu", ton: "neutre" });
  assert.deepEqual(statut("rien", null), { libelle: "-", ton: "neutre" });
  for (const d of ["materiel", "salarie", "ticket"]) {
    for (const code of ["stock", "affecte", "actif", "sorti", "nouveau", "ferme"]) assert.ok(TONS.includes(statut(d, code).ton));
  }
});

const REPONSE = {
  pages: [{ cle: "page-materiel", libelle: "Matériel", vers: "/materiel", section: "Parc" }],
  actions: [{ cle: "action-salarie", libelle: "Ajouter un salarié", vers: "/utilisateurs", section: "" }],
  resultats: {
    materiel: [{ id: 3, marque: "Dell", modele: "X1", numero_serie: "SN-1", statut: "affecte" }],
    utilisateurs: [{ id: 9, nom: "Martin", prenom: "Alice", matricule: "M-042", statut: "actif" }],
  },
};

test("palette : groupes dans l'ordre, identifiants a part, statut lisible", () => {
  const g = groupesPalette(REPONSE);
  assert.deepEqual(g.map((x) => x.label), ["Matériel", "Salariés", "Pages", "Actions"]);
  assert.equal(g[0].items[0].id, "SN-1");
  assert.equal(g[0].items[0].sous, "Affecté");
  assert.equal(g[0].items[0].vers, "/materiel?asset=3");
  assert.deepEqual(groupesPalette(null), []);
  assert.deepEqual(groupesPalette({ pages: [], actions: [], resultats: {} }), []);
});

test("palette : aucune donnee personnelle dans l'adresse d'arrivee", () => {
  const salarie = groupesPalette(REPONSE)[1].items[0];
  assert.equal(salarie.vers, "/utilisateurs");
  assert.deepEqual(salarie.etat, { q: "M-042" });
  for (const it of groupesPalette(REPONSE).flatMap((x) => x.items)) {
    assert.ok(!/Martin|Alice|M-042/.test(it.vers), it.vers);
  }
});

test("palette : annonce des resultats et parcours en boucle", () => {
  assert.match(annonceResultats(3, "dell"), /^3 résultats/);
  assert.match(annonceResultats(1, "dell"), /^1 résultat,/);
  assert.equal(annonceResultats(0, "zz"), "Aucun résultat pour « zz »");
  assert.equal(annonceResultats(0, ""), "Aucune entrée disponible");
  assert.equal(annonceResultats(5, "x", true), "Recherche en cours");
  assert.equal(optionSuivante(2, 3, 1), 0);
  assert.equal(optionSuivante(0, 3, -1), 2);
  assert.equal(optionSuivante(0, 0, 1), 0);
});

test("icones de menu : chaque entree et chaque espace de nav.js possede un trace SVG valide", () => {
  const cheminsNav = [ACCUEIL.to, ...SECTIONS.flatMap((s) => s.items.map((i) => i.to))];
  const espacesNav = SECTIONS.map((s) => `espace:${s.id}`);
  assert.equal(cheminsNav.length, 17);
  assert.equal(espacesNav.length, 4);
  for (const chemin of [...cheminsNav, ...espacesNav, A_VALIDER.to, "/compte", "/mes-tickets", "/mon-materiel"]) {
    const formes = formesIconeMenu(chemin);
    assert.ok(Array.isArray(formes) && formes.length > 0, `icone manquante pour ${chemin}`);
    for (const [balise, attrs] of formes) {
      assert.ok(["path", "rect", "circle"].includes(balise), `${chemin} : balise SVG inattendue ${balise}`);
      assert.equal(typeof attrs, "object");
    }
  }
  assert.equal(formesIconeMenu("/route-inconnue"), null);
  assert.ok(Object.keys(ICONES_MENU).length >= 25);
});

test("anneau SVG de ratio : pourcentage entier borne entre 0 et 100 pour les classes CSS .k-arc-N", () => {
  assert.equal(pourcentageAnneau(0), 0);
  assert.equal(pourcentageAnneau(-12), 0);
  assert.equal(pourcentageAnneau((61 * 100) / 77), 79);
  assert.equal(pourcentageAnneau((10 * 100) / 77), 13);
  assert.equal(pourcentageAnneau(100), 100);
  assert.equal(pourcentageAnneau(145), 100);
  assert.equal(pourcentageAnneau(NaN), 0);
  assert.equal(pourcentageAnneau("abc"), 0);
});

test("anneau SVG : le nom accessible reprend exactement le texte visible « 79% » (RGAA 6.1, S24)", () => {
  assert.equal(nomAccessibleAnneau(79), ", 79%");
  assert.ok(nomAccessibleAnneau(0).includes("0%"));
  const jsx = readFileSync(new URL("./components/charte/CarteChiffre.jsx", import.meta.url), "utf8");
  assert.ok(jsx.includes("nomAccessibleAnneau(p)"));
  assert.ok(!jsx.includes("${p} %"), "plus de « 79 % » avec espace cote nom accessible");
});

test("cartes de chiffre et d'attention : le libelle precede le nombre dans le DOM (ordre de lecture), le nombre est place en premier par CSS", () => {
  const css = readFileSync(new URL("./styles.css", import.meta.url), "utf8");
  for (const [fichier, classeNombre, classeLibelle] of [
    ["./components/charte/CarteChiffre.jsx", "k-chiffre-n", "k-chiffre-l"],
    ["./components/charte/CarteAttention.jsx", "k-attention-n", "k-attention-l"],
  ]) {
    const source = readFileSync(new URL(fichier, import.meta.url), "utf8");
    const iLibelle = source.indexOf(`className="${classeLibelle}"`);
    const iNombre = source.indexOf(`className="${classeNombre}"`);
    assert.ok(iLibelle > 0 && iNombre > iLibelle, `${fichier} : le libelle doit preceder le nombre dans le DOM`);
    assert.ok(css.includes(`.${classeNombre} { order: -1;`), `${classeNombre} doit s'afficher en premier (order: -1)`);
  }
});
