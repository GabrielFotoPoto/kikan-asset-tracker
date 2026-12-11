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

import { readdirSync } from "node:fs";
import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import fr from "./i18n/fr.js";
import en from "./i18n/en.js";
import { LANGUE_DEFAUT, appliquerLangue, definirLangue, langueActive, localeActive, t, tn, traduire } from "./i18n.js";
import { formaterDate, formaterDateLongue, formaterMontant } from "./format.js";
import { collateur, trier } from "./tableau.js";
import { heureFin } from "./sessionChrono.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

const parametres = (texte) => [...texte.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

describe("parite des dictionnaires (criteres 9 et 10)", () => {
  it("fr.js et en.js ont exactement les memes cles", () => {
    assert.deepEqual(Object.keys(en).sort(), Object.keys(fr).sort());
  });

  it("chaque cle a les memes parametres {nom} dans les deux langues", () => {
    for (const cle of Object.keys(fr)) {
      assert.deepEqual(parametres(en[cle] ?? ""), parametres(fr[cle]), `parametres differents pour ${cle}`);
    }
  });

  it("aucune valeur n'est vide ni autre chose qu'un texte", () => {
    for (const [nom, dico] of [["fr", fr], ["en", en]]) {
      for (const [cle, valeur] of Object.entries(dico)) {
        assert.equal(typeof valeur, "string", `${nom}.${cle} n'est pas un texte`);
        assert.notEqual(valeur.trim(), "", `${nom}.${cle} est vide`);
      }
    }
  });

  it("une cle ajoutee d'un seul cote est detectee par la comparaison des cles", () => {
    const enIncomplet = { ...en };
    delete enIncomplet["cadre.connexion.se_connecter"];
    assert.notDeepEqual(Object.keys(enIncomplet).sort(), Object.keys(fr).sort());
  });

  it("les cles pluriel existent par paire one/other", () => {
    for (const cle of Object.keys(fr).filter((k) => k.endsWith(".one"))) {
      assert.ok(`${cle.slice(0, -4)}.other` in fr, `${cle} sans variante .other`);
    }
    for (const cle of Object.keys(fr).filter((k) => k.endsWith(".other"))) {
      assert.ok(`${cle.slice(0, -6)}.one` in fr, `${cle} sans variante .one`);
    }
  });
});

describe("domaines : un fichier par lot d'interface, sans collision", () => {
  const dossier = (langue) => new URL(`./i18n/${langue}/`, import.meta.url);
  const domaines = readdirSync(dossier("fr")).filter((n) => n.endsWith(".js")).map((n) => n.slice(0, -3)).sort();
  const charger = async (langue, domaine) => (await import(`./i18n/${langue}/${domaine}.js`)).default;

  it("fr/ et en/ ont les memes fichiers", () => {
    assert.deepEqual(readdirSync(dossier("en")).filter((n) => n.endsWith(".js")).map((n) => n.slice(0, -3)).sort(), domaines);
  });

  it("chaque cle porte le nom de son domaine, et a les memes cles dans les deux langues", async () => {
    for (const domaine of domaines) {
      const cles = Object.keys(await charger("fr", domaine)).sort();
      assert.deepEqual(Object.keys(await charger("en", domaine)).sort(), cles, `parite du domaine ${domaine}`);
      for (const cle of cles) assert.ok(cle.startsWith(`${domaine}.`), `${cle} n'est pas dans le domaine ${domaine}`);
    }
  });

  it("fr.js et en.js assemblent tous les domaines, sans cle ecrasee", async () => {
    for (const [langue, dico] of [["fr", fr], ["en", en]]) {
      let total = 0;
      for (const domaine of domaines) total += Object.keys(await charger(langue, domaine)).length;
      assert.equal(Object.keys(dico).length, total, `${langue} : un domaine manque dans l'assemblage ou une cle est en double`);
    }
  });
});

describe("langue active (critere 6)", () => {
  it("le francais est la langue par defaut", () => {
    assert.equal(langueActive(), "fr");
    assert.equal(localeActive(), "fr-FR");
    assert.equal(t("cadre.connexion.se_connecter"), "Se connecter");
  });

  it("en anglais, l'attribut lang du document et le libelle temoin de la connexion passent en anglais", () => {
    const doc = { documentElement: { lang: "fr" } };
    definirLangue("en");
    appliquerLangue(doc);
    assert.equal(doc.documentElement.lang, "en");
    assert.equal(localeActive(), "en-GB");
    assert.equal(t("cadre.connexion.se_connecter"), "Sign in");
  });

  it("une valeur hors liste blanche retombe sur le francais, jamais recopiee", () => {
    for (const valeur of ["de", "", null, undefined, "EN", "__proto__", "en-GB", 42, { toString: () => "en" }]) {
      definirLangue(valeur);
      assert.equal(langueActive(), "fr", `valeur ${String(valeur)}`);
    }
    const doc = { documentElement: { lang: "" } };
    appliquerLangue(doc);
    assert.equal(doc.documentElement.lang, "fr");
  });
});

describe("t() : parametres et repli (critere 10)", () => {
  const dicos = {
    fr: { a: "Bonjour {nom}", b: "Seulement francais", c: "Deux {x} et {x}" },
    en: { a: "Hello {nom}", c: "" },
  };

  it("remplace les parametres, sans interpreter le HTML ni les parametres absents", () => {
    assert.equal(traduire(dicos, "en", "a", { nom: "<b>Ada</b>" }), "Hello <b>Ada</b>");
    assert.equal(traduire(dicos, "en", "a", {}), "Hello {nom}");
    assert.equal(traduire(dicos, "en", "a"), "Hello {nom}");
    assert.equal(traduire(dicos, "fr", "c", { x: 1 }), "Deux 1 et 1");
  });

  it("une cle absente de l'anglais affiche le francais, jamais la cle brute", () => {
    assert.equal(traduire(dicos, "en", "b"), "Seulement francais");
  });

  it("une valeur anglaise vide est traitee comme absente", () => {
    assert.equal(traduire(dicos, "en", "c", { x: 7 }), "Deux 7 et 7");
  });

  it("une cle inconnue partout renvoie la cle, et les cles heritees d'Object sont ignorees", () => {
    assert.equal(traduire(dicos, "en", "inconnue"), "inconnue");
    assert.equal(traduire(dicos, "en", "constructor"), "constructor");
    assert.equal(traduire(dicos, "en", "__proto__"), "__proto__");
  });
});

describe("tn() : pluriel selon la langue", () => {
  it("francais : 0 et 1 au singulier, 2 au pluriel", () => {
    assert.equal(tn("commun.resultats", 0), "0 résultat");
    assert.equal(tn("commun.resultats", 1), "1 résultat");
    assert.equal(tn("commun.resultats", 2), "2 résultats");
  });

  it("anglais : 0 au pluriel, 1 au singulier", () => {
    definirLangue("en");
    assert.equal(tn("commun.resultats", 0), "0 results");
    assert.equal(tn("commun.resultats", 1), "1 result");
    assert.equal(tn("commun.resultats", 12), "12 results");
  });
});

describe("formats Intl selon la langue (critere 8)", () => {
  it("francais : montants, date longue, heure et tri comme aujourd'hui", () => {
    assert.equal(formaterMontant(1234.5), new Intl.NumberFormat("fr-FR", { style: "currency", currency: "EUR" }).format(1234.5));
    assert.match(formaterMontant(1234.5), /^1\s234,50\s€$/);
    assert.equal(formaterDateLongue(new Date(2026, 2, 4)), "Mercredi 4 mars 2026");
    assert.equal(formaterDate("2026-03-04"), "04/03/2026");
    assert.equal(heureFin(new Date(2026, 2, 4, 9, 5, 0), 0), "09:05");
    assert.equal(collateur().resolvedOptions().locale, "fr");
  });

  it("anglais (en-GB) : montant, date longue, heure et collateur en anglais", () => {
    definirLangue("en");
    assert.equal(formaterMontant(1234.5), "€1,234.50");
    assert.match(formaterDateLongue(new Date(2026, 2, 4)), /^Wednesday,? 4 March 2026$/);
    assert.equal(formaterDate("2026-03-04"), "04/03/2026");
    assert.equal(heureFin(new Date(2026, 2, 4, 15, 5, 0), 0), "15:05");
    assert.equal(collateur().resolvedOptions().locale, "en");
  });

  it("le tri garde l'ordre numerique et la neutralite aux accents dans les deux langues", () => {
    const items = [{ id: 1, n: "PC-10" }, { id: 2, n: "pc-2" }, { id: 3, n: "Écran" }, { id: 4, n: "ecran 2" }];
    for (const langue of ["fr", "en"]) {
      definirLangue(langue);
      assert.deepEqual(trier(items, "n").map((i) => i.id), [3, 4, 2, 1], langue);
    }
  });
});
