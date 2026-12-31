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
// gras (**...**, <strong>, <b>), italique (*...*, <i>, <em>), code (`...`, <code>),
// titres Markdown (## a ##### en ligne grasse), sauts de ligne (\n, <br>), paragraphes et blocs HTML
// (p, ul/ol/li, h1..h6, table/tr/td/th, pre), listes a puces (* / -), liens Markdown [texte](url)
// filtres par lienHttps, crochets echappes (\[, \]) et decodage unique des entites HTML de base.
// Seules les balises HTML connues sont retirees en conservant leur texte ; tout autre <...> reste du texte.
import { lienHttps } from "./support.js";

const PROFONDEUR_MAX = 2;

// Sentinelles internes entre passe 1 (retrait HTML) et passe 3 (inline), retirees de l'entree brute.
const M_GRAS_O = "\u0001";
const M_GRAS_F = "\u0002";
const M_ITAL_O = "\u0003";
const M_ITAL_F = "\u0004";
const M_CODE_O = "\u0005";
const M_CODE_F = "\u0006";
const RE_SENTINELLES = /[\u0001-\u0006]/g;

const BALISES_HTML_CONNUES = new Set([
  "a", "abbr", "address", "article", "aside", "audio",
  "b", "bdi", "bdo", "blockquote", "body", "br", "button",
  "caption", "cite", "code", "col", "colgroup",
  "data", "dd", "del", "details", "dfn", "div", "dl", "dt",
  "em", "embed",
  "fieldset", "figcaption", "figure", "footer", "form",
  "h1", "h2", "h3", "h4", "h5", "h6", "head", "header", "hr", "html",
  "i", "iframe", "input", "ins",
  "kbd", "label", "legend", "li", "link",
  "main", "map", "mark", "meta", "nav", "noscript",
  "object", "ol", "option", "output",
  "p", "param", "picture", "pre", "progress",
  "q", "rp", "rt", "ruby",
  "s", "samp", "script", "section", "select", "small", "source", "span", "strong", "style", "sub", "summary", "sup", "svg",
  "table", "tbody", "td", "template", "textarea", "tfoot", "th", "thead", "time", "title", "tr", "track",
  "u", "ul", "var", "video", "wbr",
]);

const BALISES_BLOC = new Set([
  "p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table", "pre", "blockquote", "hr",
]);
const BALISES_LIGNE = new Set(["tr", "div"]);
const BALISES_CELLULE = new Set(["td", "th"]);

const ENTITES_HTML = {
  lt: "<",
  gt: ">",
  amp: "&",
  quot: '"',
  "#39": "'",
  nbsp: "\u00a0",
};

const estLettreAscii = (ch) => (ch >= "a" && ch <= "z") || (ch >= "A" && ch <= "Z");
const estNomBalise = (ch) => estLettreAscii(ch) || (ch >= "0" && ch <= "9");
const estEspaceHorizontal = (ch) => ch === " " || ch === "\t";

// Recherche la fin '>' d'une balise : un guillemet ne compte qu'apres '=', et un '<' hors guillemets invalide la balise.
function trouverFinBalise(texte, depart) {
  let guillemet = null;
  let attendValeur = false;
  for (let i = depart; i < texte.length; i += 1) {
    const ch = texte[i];
    if (guillemet) {
      if (ch === guillemet) guillemet = null;
    } else if (ch === ">") {
      return { fin: i, eof: false, dansGuillemet: false };
    } else if (ch === "<") {
      return { fin: -1, eof: false, dansGuillemet: false };
    } else if (attendValeur && (ch === '"' || ch === "'")) {
      guillemet = ch;
      attendValeur = false;
    } else if (ch === "=") {
      attendValeur = true;
    } else if (!estEspaceHorizontal(ch) && ch !== "\n") {
      attendValeur = false;
    }
  }
  return { fin: -1, eof: true, dansGuillemet: guillemet !== null };
}

function sauterRetourLigneSuivant(texte, position) {
  let k = position;
  while (k < texte.length && estEspaceHorizontal(texte[k])) k += 1;
  return texte[k] === "\n" ? k + 1 : position;
}

// Passe 1 (O(n)) : retire les balises HTML connues sans reprendre d'attribut, et preserve les blocs / styles admis.
function nettoyerBalisesHtml(brut) {
  const texte = brut.replace(/\r\n?/g, "\n").replace(RE_SENTINELLES, "");
  let out = "";
  let plusDeChevron = false;
  let plusDeFinCommentaire = false;

  for (let i = 0; i < texte.length; ) {
    if (texte[i] !== "<" || plusDeChevron) {
      out += texte[i];
      i += 1;
      continue;
    }

    if (texte.startsWith("<!--", i)) {
      if (!plusDeFinCommentaire) {
        const finCom = texte.indexOf("-->", i + 4);
        if (finCom !== -1) {
          i = finCom + 3;
          continue;
        }
        plusDeFinCommentaire = true;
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

    const tag = texte.slice(debutNom, j).toLowerCase();
    if (!BALISES_HTML_CONNUES.has(tag)) {
      out += "<";
      i += 1;
      continue;
    }

    const res = trouverFinBalise(texte, j);
    if (res.fin === -1) {
      if (res.eof && !res.dansGuillemet) plusDeChevron = true;
      out += "<";
      i += 1;
      continue;
    }

    i = res.fin + 1;

    if (tag === "br") {
      out += "\n";
      i = sauterRetourLigneSuivant(texte, i);
    } else if (tag === "strong" || tag === "b") {
      out += fermante ? M_GRAS_F : M_GRAS_O;
    } else if (tag === "em" || tag === "i") {
      out += fermante ? M_ITAL_F : M_ITAL_O;
    } else if (tag === "code") {
      out += fermante ? M_CODE_F : M_CODE_O;
    } else if (tag === "li") {
      if (!fermante) {
        out = out.replace(/[ \t]+$/, "");
        if (out && !out.endsWith("\n")) out += "\n";
        out += "- ";
      } else {
        if (out && !out.endsWith("\n")) out += "\n";
        i = sauterRetourLigneSuivant(texte, i);
      }
    } else if (BALISES_CELLULE.has(tag)) {
      if (!fermante && out && !out.endsWith("\n") && !out.endsWith(" ") && !out.endsWith("\t")) {
        out += " ";
      }
    } else if (BALISES_LIGNE.has(tag)) {
      if (out && !out.endsWith("\n")) out += "\n";
      if (fermante) i = sauterRetourLigneSuivant(texte, i);
    } else if (BALISES_BLOC.has(tag)) {
      if (!(tag === "p" && !fermante && out.endsWith("- ")) && out && !out.endsWith("\n\n")) {
        out += out.endsWith("\n") ? "\n" : "\n\n";
      }
    }
  }

  return out;
}

// Decodage unique apres retrait des balises HTML : &lt;script&gt; devient du texte <script>, jamais une balise.
function decoderEntitesHtml(texte) {
  return texte.replace(/&(lt|gt|amp|quot|#39|nbsp);/g, (_, nom) => ENTITES_HTML[nom]);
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

function trouverFinBacktick(texte, depart) {
  for (let i = depart; i < texte.length; i += 1) {
    if (texte[i] === "\n") return -1;
    if (texte[i] === "`") return i;
  }
  return -1;
}

function trouverFinItalique(texte, depart) {
  for (let i = depart; i < texte.length; i += 1) {
    const ch = texte[i];
    if (ch === "\n") return { fin: -1, finLigne: i };
    if (ch === "*") {
      if (texte[i + 1] === "*") {
        i += 1;
        continue;
      }
      if (i > depart && !estEspaceHorizontal(texte[i - 1])) {
        return { fin: i, finLigne: -1 };
      }
    }
  }
  return { fin: -1, finLigne: texte.length };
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
  let parentheses = 0;
  for (let i = finLibelle + 2; i < texte.length; i += 1) {
    const ch = texte[i];
    if (ch === "\n" || ch === " " || ch === "\t") return null;
    if (ch === "(") {
      parentheses += 1;
    } else if (ch === ")") {
      if (parentheses === 0) {
        finUrl = i;
        break;
      }
      parentheses -= 1;
    }
  }
  if (finUrl === -1) return null;

  const libelle = texte.slice(depart + 1, finLibelle).replace(/\\([[\]])/g, "$1").replace(RE_SENTINELLES, "");
  const url = texte.slice(finLibelle + 2, finUrl).replace(RE_SENTINELLES, "");
  if (!libelle || !url) return null;
  return { libelle, url, suivant: finUrl + 1 };
}

// Garde l'adresse en texte pour http:// ou lien relatif ; masque les schemas dangereux (javascript:, data:, vbscript:, ...).
function adresseTexteAutorisee(url) {
  const propre = url.trim();
  if (!propre) return false;
  if (/^http:\/\/[^\s]+$/i.test(propre)) return true;
  return !/^[a-z][a-z0-9+.-]*:/i.test(propre);
}

// Passe 3 (O(n)) : analyse les marques en ligne dans un paragraphe ou un element de liste.
function analyserInline(texte, profondeur = 0) {
  const noeuds = [];
  let plusDeCodeHtml = false;
  let plusDeStrong = false;
  let plusDEm = false;
  let plusDeGras = false;
  let finLigneSansItalique = -1;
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

    if (ch === M_CODE_O) {
      if (!plusDeCodeHtml) {
        const fin = texte.indexOf(M_CODE_F, i + 1);
        if (fin !== -1) {
          const valeur = texte.slice(i + 1, fin).replace(RE_SENTINELLES, "");
          if (valeur.length > 0) noeuds.push({ type: "code", valeur });
          i = fin + 1;
          continue;
        }
        plusDeCodeHtml = true;
      }
      i += 1;
      continue;
    }

    if (ch === M_CODE_F) {
      i += 1;
      continue;
    }

    if (ch === "`") {
      const fin = trouverFinBacktick(texte, i + 1);
      if (fin !== -1) {
        const valeur = texte.slice(i + 1, fin).replace(RE_SENTINELLES, "");
        if (valeur.length > 0) {
          noeuds.push({ type: "code", valeur });
          i = fin + 1;
          continue;
        }
      }
      ajouterTexte(noeuds, "`");
      i += 1;
      continue;
    }

    if (ch === M_GRAS_O) {
      if (!plusDeStrong && profondeur < PROFONDEUR_MAX) {
        const fin = texte.indexOf(M_GRAS_F, i + 1);
        if (fin !== -1) {
          const contenu = analyserInline(texte.slice(i + 1, fin), profondeur + 1);
          if (contenu.length > 0) noeuds.push({ type: "gras", contenu });
          i = fin + 1;
          continue;
        }
        plusDeStrong = true;
      }
      i += 1;
      continue;
    }

    if (ch === M_GRAS_F) {
      i += 1;
      continue;
    }

    if (ch === M_ITAL_O) {
      if (!plusDEm && profondeur < PROFONDEUR_MAX) {
        const fin = texte.indexOf(M_ITAL_F, i + 1);
        if (fin !== -1) {
          const contenu = analyserInline(texte.slice(i + 1, fin), profondeur + 1);
          if (contenu.length > 0) noeuds.push({ type: "italique", contenu });
          i = fin + 1;
          continue;
        }
        plusDEm = true;
      }
      i += 1;
      continue;
    }

    if (ch === M_ITAL_F) {
      i += 1;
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
      if (i >= finLigneSansItalique && profondeur < PROFONDEUR_MAX && suiv && suiv !== "*" && suiv !== "\n" && !estEspaceHorizontal(suiv)) {
        const res = trouverFinItalique(texte, i + 1);
        if (res.fin !== -1) {
          const tranche = texte.slice(i + 1, res.fin);
          if (tranche.trim().length > 0) {
            noeuds.push({ type: "italique", contenu: analyserInline(tranche, profondeur + 1) });
            i = res.fin + 1;
            continue;
          }
        } else {
          finLigneSansItalique = res.finLigne;
        }
      }
      ajouterTexte(noeuds, "*");
      i += 1;
      continue;
    }

    if (ch === "[" && !plusDeCrochet) {
      if (texte.indexOf("](", i + 1) === -1 || texte.indexOf(")", i + 1) === -1) {
        plusDeCrochet = true;
      } else {
        const lien = lireLienMarkdown(texte, i);
        if (lien) {
          const sur = lienHttps(lien.url);
          if (sur) {
            noeuds.push({ type: "lien", href: sur, texte: lien.libelle });
          } else if (adresseTexteAutorisee(lien.url)) {
            ajouterTexte(noeuds, `${lien.libelle} (${lien.url})`);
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

function extraireTitre(ligne) {
  let i = 0;
  while (i < ligne.length && estEspaceHorizontal(ligne[i])) i += 1;
  let dieses = 0;
  while (ligne[i] === "#") {
    dieses += 1;
    i += 1;
  }
  if (dieses < 2 || dieses > 5 || !estEspaceHorizontal(ligne[i])) return null;
  while (i < ligne.length && estEspaceHorizontal(ligne[i])) i += 1;
  const texte = ligne.slice(i).trimEnd();
  return texte.length > 0 ? texte : null;
}

function extrairePuce(ligne) {
  let i = 0;
  while (i < ligne.length && estEspaceHorizontal(ligne[i])) i += 1;
  if ((ligne[i] !== "*" && ligne[i] !== "-") || !estEspaceHorizontal(ligne[i + 1])) return null;
  let j = i + 1;
  while (j < ligne.length && estEspaceHorizontal(ligne[j])) j += 1;
  return ligne.slice(j);
}

// Passe 2 (O(n)) : decoupe en paragraphes, titres en gras et listes a puces.
export function analyserResumeAvis(texte) {
  if (typeof texte !== "string" || !texte.trim()) return [];
  const propre = decoderEntitesHtml(nettoyerBalisesHtml(texte));
  const lignes = propre.split("\n");
  const blocs = [];
  let paragraphe = [];
  let liste = [];

  const aContenuVisible = (contenu) => contenu.some((n) => n.type !== "br");

  const viderParagraphe = () => {
    if (paragraphe.length === 0) return;
    const contenu = analyserInline(paragraphe.join("\n"));
    if (aContenuVisible(contenu)) blocs.push({ type: "paragraphe", contenu });
    paragraphe = [];
  };

  const viderListe = () => {
    if (liste.length === 0) return;
    const items = liste.map((l) => analyserInline(l)).filter(aContenuVisible);
    if (items.length > 0) blocs.push({ type: "liste", items });
    liste = [];
  };

  for (const ligne of lignes) {
    if (ligne.trim() === "") {
      viderParagraphe();
      viderListe();
      continue;
    }
    const titre = extraireTitre(ligne);
    if (titre !== null) {
      viderParagraphe();
      viderListe();
      const contenu = analyserInline(titre);
      if (contenu.length > 0) {
        const gras = contenu.length === 1 && contenu[0].type === "gras"
          ? contenu
          : [{ type: "gras", contenu }];
        blocs.push({ type: "paragraphe", contenu: gras });
      }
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
