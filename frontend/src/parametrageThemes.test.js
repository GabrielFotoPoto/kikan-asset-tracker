/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Mistral, Mistral AI).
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

// Refonte Nuit, lot E1 : les 14 sections du parametrage rangees en quatre themes, un theme par fichier de cartes.
// Ces tests garantissent qu'aucun reglage ne se perd au decoupage (aucune section orpheline ni rangee deux fois) et
// que chaque theme traite bien les sections qui lui sont confiees. Fichier en ASCII strict.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { SECTION_PAR_DEFAUT, SECTIONS_PARAMETRAGE } from "./parametrage.js";
import {
  SECTIONS_PAR_THEME, THEME_PAR_DEFAUT, THEMES_PARAMETRAGE, libelleTheme, resumeTheme, sectionsDuTheme, themeDeSection,
} from "./parametrageThemes.js";

const ici = dirname(fileURLToPath(import.meta.url));

// Fichier de cartes de chaque theme : un theme, un fichier.
const FICHIERS = {
  referentiels: "pages/parametres/ThemeReferentiels.jsx",
  support: "pages/parametres/ThemeSupport.jsx",
  connexion: "pages/parametres/ThemeConnexion.jsx",
  jetons: "pages/parametres/ThemeJetons.jsx",
};

test("quatre themes, chacun avec un libelle et un resume lisibles", () => {
  assert.equal(THEMES_PARAMETRAGE.length, 4);
  const cles = THEMES_PARAMETRAGE.map(([cle]) => cle);
  assert.equal(new Set(cles).size, 4);
  assert.deepEqual(cles, Object.keys(SECTIONS_PAR_THEME));
  for (const [cle, libelle, resume] of THEMES_PARAMETRAGE) {
    assert.ok(libelle.length > 3, cle);
    assert.ok(resume.length > 10, cle);
    assert.equal(libelleTheme(cle), libelle);
    assert.equal(resumeTheme(cle), resume);
  }
  assert.equal(libelleTheme("inconnu"), "");
  assert.equal(resumeTheme("inconnu"), "");
  assert.equal(THEME_PAR_DEFAUT, themeDeSection(SECTION_PAR_DEFAUT), "theme ouvert par defaut");
});

test("les 15 sections du parametrage sont rangees une seule fois, aucun theme vide", () => {
  const sections = SECTIONS_PARAMETRAGE.map(([cle]) => cle);
  const rangees = THEMES_PARAMETRAGE.flatMap(([theme]) => sectionsDuTheme(theme));
  assert.equal(rangees.length, sections.length);
  assert.deepEqual([...rangees].sort(), [...sections].sort());
  assert.equal(new Set(rangees).size, rangees.length, "section rangee dans deux themes");
  for (const [theme] of THEMES_PARAMETRAGE) {
    assert.ok(sectionsDuTheme(theme).length > 0, theme);
    for (const cle of sectionsDuTheme(theme)) assert.equal(themeDeSection(cle), theme, cle);
  }
});

test("une cle inconnue ou hors du parametrage n'a pas de theme", () => {
  assert.equal(themeDeSection("inconnue"), undefined);
  assert.equal(themeDeSection(""), undefined);
  assert.deepEqual(sectionsDuTheme("inconnu"), []);
});

test("chaque theme a son fichier et y traite exactement ses sections", () => {
  for (const [theme] of THEMES_PARAMETRAGE) {
    const source = readFileSync(join(ici, FICHIERS[theme]), "utf-8");
    const traitees = [...source.matchAll(/case "([a-z-]+)":/g)].map((m) => m[1]);
    assert.equal(new Set(traitees).size, traitees.length, `section traitee deux fois dans ${theme}`);
    assert.deepEqual([...traitees].sort(), [...sectionsDuTheme(theme)].sort(), theme);
    assert.ok(/export default function Theme/.test(source), `${theme} : composant de theme exporte`);
  }
});

test("la carte de reglages porte son etat en mot et en icone, et son bouton Enregistrer", () => {
  const source = readFileSync(join(ici, "components/parametres/CarteParametre.jsx"), "utf-8");
  assert.ok(/parametrage\.carte\.modifie/.test(source), "etat non enregistre en toutes lettres");
  assert.ok(/parametrage\.carte\.enregistre/.test(source), "etat enregistre en toutes lettres");
  assert.ok(/<IconeEtat nom=\{modifie \? "info" : "ok"\} \/>/.test(source), "icone de l'etat");
  assert.ok(/type="submit"/.test(source) && /parametrage\.carte\.enregistrer/.test(source), "bouton Enregistrer");
  assert.ok(/onSubmit=\{onEnregistrer\}/.test(source), "contenu de la carte en un seul formulaire");
});

test("l'ecran Parametrage ne porte plus les reglages : il dispatche vers le theme de la section", () => {
  const source = readFileSync(join(ici, "pages/Parametres.jsx"), "utf-8");
  assert.ok(/THEMES\[themeDeSection\(cle\)\]/.test(source), "aiguillage par theme");
  for (const composant of ["ListEditor", "Gammes", "Apparence", "Couts", "MergeTool", "PdfTemplate", "Etat", "AuthSso", "AuthLdap", "Courriel", "TicketsSettings"]) {
    assert.ok(!new RegExp(`function ${composant}\\(`).test(source), `${composant} encore dans Parametres.jsx`);
  }
});
