/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

// Rapport de l'audit axe : un fichier JSON par ecran et par theme, puis un rapport consolide (rapport.json) et un resume
// lisible (resume.md). Les extraits HTML sont tronques : seul le jeu de demonstration fictif est audite.
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

export const IMPACTS = ["critical", "serious", "moderate", "minor"];
export const REGLES_WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
const LIBELLE_IMPACT = { critical: "critique", serious: "grave", moderate: "moyen", minor: "mineur" };
const NOEUDS_GARDES = 5;
const EXTRAIT_HTML = 160;

export function dossierRapport(sortie) {
  return join(sortie, "accessibilite");
}

// Resultat axe reduit a ce qui sert a corriger : regle, impact, nombre d'elements et quelques cibles.
export function resumerResultat({ ecran, theme, chemin, resultats }) {
  return {
    ecran,
    theme,
    chemin,
    axe: resultats.testEngine?.version,
    reussites: resultats.passes.length,
    aVerifier: resultats.incomplete.map((r) => ({ id: r.id, impact: r.impact, aide: r.help, noeuds: r.nodes.length })),
    violations: resultats.violations.map((v) => ({
      id: v.id,
      impact: v.impact,
      aide: v.help,
      lien: v.helpUrl,
      criteres: v.tags.filter((t) => /^wcag\d/.test(t)),
      noeuds: v.nodes.length,
      exemples: v.nodes.slice(0, NOEUDS_GARDES).map((n) => ({
        cible: n.target.join(" "),
        html: n.html.length > EXTRAIT_HTML ? `${n.html.slice(0, EXTRAIT_HTML)}...` : n.html,
        message: n.failureSummary,
      })),
    })),
  };
}

export function ecrireResultatEcran(dossier, resume) {
  mkdirSync(join(dossier, "ecrans"), { recursive: true });
  writeFileSync(join(dossier, "ecrans", `${resume.ecran}-${resume.theme}.json`), JSON.stringify(resume, null, 2));
}

function compterParImpact(violations) {
  const compte = Object.fromEntries(IMPACTS.map((i) => [i, 0]));
  for (const v of violations) compte[v.impact] = (compte[v.impact] || 0) + 1;
  return compte;
}

// Regroupe par regle : sur combien d'ecrans elle echoue, dans quel theme, et combien d'elements au total.
function regrouperParRegle(ecrans) {
  const regles = new Map();
  for (const e of ecrans) {
    for (const v of e.violations) {
      const r = regles.get(v.id) || { id: v.id, impact: v.impact, aide: v.aide, criteres: v.criteres, clair: 0, sombre: 0, noeuds: 0 };
      r[e.theme === "dark" ? "sombre" : "clair"] += 1;
      r.noeuds += v.noeuds;
      regles.set(v.id, r);
    }
  }
  return [...regles.values()].sort((a, b) => IMPACTS.indexOf(a.impact) - IMPACTS.indexOf(b.impact) || b.noeuds - a.noeuds);
}

function resumeMarkdown(rapport) {
  const l = [];
  l.push("# Audit d'accessibilite automatique (axe-core)", "");
  l.push(`- Genere le ${rapport.genere}, axe-core ${rapport.axe}, regles ${rapport.regles.join(", ")}`);
  l.push(`- ${rapport.ecrans.length} audits (ecrans x themes), jeu de demonstration fictif`);
  l.push("- Un audit automatique ne couvre qu'une partie des criteres WCAG : clavier, ordre de lecture, pertinence des textes");
  l.push("  et des messages restent a verifier a la main.", "");
  l.push("## Violations par impact (nombre de regles en echec, cumule sur les ecrans)", "");
  l.push("| Theme | critique | grave | moyen | mineur |", "|---|---|---|---|---|");
  for (const theme of ["light", "dark"]) {
    const total = Object.fromEntries(IMPACTS.map((i) => [i, 0]));
    for (const e of rapport.ecrans.filter((x) => x.theme === theme)) {
      for (const i of IMPACTS) total[i] += e.parImpact[i];
    }
    l.push(`| ${theme === "dark" ? "sombre" : "clair"} | ${IMPACTS.map((i) => total[i]).join(" | ")} |`);
  }
  l.push("", "## Regles en echec", "", "| Regle | Impact | Ecrans (clair / sombre) | Elements | Aide |", "|---|---|---|---|---|");
  for (const r of rapport.regles_en_echec) {
    l.push(`| ${r.id} | ${LIBELLE_IMPACT[r.impact] || r.impact} | ${r.clair} / ${r.sombre} | ${r.noeuds} | ${r.aide} |`);
  }
  l.push("", "## Par ecran", "", "| Ecran | Theme | critique | grave | moyen | mineur | regles reussies |", "|---|---|---|---|---|---|---|");
  for (const e of rapport.ecrans) {
    l.push(`| ${e.ecran} | ${e.theme === "dark" ? "sombre" : "clair"} | ${IMPACTS.map((i) => e.parImpact[i]).join(" | ")} | ${e.reussites} |`);
  }
  return `${l.join("\n")}\n`;
}

// Consolide tous les fichiers par ecran presents (y compris ceux d'un passage relance par Playwright).
export function consoliderRapport(dossier, regles) {
  if (!existsSync(join(dossier, "ecrans"))) return null;
  const fichiers = readdirSync(join(dossier, "ecrans")).filter((f) => f.endsWith(".json")).sort();
  const ecrans = fichiers.map((f) => JSON.parse(readFileSync(join(dossier, "ecrans", f), "utf-8")))
    .map((e) => ({ ...e, parImpact: compterParImpact(e.violations) }));
  const rapport = {
    genere: new Date().toISOString(),
    axe: ecrans[0]?.axe,
    regles,
    ecrans: ecrans.map(({ ecran, theme, chemin, reussites, parImpact }) => ({ ecran, theme, chemin, reussites, parImpact })),
    regles_en_echec: regrouperParRegle(ecrans),
  };
  writeFileSync(join(dossier, "rapport.json"), JSON.stringify(rapport, null, 2));
  writeFileSync(join(dossier, "resume.md"), resumeMarkdown(rapport));
  return rapport;
}

// Lot P4a : mesures automatisables sans humain de WCAG 1.4.4 (zoom 200 %) et 1.4.12 (espacements du texte)
// sur les etats transitoires (feuilles, cartes de confirmation, erreurs), complement du protocole manuel
// docs/AUDIT-RGAA-PROTOCOLE.md (section 5). La lisibilite et la perte de sens restent a verifier a la main.

// Zoom navigateur 200 % sur une fenetre de 1280 x 900 px : 640 x 450 px CSS (WCAG 1.4.4 se mesure en px CSS).
export const FENETRE_ZOOM_200 = { width: 640, height: 450 };

// Feuille de style de test du protocole (section 5.3), a injecter avec page.addStyleTag apres chargement,
// sans modifier le code de l'application (l'injection par l'outil de test est hors perimetre de la CSP).
export const CSS_ESPACEMENTS_1412 = `
* {
  line-height: 1.5 !important;
  letter-spacing: 0.12em !important;
  word-spacing: 0.16em !important;
}
p {
  margin-bottom: 2em !important;
}
`;

// Mesure dans la page : debordement horizontal de la page (reflow) et troncature de texte (element visible
// dont le contenu depasse sa propre boite avec overflow hidden, ou libelle de controle tronque).
export async function mesurerDebordementEtTroncature(page) {
  return page.evaluate(() => {
    const racine = document.documentElement;
    const debordementHorizontal =
      racine.scrollWidth > racine.clientWidth + 1 || document.body.scrollWidth > document.body.clientWidth + 1;
    const tronques = [];
    const vus = new Set();
    const ajouter = (el, texte) => {
      if (vus.has(el)) return;
      vus.add(el);
      const classes = typeof el.className === "string" && el.className ? `.${el.className.trim().split(/\\s+/).join(".")}` : "";
      tronques.push({ cible: `${el.tagName.toLowerCase()}${classes}`.slice(0, 120), texte: texte.slice(0, 80) });
    };
    for (const el of document.querySelectorAll("body *")) {
      const rect = el.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) continue;
      const style = getComputedStyle(el);
      if (style.display === "none" || style.visibility === "hidden") continue;
      // .visually-hidden (clip: rect(...), 1 px) : tronque volontairement, le texte reste destine aux lecteurs d'ecran.
      if (style.clip !== "auto") continue;
      let texteDirect = "";
      for (const n of el.childNodes) if (n.nodeType === Node.TEXT_NODE) texteDirect += n.textContent;
      const estControle = /^(BUTTON|A|INPUT|SELECT|TEXTAREA|TH)$/.test(el.tagName);
      if (!texteDirect.trim() && !estControle) continue;
      const tronqueX = el.scrollWidth > el.clientWidth + 1 && (style.overflowX === "hidden" || estControle);
      const tronqueY = el.scrollHeight > el.clientHeight + 1 && style.overflowY === "hidden";
      if (tronqueX || tronqueY) {
        ajouter(el, (estControle ? el.value || el.innerText : texteDirect).trim());
        if (tronques.length >= 20) break;
      }
    }
    return { debordementHorizontal, tronques };
  });
}
