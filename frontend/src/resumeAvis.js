/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google).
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

// Analyseur lineaire pour le champ « resume » des avis CERT-FR (contenu distant, non sur).
// Sous-ensemble autorise, limite aux marques observees dans les avis publics du CERT-FR :
// gras (**...**, <strong>, <b>), italique (*...*), sauts de ligne (\n, <br>), paragraphes,
// listes a puces (* / -), liens Markdown [texte](https://...) filtres par lienHttps,
// et crochets echappes (\[, \]). Toute autre balise est retiree en conservant son texte.
import { lienHttps } from "./support.js";

const PROFONDEUR_MAX = 2;

const estLettreAscii = (ch) => (ch >= "a" && ch <= "z") || (ch >= "A" && ch <= "Z");
const estNomBalise = (ch) => estLettreAscii(ch) || (ch >= "0" && ch <= "9") || ch === "-" || ch === ":";
const estEspaceHorizontal = (ch) => ch === " " || ch === "\t";

function trouverFinBalise(texte, depart) {
  let guillemet = null;
  for (let i = depart; i < texte.length; i += 1) {
    const ch = texte[i];
    if (guillemet) {
      if (ch === guillemet) guillemet = null;
    } else if (ch === '"' || ch === "'") {
      guillemet = ch;
    } else if (ch === ">") {
      return i;
    }
  }
  return -1;
}

// Passe 1 (O(n)) : retire les balises non autorisees et normalise <br>, <strong> et <b> sans reprendre d'attribut.
function nettoyerBalisesHtml(brut) {
  const texte = brut.replace(/\r\n?/g, "\n");
  let out = "";
  let plusDeChevron = false;

  for (let i = 0; i < texte.length; ) {
    if (texte[i] !== "<" || plusDeChevron) {
      out += texte[i];
      i += 1;
      continue;
    }

    if (texte.startsWith("<!--", i)) {
      const finCom = texte.indexOf("-->", i + 4);
      if (finCom !== -1) {
        i = finCom + 3;
        continue;
      }
      out += "<";
      i += 1;
      continue;
    }

    let j = i + 1;
    let fermante = false;
    if (texte[j] === "/") {
      fermante = true;
      j += 1;
    }

    if (j >= texte.length || !estLettreAscii(texte[j])) {
      out += "<";
      i += 1;
      continue;
    }

    const debutNom = j;
    while (j < texte.length && estNomBalise(texte[j])) j += 1;
    const apresNom = texte[j];
    if (apresNom !== ">" && apresNom !== "/" && apresNom !== " " && apresNom !== "\t" && apresNom !== "\n") {
      out += "<";
      i += 1;
      continue;
    }

    const fin = trouverFinBalise(texte, j);
    if (fin === -1) {
      plusDeChevron = true;
      out += "<";
      i += 1;
      continue;
    }

    const tag = texte.slice(debutNom, j).toLowerCase();
    i = fin + 1;

    if (tag === "br") {
      out += "\n";
      // Evite de doubler le saut de ligne quand <br/> est suivi directement d'un retour ligne dans la source.
      let k = i;
      while (k < texte.length && estEspaceHorizontal(texte[k])) k += 1;
      if (texte[k] === "\n") i = k + 1;
    } else if (tag === "strong" || tag === "b") {
      out += fermante ? "</strong>" : "<strong>";
    }
  }

  return out;
}

function ajouterTexte(noeuds, valeur) {
  if (!valeur) return;
  const dernier = noeuds[noeuds.length - 1];
  if (dernier && dernier.type === "texte") {
    dernier.valeur += valeur;
  } else {
    noeuds.push({ type: "texte", valeur });
  }
}

function trouverFinItalique(texte, depart) {
  for (let i = depart; i < texte.length; i += 1) {
    const ch = texte[i];
    if (ch === "\n") return -1;
    if (ch === "*") {
      if (texte[i + 1] === "*") {
        i += 1;
        continue;
      }
      if (i > depart && !estEspaceHorizontal(texte[i - 1])) {
        return i;
      }
    }
  }
  return -1;
}

function lireLienMarkdown(texte, depart) {
  let finLibelle = -1;
  for (let i = depart + 1; i < texte.length; i += 1) {
    const ch = texte[i];
    if (ch === "\n" || ch === "[") return null;
    if (ch === "\\" && (texte[i + 1] === "[" || texte[i + 1] === "]")) {
      i += 1;
      continue;
    }
    if (ch === "]") {
      finLibelle = i;
      break;
    }
  }
  if (finLibelle === -1 || texte[finLibelle + 1] !== "(") return null;

  let finUrl = -1;
  for (let i = finLibelle + 2; i < texte.length; i += 1) {
    const ch = texte[i];
    if (ch === "\n" || ch === " " || ch === "\t") return null;
    if (ch === ")") {
      finUrl = i;
      break;
    }
  }
  if (finUrl === -1) return null;

  const libelle = texte.slice(depart + 1, finLibelle).replace(/\\([[\]])/g, "$1");
  const url = texte.slice(finLibelle + 2, finUrl);
  if (!libelle || !url) return null;
  return { libelle, url, suivant: finUrl + 1 };
}

// Passe 3 (O(n)) : analyse les marques en ligne dans un paragraphe ou un element de liste.
function analyserInline(texte, profondeur = 0) {
  const noeuds = [];
  let plusDeStrong = false;
  let plusDeGras = false;
  let plusDItalique = false;
  let plusDeCrochet = false;

  for (let i = 0; i < texte.length; ) {
    const ch = texte[i];

    if (ch === "\n") {
      noeuds.push({ type: "br" });
      i += 1;
      continue;
    }

    if (ch === "\\" && (texte[i + 1] === "[" || texte[i + 1] === "]")) {
      ajouterTexte(noeuds, texte[i + 1]);
      i += 2;
      continue;
    }

    if (ch === "<" && texte.startsWith("<strong>", i)) {
      if (!plusDeStrong && profondeur < PROFONDEUR_MAX) {
        const fin = texte.indexOf("</strong>", i + 8);
        if (fin !== -1) {
          const contenu = analyserInline(texte.slice(i + 8, fin), profondeur + 1);
          if (contenu.length > 0) noeuds.push({ type: "gras", contenu });
          i = fin + 9;
          continue;
        }
        plusDeStrong = true;
      }
      i += 8;
      continue;
    }

    if (ch === "<" && texte.startsWith("</strong>", i)) {
      i += 9;
      continue;
    }

    if (ch === "*" && texte[i + 1] === "*") {
      if (!plusDeGras && profondeur < PROFONDEUR_MAX) {
        const fin = texte.indexOf("**", i + 2);
        if (fin === -1) {
          plusDeGras = true;
        } else {
          const tranche = texte.slice(i + 2, fin);
          if (tranche.trim().length > 0) {
            noeuds.push({ type: "gras", contenu: analyserInline(tranche, profondeur + 1) });
            i = fin + 2;
            continue;
          }
        }
      }
      ajouterTexte(noeuds, "**");
      i += 2;
      continue;
    }

    if (ch === "*") {
      const suiv = texte[i + 1];
      if (!plusDItalique && profondeur < PROFONDEUR_MAX && suiv && suiv !== "*" && suiv !== "\n" && !estEspaceHorizontal(suiv)) {
        const fin = trouverFinItalique(texte, i + 1);
        if (fin !== -1) {
          const tranche = texte.slice(i + 1, fin);
          if (tranche.trim().length > 0) {
            noeuds.push({ type: "italique", contenu: analyserInline(tranche, profondeur + 1) });
            i = fin + 1;
            continue;
          }
        } else if (texte.indexOf("*", i + 1) === -1) {
          plusDItalique = true;
        }
      }
      ajouterTexte(noeuds, "*");
      i += 1;
      continue;
    }

    if (ch === "[" && !plusDeCrochet) {
      if (texte.indexOf("](", i + 1) === -1) {
        plusDeCrochet = true;
      } else {
        const lien = lireLienMarkdown(texte, i);
        if (lien) {
          const sur = lienHttps(lien.url);
          if (sur) {
            noeuds.push({ type: "lien", href: sur, texte: lien.libelle });
          } else {
            ajouterTexte(noeuds, lien.libelle);
          }
          i = lien.suivant;
          continue;
        }
      }
    }

    ajouterTexte(noeuds, ch);
    i += 1;
  }

  return noeuds;
}

function extrairePuce(ligne) {
  let i = 0;
  while (i < ligne.length && estEspaceHorizontal(ligne[i])) i += 1;
  if ((ligne[i] !== "*" && ligne[i] !== "-") || !estEspaceHorizontal(ligne[i + 1])) return null;
  let j = i + 1;
  while (j < ligne.length && estEspaceHorizontal(ligne[j])) j += 1;
  return j < ligne.length ? ligne.slice(j) : null;
}

// Passe 2 (O(n)) : decoupe en paragraphes et listes a puces.
export function analyserResumeAvis(texte) {
  if (typeof texte !== "string" || !texte.trim()) return [];
  const propre = nettoyerBalisesHtml(texte);
  const lignes = propre.split("\n");
  const blocs = [];
  let paragraphe = [];
  let liste = [];

  const viderParagraphe = () => {
    if (paragraphe.length === 0) return;
    const contenu = analyserInline(paragraphe.join("\n"));
    if (contenu.length > 0) blocs.push({ type: "paragraphe", contenu });
    paragraphe = [];
  };

  const viderListe = () => {
    if (liste.length === 0) return;
    const items = liste.map((l) => analyserInline(l)).filter((c) => c.length > 0);
    if (items.length > 0) blocs.push({ type: "liste", items });
    liste = [];
  };

  for (const ligne of lignes) {
    if (ligne.trim() === "") {
      viderParagraphe();
      viderListe();
      continue;
    }
    const puce = extrairePuce(ligne);
    if (puce !== null) {
      viderParagraphe();
      liste.push(puce);
    } else {
      viderListe();
      paragraphe.push(ligne);
    }
  }
  viderParagraphe();
  viderListe();

  return blocs;
}
