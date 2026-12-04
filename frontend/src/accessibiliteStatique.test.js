/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 * Licence GPLv3 (voir LICENSE).
 */

// Garde-fous statiques d'accessibilite et de CSP sur tout le code JSX (lot E8, #166) :
// - aucun attribut style= en ligne (separation presentation / structure, aucun style inline pour permettre style-src 'self' sans 'unsafe-inline') ;
// - aucun en-tete de colonne <th> vide (WCAG 1.3.1 / RGAA 5.7) ;
// - presence d'un repere <main id="contenu"> sur chaque ecran autonome hors coque ;
// - zones defilables en lecture seule (.k-exemple, .confirm-list, .k-visionneuse, .k-texte-charte, .apercu-lot)
//   accessibles au clavier via tabIndex={0} et nommees via aria-label (WCAG 2.1.1).
import { describe, test } from "node:test";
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

function numeroLigne(source, index) {
  return source.slice(0, index).split("\n").length;
}

export function stylesEnLigne(source) {
  const fautifs = [];
  for (const m of source.matchAll(/<[A-Za-z][^>]*?\bstyle\s*=/gs)) {
    fautifs.push(`ligne ${numeroLigne(source, m.index)} : ${m[0].replace(/\s+/g, " ").slice(0, 100)}`);
  }
  return fautifs;
}

export function enTetesVides(source) {
  const fautifs = [];
  for (const m of source.matchAll(/<th\b(?:\s[^>]*?)?(?:\/>|>\s*<\/th>)/g)) {
    fautifs.push(`ligne ${numeroLigne(source, m.index)} : ${m[0]}`);
  }
  return fautifs;
}

const CLASSES_DEFILABLES = /\b(k-exemple|confirm-list|k-visionneuse|k-texte-charte|apercu-lot)\b/;

export function ariaLabelSurSpanSansRole(source) {
  const fautifs = [];
  for (const m of source.matchAll(/<span\b[^>]*>/gs)) {
    if (!/\baria-label(ledby)?=/.test(m[0])) continue;
    if (/\brole=/.test(m[0])) continue;
    fautifs.push(`ligne ${numeroLigne(source, m.index)} : ${m[0].replace(/\s+/g, " ").slice(0, 120)}`);
  }
  return fautifs;
}

export function zonesDefilablesSansClavier(source) {
  const fautifs = [];
  for (const m of source.matchAll(/<(div|pre|ul|ol|section)\b/g)) {
    const balise = baliseDepuis(source, m.index);
    if (!CLASSES_DEFILABLES.test(balise)) continue;
    if (!/\btabIndex=\{0\}/.test(balise) || !/\baria-label(ledby)?=/.test(balise)) {
      fautifs.push(`ligne ${numeroLigne(source, m.index)} : ${balise.replace(/\s+/g, " ").slice(0, 120)}`);
    }
  }
  return fautifs;
}

test("detecteurs statiques : styles en ligne, th vides et zones defilables", () => {
  assert.equal(stylesEnLigne('<p style={{ marginTop: 8 }}>Texte</p>').length, 1);
  assert.deepEqual(stylesEnLigne('<p className="sans-marge-haut">Texte</p>'), []);

  assert.equal(enTetesVides("<tr><th></th></tr>").length, 1);
  assert.equal(enTetesVides("<tr><th /></tr>").length, 1);
  assert.deepEqual(enTetesVides('<tr><th scope="col"><span className="visually-hidden">Action</span></th></tr>'), []);

  assert.equal(zonesDefilablesSansClavier('<pre className="k-exemple">code</pre>').length, 1);
  assert.deepEqual(
    zonesDefilablesSansClavier('<pre className="k-exemple" tabIndex={0} role="region" aria-label="Exemple">code</pre>'),
    [],
  );

  assert.equal(ariaLabelSurSpanSansRole('<span aria-label="4 à traiter">4</span>').length, 1);
  assert.deepEqual(ariaLabelSurSpanSansRole('<span role="status" aria-label="4 à traiter">4</span>'), []);
  assert.deepEqual(
    ariaLabelSurSpanSansRole('<span>4<span className="visually-hidden"> à traiter</span></span>'),
    [],
  );
});

test("aucun attribut style= en ligne dans les composants et ecrans JSX", () => {
  const problemes = [];
  for (const f of fichiersJsx(RACINE)) {
    for (const err of stylesEnLigne(readFileSync(f, "utf8"))) {
      problemes.push(`${relative(RACINE, f)} ${err}`);
    }
  }
  assert.deepEqual(problemes, [], `Styles en ligne trouves :\n${problemes.join("\n")}`);
});

test("aucun en-tete de colonne <th> vide dans les ecrans JSX", () => {
  const problemes = [];
  for (const f of fichiersJsx(RACINE)) {
    for (const err of enTetesVides(readFileSync(f, "utf8"))) {
      problemes.push(`${relative(RACINE, f)} ${err}`);
    }
  }
  assert.deepEqual(problemes, [], `En-tetes <th> vides :\n${problemes.join("\n")}`);
});

test("toutes les zones defilables en lecture seule sont accessibles au clavier", () => {
  const problemes = [];
  for (const f of fichiersJsx(RACINE)) {
    for (const err of zonesDefilablesSansClavier(readFileSync(f, "utf8"))) {
      problemes.push(`${relative(RACINE, f)} ${err}`);
    }
  }
  assert.deepEqual(problemes, [], `Zones defilables sans tabIndex={0} ou aria-label :\n${problemes.join("\n")}`);
});

test("aucun aria-label sur un span sans role dans les ecrans JSX (NavPrincipale au moins)", () => {
  const problemes = [];
  for (const f of fichiersJsx(RACINE)) {
    for (const err of ariaLabelSurSpanSansRole(readFileSync(f, "utf8"))) {
      problemes.push(`${relative(RACINE, f)} ${err}`);
    }
  }
  assert.deepEqual(problemes, [], `aria-label sur span sans role trouve :\n${problemes.join("\n")}`);
});

test("les ecrans autonomes hors coque exposent un repere <main id=\"contenu\">", () => {
  const autonomes = [
    "pages/Login.jsx",
    "pages/ForcePassword.jsx",
    "pages/ResetPassword.jsx",
    "pages/SsoReturn.jsx",
  ];
  for (const rel of autonomes) {
    const source = readFileSync(join(RACINE, rel), "utf8");
    assert.match(source, /<main\b[^>]*\bid="contenu"/, `${rel} doit exposer <main id="contenu">`);
  }
});

// Texte de la charte (lot P5-1, RGAA 1.1 et 1.8) : la visionneuse garde ses zones defilables nommees et focusables, le texte
// extrait est un bloc natif <details> (aucun script de remplacement) et rien n'y est injecte comme HTML.
describe("PolicyViewer : texte de la charte", () => {
  const source = readFileSync(join(RACINE, "components/PolicyViewer.jsx"), "utf8");

  test("zones defilables k-visionneuse et k-texte-charte nommees et focusables", () => {
    assert.deepEqual(zonesDefilablesSansClavier(source), []);
    assert.match(source, /className="k-visionneuse"[^>]*tabIndex=\{0\}[^>]*role="region"[^>]*aria-label=/);
    assert.match(source, /className="k-texte-charte"[^>]*tabIndex=\{0\}[^>]*role="region"[^>]*aria-label=/);
  });

  test("bloc natif details/summary, texte echappe, aucun HTML injecte", () => {
    assert.match(source, /<details\b[^>]*onToggle=/);
    assert.match(source, /<summary>/);
    assert.doesNotMatch(source, /dangerouslySetInnerHTML|innerHTML/);
  });
});
