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
