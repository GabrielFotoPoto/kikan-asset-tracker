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
    if (n.type === "texte") out += n.valeur;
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
  const texte = blocs.map((b) => texteBrut(b.contenu)).join("\n");
  assert.ok(!texte.includes("<script"), texte);
  assert.ok(!texte.includes("<img"), texte);
  assert.ok(!texte.includes("onerror"), texte);
  assert.ok(!texte.includes("javascript:"), texte);
  assert.ok(texte.includes("cliquer"), texte);
  assert.ok(texte.includes("brut"), texte);
});

test("critere 4 : balise non fermee, ** seuls ou CVE < 3.2 sans erreur et sans perte de texte", () => {
  const cas = [
    "<span class=\"x\" texte sans fermeture",
    "<strong>gras non ferme",
    "Des ** etoiles seules et * une seule",
    "Version affectee : CVE < 3.2 et 3.2 > 1.0",
    "Calcul 2 * 3 * 4 sans italique",
  ];
  for (const entree of cas) {
    const blocs = analyserResumeAvis(entree);
    assert.ok(blocs.length >= 1, `Bloc attendu pour : ${entree}`);
  }
  const cveTexte = texteBrut(analyserResumeAvis("Version affectee : CVE < 3.2 et 3.2 > 1.0")[0].contenu);
  assert.equal(cveTexte, "Version affectee : CVE < 3.2 et 3.2 > 1.0");

  const etoilesTexte = texteBrut(analyserResumeAvis("Des ** seuls")[0].contenu);
  assert.equal(etoilesTexte, "Des ** seuls");

  const nonFermeTexte = texteBrut(analyserResumeAvis("<strong>gras non ferme")[0].contenu);
  assert.equal(nonFermeTexte, "gras non ferme");

  const chevNonFerme = texteBrut(analyserResumeAvis('<span class="x" texte sans fermeture')[0].contenu);
  assert.ok(chevNonFerme.includes("texte sans fermeture"), chevNonFerme);
});

test("securite et performance : texte hostile (4000 caracteres de marqueurs non fermes) reste lineaire", () => {
  const hostile = "** ".repeat(800) + "* ".repeat(800) + "[ ".repeat(800) + "<a ".repeat(800);
  const debut = performance.now();
  const blocs = analyserResumeAvis(hostile);
  const dureeMs = performance.now() - debut;
  assert.ok(blocs.length >= 1);
  assert.ok(dureeMs < 100, `Analyse trop lente : ${dureeMs.toFixed(1)} ms`);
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
