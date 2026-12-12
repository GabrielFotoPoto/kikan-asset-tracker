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
import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Donnee } from "./donnee.js";
import { chargerLangueInstance } from "./branding.js";
import { LANGUE_DEFAUT, definirLangue, langueActive, t } from "./i18n.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

const rendu = (texte) => renderToStaticMarkup(createElement(Donnee, null, texte));

describe("donnee saisie (critere 7 de #539)", () => {
  it("en anglais, une donnee saisie est balisee lang=fr, et son contenu est echappe", () => {
    definirLangue("en");
    assert.equal(rendu("Filiale Démo"), '<span lang="fr">Filiale Démo</span>');
    assert.equal(rendu("<b>x</b>"), '<span lang="fr">&lt;b&gt;x&lt;/b&gt;</span>');
  });

  it("en francais, le rendu est identique a l'actuel : aucune balise ajoutee", () => {
    assert.equal(rendu("Filiale Démo"), "Filiale Démo");
  });
});

describe("chargement de la langue d'instance (criteres 1 et 6 de #539)", () => {
  it("une reponse qui ne vient pas ne bloque pas l'affichage : francais apres le delai", async () => {
    const doc = { documentElement: { lang: "fr" } };
    await chargerLangueInstance(() => new Promise(() => {}), doc, 10);
    assert.equal(langueActive(), "fr");
    assert.equal(doc.documentElement.lang, "fr");
  });

  const faussePage = () => ({ documentElement: { lang: "fr" } });

  it("la langue renvoyee par GET /branding est appliquee a l'attribut lang avant le rendu", async () => {
    const doc = faussePage();
    await chargerLangueInstance(async () => ({ icone: null, langue: "en" }), doc);
    assert.equal(langueActive(), "en");
    assert.equal(doc.documentElement.lang, "en");
    assert.equal(t("cadre.connexion.se_connecter"), "Sign in");
  });

  it("sans langue dans la reponse, valeur inattendue ou serveur injoignable : francais", async () => {
    for (const lire of [async () => ({ icone: null }), async () => ({ langue: "de" }), async () => null, async () => { throw new Error("hors ligne"); }]) {
      definirLangue("en");
      const doc = faussePage();
      await chargerLangueInstance(lire, doc);
      assert.equal(langueActive(), "fr");
      assert.equal(doc.documentElement.lang, "fr");
    }
  });
});
