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

// Garde-fous statiques des infobulles natives (lot P5-15, RGAA 12.11) :
// - les attributs `title` porteurs d'information sont limites a une liste blanche revue, figee ici : tout nouvel
//   attribut fait echouer le test et oblige a trancher entre « complement d'usage » et « information essentielle »
//   (puis a l'inscrire dans docs/ACCESSIBILITE.md, section des derogations assumees) ;
// - chaque information essentielle de cette liste est doublee d'un texte visible dans le meme fichier.
import { test } from "node:test";
import { t } from "./i18n.js";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const RACINE = dirname(fileURLToPath(import.meta.url));

function fichiersJsx(dossier) {
  return readdirSync(dossier, { withFileTypes: true }).flatMap((e) => {
    const chemin = join(dossier, e.name);
    if (e.isDirectory()) return fichiersJsx(chemin);
    return e.name.endsWith(".jsx") ? [chemin] : [];
  });
}

function baliseDepuis(source, debut) {
  let profondeur = 0;
  for (let i = debut; i < source.length; i++) {
    const c = source[i];
    if (c === "{") profondeur++;
    else if (c === "}") profondeur--;
    else if (c === ">" && profondeur === 0) return source.slice(debut, i + 1);
  }
  return source.slice(debut);
}

// Attributs `title` des seules balises HTML (minuscules) : les proprietes `title` des composants (Empty, ...) en sont
// exclues. Renvoie un couple « fichier -> elements » trie, insensible aux numeros de ligne.
export function infobullesHtml(source) {
  const elements = [];
  for (const m of source.matchAll(/<([a-z][a-z0-9]*)\b/g)) {
    const balise = baliseDepuis(source, m.index);
    if (/\btitle=/.test(balise)) elements.push(m[1]);
  }
  return elements.sort();
}

// Liste blanche figee : chaque entree est classee dans docs/ACCESSIBILITE.md (annexe de la section des derogations).
// « complement d'usage » : l'infobulle n'ajoute qu'une aide de manipulation, le controle garde son libelle visible.
// « information essentielle » : le meme fichier doit afficher la precision en texte visible (test suivant).
const ATTENDU = {
  "components/ThTri.jsx": ["button", "th"],
  "components/charte/Tableau.jsx": ["th"],
  "pages/AssistantNouveauJeton.jsx": ["label"],
  "pages/ParametresJetons.jsx": ["span", "span"],
  "pages/Users.jsx": ["span"],
};

test("les infobulles title du frontend restent dans la liste blanche revue", () => {
  const trouve = {};
  for (const f of fichiersJsx(RACINE)) {
    const elements = infobullesHtml(readFileSync(f, "utf8"));
    if (elements.length) trouve[relative(RACINE, f).split("\\").join("/")] = elements;
  }
  assert.deepEqual(trouve, ATTENDU, "tout nouvel attribut title doit etre classe dans docs/ACCESSIBILITE.md");
});

test("chaque information essentielle de la liste blanche a un texte visible", () => {
  const source = (rel) => readFileSync(join(RACINE, rel), "utf8");

  // Users.jsx : sens de la colonne « Derniere activite Kikan » (date seule, sans contenu).
  assert.match(source("pages/Users.jsx"), /t\("comptes\.users\.aide_activite"\)/);
  assert.match(t("comptes.users.aide_activite"), /Dernière activité Kikan : la date du dernier événement, jamais son contenu\./);

  // ParametresJetons.jsx : usage (assistant / outil) et mode (strict / souple) des jetons de la liste (via i18n).
  const jetons = source("pages/ParametresJetons.jsx");
  const jetonsFr = source("i18n/fr/jetons.js");
  assert.match(jetons, /t\("jetons\.liste\.aide_existants"\)/);
  assert.match(jetonsFr, /Usage : un assistant agit pour une personne connectée/);
  assert.match(jetonsFr, /Mode : strict refuse une valeur absente des listes,\s+souple l'ajoute\./);

  // AssistantNouveauJeton.jsx : libelle complet du droit sous le libelle court, dans « Personnaliser ».
  assert.match(source("pages/AssistantNouveauJeton.jsx"), /\{court !== libelle && <span className="k-aide">\{libelle\}<\/span>\}/);
});
