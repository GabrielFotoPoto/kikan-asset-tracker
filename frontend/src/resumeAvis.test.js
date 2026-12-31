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

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { analyserResumeAvis } from "./resumeAvis.js";

const RACINE_SRC = path.resolve(import.meta.dirname);

function texteBrut(noeuds) {
  let out = "";
  for (const n of noeuds) {
    if (n.type === "texte" || n.type === "code") out += n.valeur;
    else if (n.type === "br") out += "\n";
    else if (n.type === "lien") out += n.texte;
    else if (n.contenu) out += texteBrut(n.contenu);
  }
  return out;
}

function collecterTypes(blocs) {
  const types = new Set();
  const parcourir = (noeuds) => {
    for (const n of noeuds) {
      types.add(n.type);
      if (n.contenu) parcourir(n.contenu);
    }
  };
  for (const b of blocs) {
    types.add(b.type);
    if (b.contenu) parcourir(b.contenu);
    if (b.items) {
      for (const item of b.items) parcourir(item);
    }
  }
  return types;
}

test("critere 1 : exemple CERT-FR avec span, ** et <br/> rendu en gras suivi de sauts de ligne sans balise visible", () => {
  const brut = '<span class="important-content">**[Mise a jour du 29 decembre 2026]**</span><br/>Premiere ligne.<br/>Seconde ligne.';
  const blocs = analyserResumeAvis(brut);
  assert.equal(blocs.length, 1);
  assert.equal(blocs[0].type, "paragraphe");
  assert.deepEqual(blocs[0].contenu, [
    { type: "gras", contenu: [{ type: "texte", valeur: "[Mise a jour du 29 decembre 2026]" }] },
    { type: "br" },
    { type: "texte", valeur: "Premiere ligne." },
    { type: "br" },
    { type: "texte", valeur: "Seconde ligne." },
  ]);
  const rendu = texteBrut(blocs[0].contenu);
  assert.ok(!rendu.includes("<span"), rendu);
  assert.ok(!rendu.includes("<br"), rendu);
  assert.ok(!rendu.includes("**"), rendu);
});

test("critere 1 bis : variantes reelles CERT-FR (strong, b, crochets echappes, italique, paragraphes, puces, lien https)", () => {
  const brut = [
    '<span style="color: #ff0000;"><strong>\\[Mise a jour du 28 janvier 2025\\]</strong></span>',
    "",
    "Faille de type *path traversal* dans <b>Serveur</b> et <code>Node.js</code>.",
    "Voir [bulletin](https://editeur.exemple.test/avis-1) et [relatif](/alerte/CERTFR-2025-ALE-001/).",
    "",
    "* premiere mesure ;",
    "    * sous-mesure ;",
    "- derniere mesure.",
  ].join("\n");

  const blocs = analyserResumeAvis(brut);
  assert.equal(blocs.length, 3);
  assert.deepEqual(blocs[0], {
    type: "paragraphe",
    contenu: [{ type: "gras", contenu: [{ type: "texte", valeur: "[Mise a jour du 28 janvier 2025]" }] }],
  });
  assert.equal(blocs[1].type, "paragraphe");
  assert.ok(blocs[1].contenu.some((n) => n.type === "italique" && texteBrut(n.contenu) === "path traversal"));
  assert.ok(blocs[1].contenu.some((n) => n.type === "gras" && texteBrut(n.contenu) === "Serveur"));
  assert.ok(blocs[1].contenu.some((n) => n.type === "lien" && n.href === "https://editeur.exemple.test/avis-1" && n.texte === "bulletin"));
  // Lien relatif non https : pas un lien actif, texte garde.
  assert.ok(!blocs[1].contenu.some((n) => n.type === "lien" && n.texte === "relatif"));
  assert.ok(texteBrut(blocs[1].contenu).includes("Node.js"));
  assert.ok(texteBrut(blocs[1].contenu).includes("relatif"));

  assert.equal(blocs[2].type, "liste");
  assert.equal(blocs[2].items.length, 3);
  assert.equal(texteBrut(blocs[2].items[0]), "premiere mesure ;");
  assert.equal(texteBrut(blocs[2].items[1]), "sous-mesure ;");
  assert.equal(texteBrut(blocs[2].items[2]), "derniere mesure.");
});

test("critere 2 : resume sans balise conserve texte et sauts de ligne inchanges", () => {
  const brut = "Une vulnerabilite a ete decouverte.\nElle permet une elevation de privileges.\n\nAppliquer le correctif.";
  const blocs = analyserResumeAvis(brut);
  assert.deepEqual(blocs, [
    {
      type: "paragraphe",
      contenu: [
        { type: "texte", valeur: "Une vulnerabilite a ete decouverte." },
        { type: "br" },
        { type: "texte", valeur: "Elle permet une elevation de privileges." },
      ],
    },
    {
      type: "paragraphe",
      contenu: [{ type: "texte", valeur: "Appliquer le correctif." }],
    },
  ]);
});

test("critere 3 : script, img onerror et lien javascript ne creent aucun element dangereux ni lien actif", () => {
  const brut = '<script>alert(1)</script><img src=x onerror="alert(2)"> [cliquer](javascript:alert(3)) [http](http://exemple.test) <a href="https://exemple.test">brut</a>';
  const blocs = analyserResumeAvis(brut);
  const types = collecterTypes(blocs);
  assert.ok(!types.has("lien"), `Aucun lien actif attendu, trouve : ${[...types]}`);
  assert.ok(!types.has("img"), `Aucun element img attendu, trouve : ${[...types]}`);
  const texte = blocs.map((b) => texteBrut(b.contenu)).join("\n");
  assert.ok(!texte.includes("<script"), texte);
  assert.ok(texte.includes('<img src=x onerror="alert(2)">'), texte);
  assert.ok(!texte.includes("javascript:"), texte);
  assert.ok(texte.includes("cliquer"), texte);
  assert.ok(texte.includes("http (http://exemple.test)"), texte);
  assert.ok(texte.includes("brut"), texte);
});

test("critere 4 : balise non fermee, ** seuls ou CVE < 3.2 sans erreur et sans perte de texte exact", () => {
  const casExact = [
    ['<span class="x" texte sans fermeture', '<span class="x" texte sans fermeture'],
    ["<strong>gras non ferme", "gras non ferme"],
    ["Des ** etoiles seules et * une seule", "Des ** etoiles seules et * une seule"],
    ["Version affectee : CVE < 3.2 et 3.2 > 1.0", "Version affectee : CVE < 3.2 et 3.2 > 1.0"],
    ["Calcul 2 * 3 * 4 sans italique", "Calcul 2 * 3 * 4 sans italique"],
    ["Des ** seuls", "Des ** seuls"],
  ];
  for (const [entree, attendu] of casExact) {
    const blocs = analyserResumeAvis(entree);
    assert.equal(blocs.length, 1, `Un bloc attendu pour : ${entree}`);
    assert.equal(texteBrut(blocs[0].contenu), attendu, `Texte exact attendu pour : ${entree}`);
  }
});

test("point 1 : balises inconnues (<v, URL entre chevrons, <PID>, <DATETIME>) conservees en texte", () => {
  const brut = "versions <v 3.2<br/>Suite <https://editeur.exemple.test/a> et journal <PID> <DATETIME>.";
  const blocs = analyserResumeAvis(brut);
  assert.equal(blocs.length, 1);
  assert.equal(
    texteBrut(blocs[0].contenu),
    "versions <v 3.2\nSuite <https://editeur.exemple.test/a> et journal <PID> <DATETIME>.",
  );
});

test("point 2 : balise mal fermee ou apostrophe hors attribut ne desactive pas les balises suivantes", () => {
  const brut = "si a <b l'avis<br/>fin<br/>x";
  const blocs = analyserResumeAvis(brut);
  assert.equal(blocs.length, 1);
  assert.equal(texteBrut(blocs[0].contenu), "si a <b l'avis\nfin\nx");

  const guillemetNonFerme = '<span class="non-ferme <br/>ligne suivante';
  const blocs2 = analyserResumeAvis(guillemetNonFerme);
  assert.equal(texteBrut(blocs2[0].contenu), '<span class="non-ferme \nligne suivante');
});

test("point 3 : blocs HTML colles (p, ul/ol/li, h1..h6, table/tr/td/th, pre) ne collent pas les mots", () => {
  const paragraphes = analyserResumeAvis("<p>Un.</p><p>Deux.</p>");
  assert.equal(paragraphes.length, 2);
  assert.equal(texteBrut(paragraphes[0].contenu), "Un.");
  assert.equal(texteBrut(paragraphes[1].contenu), "Deux.");

  const listeHtml = analyserResumeAvis("<ul><li>un</li><li>deux</li></ul>");
  assert.equal(listeHtml.length, 1);
  assert.equal(listeHtml[0].type, "liste");
  assert.deepEqual(listeHtml[0].items.map(texteBrut), ["un", "deux"]);

  const listeMultiligne = analyserResumeAvis("<ol>\n  <li>premier</li>\n  <li>second</li>\n</ol>");
  assert.equal(listeMultiligne.length, 1);
  assert.equal(listeMultiligne[0].type, "liste");
  assert.deepEqual(listeMultiligne[0].items.map(texteBrut), ["premier", "second"]);

  const titreEtPre = analyserResumeAvis("<h2>Contexte</h2><pre>ligne 1\nligne 2</pre><p>Suite</p>");
  assert.equal(titreEtPre.length, 3);
  assert.equal(texteBrut(titreEtPre[0].contenu), "Contexte");
  assert.equal(texteBrut(titreEtPre[1].contenu), "ligne 1\nligne 2");
  assert.equal(texteBrut(titreEtPre[2].contenu), "Suite");

  const tableau = analyserResumeAvis("<table><thead><tr><th>Produit</th><th>Version</th></tr></thead><tbody><tr><td>Serveur</td><td>1.2</td></tr></tbody></table>");
  assert.equal(tableau.length, 1);
  assert.equal(texteBrut(tableau[0].contenu), "Produit Version\nServeur 1.2");
});

test("point 4 : balises HTML <i> et <em> traitees comme italique", () => {
  const blocs = analyserResumeAvis("Faille <i>zero-day</i> et <em>elevation</em> critique.");
  assert.equal(blocs.length, 1);
  assert.deepEqual(blocs[0].contenu, [
    { type: "texte", valeur: "Faille " },
    { type: "italique", contenu: [{ type: "texte", valeur: "zero-day" }] },
    { type: "texte", valeur: " et " },
    { type: "italique", contenu: [{ type: "texte", valeur: "elevation" }] },
    { type: "texte", valeur: " critique." },
  ]);
});

test("point 5 : titres Markdown ## a ##### rendus en ligne grasse sans dieses", () => {
  const brut = [
    "## Resume technique",
    "Paragraphe de detail.",
    "### Mesures",
    "##### Sous-section",
  ].join("\n");
  const blocs = analyserResumeAvis(brut);
  assert.equal(blocs.length, 4);
  assert.deepEqual(blocs[0], {
    type: "paragraphe",
    contenu: [{ type: "gras", contenu: [{ type: "texte", valeur: "Resume technique" }] }],
  });
  assert.deepEqual(blocs[1], {
    type: "paragraphe",
    contenu: [{ type: "texte", valeur: "Paragraphe de detail." }],
  });
  assert.deepEqual(blocs[2], {
    type: "paragraphe",
    contenu: [{ type: "gras", contenu: [{ type: "texte", valeur: "Mesures" }] }],
  });
  assert.deepEqual(blocs[3], {
    type: "paragraphe",
    contenu: [{ type: "gras", contenu: [{ type: "texte", valeur: "Sous-section" }] }],
  });
});

test("point 6 : code entre accents graves et <code> rendu en element code brut sans interpreter *", () => {
  const brut = "Commande `curl *test* **gras**` et <code>param *brut* [x](https://editeur.exemple.test)</code>.";
  const blocs = analyserResumeAvis(brut);
  assert.equal(blocs.length, 1);
  assert.deepEqual(blocs[0].contenu, [
    { type: "texte", valeur: "Commande " },
    { type: "code", valeur: "curl *test* **gras**" },
    { type: "texte", valeur: " et " },
    { type: "code", valeur: "param *brut* [x](https://editeur.exemple.test)" },
    { type: "texte", valeur: "." },
  ]);
  const resumeComp = fs.readFileSync(path.join(RACINE_SRC, "components/ResumeAvis.jsx"), "utf8");
  assert.match(resumeComp, /<code\b/, "ResumeAvis.jsx doit rendre les noeuds code en element <code>");
});

test("point 7 : entites HTML decodees une seule fois apres retrait des balises", () => {
  const brut = "Texte &lt;script&gt;alert(1)&lt;/script&gt; &amp; &quot;guillemets&quot; &#39;apos&#39; a&nbsp;b et &amp;lt;b&amp;gt; et &lt;strong&gt;brut&lt;/strong&gt;.";
  const blocs = analyserResumeAvis(brut);
  assert.equal(blocs.length, 1);
  const types = collecterTypes(blocs);
  assert.ok(!types.has("gras"), "Une entite decodee en <strong> ne doit jamais devenir du gras");
  assert.equal(
    texteBrut(blocs[0].contenu),
    'Texte <script>alert(1)</script> & "guillemets" \'apos\' a\u00a0b et &lt;b&gt; et <strong>brut</strong>.',
  );
});

test("point 8 : lien refuse http:// ou relatif garde adresse en texte, schemas dangereux gardent libelle seul", () => {
  const brut = [
    "[site http](http://editeur.exemple.test/avis)",
    "[relatif](/alerte/CERTFR-2026-ALE-001/)",
    "[js](javascript:alert(1))",
    "[data](data:text/html,test)",
    "[vb](vbscript:msgbox(1))",
  ].join("\n");
  const blocs = analyserResumeAvis(brut);
  const types = collecterTypes(blocs);
  assert.ok(!types.has("lien"), "Aucun lien actif attendu");
  assert.equal(
    texteBrut(blocs[0].contenu),
    [
      "site http (http://editeur.exemple.test/avis)",
      "relatif (/alerte/CERTFR-2026-ALE-001/)",
      "js",
      "data",
      "vb",
    ].join("\n"),
  );
});

test("securite et performance : cas hostiles de 4000+ caracteres par marque restent lineaires O(n)", () => {
  const casHostiles = [
    ["marqueurs existants", "** ".repeat(800) + "* ".repeat(800) + "[ ".repeat(800) + "<a ".repeat(800)],
    ["balises mal fermees", '<span class="a '.repeat(300) + "<b l'avis ".repeat(400)],
    ["commentaires non fermes", "<!-- ".repeat(900)],
    ["entites HTML", "&lt;&gt;&amp;&quot;&#39;&nbsp;".repeat(200)],
    ["backticks non fermes", "`code non ferme\n".repeat(300) + "`".repeat(4000)],
    ["balises code non fermees", "<code>x ".repeat(600)],
    ["italique HTML non ferme", "<em>x ".repeat(700) + "<i>y ".repeat(700)],
    ["italique markdown piege", "*a ".repeat(1500)],
    ["liens non fermes", "[a](x".repeat(900)],
    ["titres markdown", "## Titre ".repeat(500) + "\n##### Sous-titre\n".repeat(250)],
  ];
  for (const [nom, entree] of casHostiles) {
    assert.ok(entree.length >= 4000, `Cas hostile trop court (${nom}) : ${entree.length}`);
    const debut = performance.now();
    const blocs = analyserResumeAvis(entree);
    const dureeMs = performance.now() - debut;
    assert.ok(blocs.length >= 1, `Bloc attendu pour ${nom}`);
    assert.ok(dureeMs < 100, `Analyse trop lente pour ${nom} : ${dureeMs.toFixed(1)} ms`);
  }
});

test("critere 5 et integration securite : ResumeAvis branche dans AvisCertFr, TicketsAvis et AvisImporte, sans dangerouslySetInnerHTML", () => {
  const fichiers = [
    "components/ResumeAvis.jsx",
    "components/AvisCertFr.jsx",
    "pages/TicketsAvis.jsx",
    "components/AvisImporte.jsx",
  ];
  for (const rel of fichiers) {
    const contenu = fs.readFileSync(path.join(RACINE_SRC, rel), "utf8");
    assert.doesNotMatch(contenu, /dangerouslySetInnerHTML/, `${rel} ne doit jamais utiliser dangerouslySetInnerHTML`);
  }

  const resumeComp = fs.readFileSync(path.join(RACINE_SRC, "components/ResumeAvis.jsx"), "utf8");
  assert.match(resumeComp, /analyserResumeAvis/, "ResumeAvis.jsx doit utiliser analyserResumeAvis");
  assert.match(resumeComp, /LienExterne/, "ResumeAvis.jsx doit utiliser LienExterne pour les liens");

  const avisCertFr = fs.readFileSync(path.join(RACINE_SRC, "components/AvisCertFr.jsx"), "utf8");
  assert.match(avisCertFr, /<ResumeAvis\b/, "AvisCertFr.jsx doit afficher le resume via ResumeAvis");

  const ticketsAvis = fs.readFileSync(path.join(RACINE_SRC, "pages/TicketsAvis.jsx"), "utf8");
  assert.match(ticketsAvis, /<ResumeAvis\b/, "TicketsAvis.jsx doit afficher le resume via ResumeAvis");

  const avisImporte = fs.readFileSync(path.join(RACINE_SRC, "components/AvisImporte.jsx"), "utf8");
  assert.match(avisImporte, /<ResumeAvis\b/, "AvisImporte.jsx doit afficher les differences de resume via ResumeAvis");
});

function verifierAucuneSentinelle(blocs, contexte = "") {
  const re = /[\u0001-\u0006]/;
  const parcourir = (noeuds) => {
    for (const n of noeuds) {
      if (typeof n.valeur === "string") assert.ok(!re.test(n.valeur), `Sentinelle dans valeur (${contexte}): ${JSON.stringify(n.valeur)}`);
      if (typeof n.texte === "string") assert.ok(!re.test(n.texte), `Sentinelle dans texte (${contexte}): ${JSON.stringify(n.texte)}`);
      if (typeof n.href === "string") assert.ok(!re.test(n.href), `Sentinelle dans href (${contexte}): ${JSON.stringify(n.href)}`);
      if (n.contenu) parcourir(n.contenu);
    }
  };
  for (const b of blocs) {
    if (b.contenu) parcourir(b.contenu);
    if (b.items) {
      for (const item of b.items) parcourir(item);
    }
  }
}

test("finition 1 : aucune sentinelle (\\u0001 a \\u0006) dans le rendu, liens avec HTML inclus", () => {
  const cas = [
    ["lien libelle gras", "[<b>clic</b>](https://editeur.exemple.test/a)", (blocs) => {
      assert.deepEqual(blocs, [{
        type: "paragraphe",
        contenu: [{ type: "lien", href: "https://editeur.exemple.test/a", texte: "clic" }],
      }]);
    }],
    ["lien https avec balise dans adresse", "[<i>clic</i>](https://editeur.exemple.test/<b>a</b>)", (blocs) => {
      assert.deepEqual(blocs, [{
        type: "paragraphe",
        contenu: [{ type: "lien", href: "https://editeur.exemple.test/a", texte: "clic" }],
      }]);
    }],
    ["lien http avec balise dans adresse", "[clic](http://editeur.exemple.test/<b>a</b>)", (blocs) => {
      assert.deepEqual(blocs, [{
        type: "paragraphe",
        contenu: [{ type: "texte", valeur: "clic (http://editeur.exemple.test/a)" }],
      }]);
    }],
    ["lien javascript avec balises", "[<code>clic</code>](javascript:<b>alert(1)</b>)", (blocs) => {
      assert.deepEqual(blocs, [{
        type: "paragraphe",
        contenu: [{ type: "texte", valeur: "clic" }],
      }]);
    }],
    ["lien avec libelle ou adresse reduits a des balises vides", "[<b></b>](https://editeur.exemple.test/a) et [clic](<b></b>)", (blocs) => {
      assert.equal(blocs.length, 1);
    }],
    ["melange complet de noeuds", "**<b>gras</b>** *<i>ital</i>* `<b>code</b>` <code><i>c</i></code>\n\n- [<em>puce</em>](https://editeur.exemple.test/<b>p</b>)", (blocs) => {
      assert.equal(blocs.length, 2);
    }],
  ];

  for (const [nom, entree, verifier] of cas) {
    const blocs = analyserResumeAvis(entree);
    verifierAucuneSentinelle(blocs, nom);
    verifier(blocs);
  }
});

test("finition 2 : resumes sans contenu (<p></p>, <br/>, <ul><li></li></ul>) rendus vides et fallback branche", () => {
  const vides = [
    "<p></p>",
    "<br/>",
    "<p><br/></p>",
    "<ul><li></li></ul>",
    "<ul><li>   </li><li><p></p></li><li><b></b></li></ul>",
    "<b></b>\n<b></b>",
  ];
  for (const entree of vides) {
    assert.deepEqual(analyserResumeAvis(entree), [], `Resume vide attendu pour : ${entree}`);
  }

  const listeAvecItemVide = analyserResumeAvis("<ul><li>un</li><li></li><li>deux</li></ul>");
  assert.equal(listeAvecItemVide.length, 1);
  assert.equal(listeAvecItemVide[0].type, "liste");
  assert.deepEqual(listeAvecItemVide[0].items.map(texteBrut), ["un", "deux"]);

  const resumeComp = fs.readFileSync(path.join(RACINE_SRC, "components/ResumeAvis.jsx"), "utf8");
  assert.match(resumeComp, /siVide/, "ResumeAvis.jsx doit supporter le repli siVide quand aucun bloc n'est produit");

  const avisCertFr = fs.readFileSync(path.join(RACINE_SRC, "components/AvisCertFr.jsx"), "utf8");
  assert.match(avisCertFr, /<ResumeAvis[^>]*siVide=\{absent\(\)\}/, "AvisCertFr.jsx doit afficher absent() si le resume est vide apres analyse");

  const avisImporte = fs.readFileSync(path.join(RACINE_SRC, "components/AvisImporte.jsx"), "utf8");
  assert.match(avisImporte, /analyserResumeAvis\(/, "AvisImporte.jsx doit verifier le contenu analyse du resume avant d'afficher ResumeAvis");
});
