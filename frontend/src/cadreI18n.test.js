/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { LANGUE_DEFAUT, definirLangue, t } from "./i18n.js";
import { ACCUEIL, A_VALIDER, SECTIONS, fil, libelleEntree, libelleSection, titreDocument, titreEcran, titreIntrouvable } from "./nav.js";
import { annonceResultats, groupesPalette } from "./palette.js";
import { messageConnexion } from "./connexion.js";
import { choixTheme } from "./theme.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

describe("i18n cadre (lot L4)", () => {
  it("nav : libelles, fil d'Ariane et titres d'ecran en francais et en anglais", () => {
    assert.equal(ACCUEIL.label, "Aujourd'hui");
    assert.equal(A_VALIDER.label, "À valider");
    assert.equal(libelleSection(SECTIONS[0]), "Parc");
    assert.equal(libelleEntree(SECTIONS[0].items[0]), "Matériel");
    assert.equal(titreDocument("/materiel"), "Matériel - Kikan");
    assert.equal(titreEcran("/", null), "Connexion - Kikan");
    assert.equal(titreIntrouvable(), "Page introuvable - Kikan");

    definirLangue("en");
    assert.equal(ACCUEIL.label, "Today");
    assert.equal(A_VALIDER.label, "To approve");
    assert.equal(libelleSection(SECTIONS[0]), "Equipment");
    assert.equal(libelleEntree(SECTIONS[0].items[0]), "Equipment");
    assert.deepEqual(fil("/sorties"), [{ label: "People" }, { label: "Departures" }]);
    assert.deepEqual(fil("/signer/remise/1"), [{ label: "Equipment" }, { label: "Handovers", to: "/remises" }, { label: "Signature" }]);
    assert.equal(titreDocument("/"), "Today - Kikan");
    assert.equal(titreDocument("/journal"), "Audit log - Kikan");
    assert.equal(titreDocument("/mes-tickets"), "My tickets - Kikan");
    assert.equal(titreEcran("/", null), "Sign in - Kikan");
    assert.equal(titreEcran("/sso", null), "Microsoft 365 sign-in - Kikan");
    assert.equal(titreEcran("/reinitialisation", null), "Password reset - Kikan");
    assert.equal(titreEcran("/", { role: "informatique", mustChange: true }), "Change password - Kikan");
    assert.equal(titreEcran("/inconnu", { role: "informatique" }, true), "Page not found - Kikan");
    assert.equal(titreIntrouvable(), "Page not found - Kikan");
  });

  it("palette : groupes et annonces pluriel en francais et en anglais", () => {
    const rep = {
      pages: [{ cle: "p1", libelle: "Matériel", vers: "/materiel", section: "Parc" }],
      actions: [{ cle: "a1", libelle: "Ajouter", vers: "/materiel" }],
      resultats: {
        materiel: [{ id: 1, marque: "Dell", modele: "X1" }],
        utilisateurs: [{ id: 2, prenom: "Ada", nom: "Lovelace" }],
        tickets: [{ id: 3, titre: "Ecran" }],
      },
    };
    assert.equal(annonceResultats(1, "x"), "1 résultat, flèches haut et bas pour parcourir");
    assert.equal(annonceResultats(2, "x"), "2 résultats, flèches haut et bas pour parcourir");

    definirLangue("en");
    const g = groupesPalette(rep);
    assert.deepEqual(g.map((x) => x.label), ["Equipment", "Employees", "Tickets", "Pages", "Actions"]);
    assert.equal(g[0].items[0].indice, "Opens Equipment");
    assert.equal(annonceResultats(1, "x"), "1 result, use up and down arrows to browse");
    assert.equal(annonceResultats(2, "x"), "2 results, use up and down arrows to browse");
    assert.equal(annonceResultats(0, "zz"), 'No results for "zz"');
    assert.equal(annonceResultats(0, ""), "No entries available");
    assert.equal(annonceResultats(5, "x", true), "Searching");
  });

  it("connexion : message 401 uniforme en francais et en anglais (sans enumeration)", () => {
    assert.equal(messageConnexion(401, "x"), "Identifiant ou mot de passe incorrect.");
    definirLangue("en");
    const enMsg = messageConnexion(401, "x");
    assert.equal(enMsg, "Incorrect username or password.");
    assert.doesNotMatch(enMsg, /session|expir|unknown|exist/i);
    assert.equal(messageConnexion(429, "Rate limited"), "Rate limited");
  });

  it("theme : choix traduits en anglais, Nuit devient Night", () => {
    assert.deepEqual(choixTheme(), [["systeme", "Système"], ["clair", "Clair"], ["sombre", "Nuit"]]);
    definirLangue("en");
    assert.deepEqual(choixTheme(), [["systeme", "System"], ["clair", "Light"], ["sombre", "Night"]]);
  });
});

// Composants partages ou du francais reste ecrit en dur (anterieur). Ne rien ajouter a cette liste : la vider au fil des lots.
// Bouton n'y est que pour des noms de touches du clavier.
const FRANCAIS_EN_DUR = [
  "Autocomplete.jsx", "DupliquerMateriel.jsx", "State.jsx", "ThTri.jsx",
  "charte/BadgeSuspicion.jsx", "charte/Bouton.jsx", "charte/DialogueSuppression.jsx", "charte/Tableau.jsx",
];

describe("i18n composants partages", () => {
  it("aucun texte francais en dur (lettre accentuee hors commentaire) hors des exceptions connues", () => {
    const racine = new URL("./components/", import.meta.url);
    const fautifs = readdirSync(racine, { recursive: true }).map((f) => f.replaceAll("\\", "/"))
      .filter((f) => f.endsWith(".jsx"))
      .filter((f) => /[\u00c0-\u00ff]/.test(readFileSync(new URL(f, racine), "utf8")
        .replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "")));
    assert.deepEqual(fautifs.sort(), [...FRANCAIS_EN_DUR].sort());
  });

  it("lien externe et interrupteur : textes en francais et en anglais", () => {
    const cles = ["cadre.lien_externe.nouvelle_fenetre", "cadre.interrupteur.active", "cadre.interrupteur.desactive"];
    assert.deepEqual(cles.map((c) => t(c)), ["(nouvelle fenêtre)", "Activé", "Désactivé"]);
    definirLangue("en");
    assert.deepEqual(cles.map((c) => t(c)), ["(new window)", "On", "Off"]);
  });
});
