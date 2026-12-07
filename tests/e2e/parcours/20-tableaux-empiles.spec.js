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

// Tableaux en cartes empilees (760 px et moins, #166, fiche P5-3, defauts S02 et S25, criteres RGAA 5.6 et 5.7) : les
// en-tetes de colonne restent dans l'arbre d'accessibilite (masques visuellement, pas retires), chaque cellule garde son
// en-tete, le titre de colonne affiche devant la valeur n'est pas lu une seconde fois, et l'axe-core ne releve rien sur le
// tableau. Preuve limitee a Chromium : le rendu VoiceOver / Safari releve de la fiche humaine. Donnees fictives DEMO-*.
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { PASSAGE, apiGet, apiPost } from "../lib/session.js";

const MATRICULE = `DEMO-TE-${PASSAGE}`;
const IDENTIFIANT = `DEMO-TE-${PASSAGE}`;

const ECRANS = [
  { chemin: "/utilisateurs", recherche: "Rechercher un salarié", valeur: MATRICULE, colonnes: ["Matricule", "Nom"], exemple: MATRICULE },
  { chemin: "/materiel", recherche: "Rechercher", valeur: IDENTIFIANT, colonnes: ["Id interne", "Marque"], exemple: IDENTIFIANT },
];

test.beforeAll(async ({ request }) => {
  const tous = await apiGet(request, "/users");
  if (!tous.some((u) => u.matricule === MATRICULE)) {
    // Suffixe .te. propre au spec : 02-postes-salaries utilise deja camille.<PASSAGE>@exemple.test dans le meme worker.
    await apiPost(request, "/users", { matricule: MATRICULE, nom: `Demo${PASSAGE}`, prenom: "Camille", email: `camille.te.${PASSAGE.toLowerCase()}@exemple.test`, statut: "actif" });
  }
  const parc = await apiGet(request, "/assets");
  if (!parc.some((a) => a.identifiant_interne === IDENTIFIANT)) {
    await apiPost(request, "/assets", { identifiant_interne: IDENTIFIANT, type: "Écran", marque: "Iiyama", modele: "ProLite XU2493", statut: "stock" });
  }
});

async function ouvrirTableau(page, ecran, largeur) {
  await page.setViewportSize({ width: largeur, height: 800 });
  await page.goto(ecran.chemin);
  await page.getByRole("searchbox", { name: ecran.recherche }).fill(ecran.valeur);
  const tableau = page.getByRole("table").first();
  await expect(tableau.getByRole("row").filter({ hasText: ecran.exemple })).toHaveCount(1);
  return tableau;
}

for (const largeur of [390, 320]) {
  for (const ecran of ECRANS) {
    test(`${ecran.chemin} a ${largeur} px : les en-tetes de colonne restent dans l'arbre d'accessibilite`, async ({ page }) => {
      const tableau = await ouvrirTableau(page, ecran, largeur);

      // En-tetes exposes (ils n'etaient plus dans l'arbre : thead en display none).
      for (const titre of ecran.colonnes) {
        await expect(tableau.getByRole("columnheader", { name: new RegExp(titre) })).toHaveCount(1);
      }
      const snapshot = await tableau.ariaSnapshot();
      expect(snapshot).toContain("columnheader");

      // Chaque cellule de la ligne a son en-tete : meme nombre de cellules que d'en-tetes.
      const entetes = await tableau.getByRole("columnheader").count();
      const ligne = tableau.getByRole("row").filter({ hasText: ecran.exemple });
      expect(await ligne.getByRole("cell").count(), "cellules de la ligne").toBe(entetes);

      // Le titre de colonne montre devant la valeur n'est pas lu une seconde fois : le nom de la cellule est sa valeur.
      const cellule = ligne.getByRole("cell").filter({ hasText: ecran.exemple }).first();
      await expect(cellule).toHaveAccessibleName(new RegExp(`^${ecran.exemple}`));
    });
  }

  test(`/utilisateurs a ${largeur} px : le bandeau d'en-tetes est masque visuellement et non retire`, async ({ page }) => {
    const tableau = await ouvrirTableau(page, ECRANS[0], largeur);
    const mesures = await tableau.evaluate((t) => {
      const tete = t.querySelector("thead");
      const boite = tete.getBoundingClientRect();
      const css = getComputedStyle(tete);
      const avant = getComputedStyle(t.querySelector("tbody td[data-titre]"), "::before");
      return { affichage: css.display, position: css.position, largeur: boite.width, hauteur: boite.height, avant: avant.content };
    });
    expect(mesures.affichage).not.toBe("none");
    expect(mesures.position).toBe("absolute");
    expect(mesures.largeur).toBeLessThanOrEqual(1);
    expect(mesures.hauteur).toBeLessThanOrEqual(1);
    // Titre affiche devant la valeur, avec un texte de remplacement vide pour les technologies d'assistance.
    expect(mesures.avant).toMatch(/\/ ""$/);
    // Aucun defilement horizontal ajoute par le bandeau masque.
    const defilement = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
    expect(defilement, "defilement horizontal de la page").toBe(false);
  });
}

test("/utilisateurs a 390 px : au clavier, le bouton de tri d'un en-tete masque devient visible", async ({ page }) => {
  const tableau = await ouvrirTableau(page, ECRANS[0], 390);
  const bouton = tableau.getByRole("columnheader").getByRole("button", { name: /Matricule/ });
  await bouton.focus();
  await expect(bouton).toBeFocused();
  const boite = await bouton.boundingBox();
  expect(boite.width, "largeur du bouton focalise").toBeGreaterThan(8);
  expect(boite.height, "hauteur du bouton focalise").toBeGreaterThan(8);
  await bouton.evaluate((b) => b.blur());
  const apres = await tableau.evaluate((t) => t.querySelector("thead").getBoundingClientRect().height);
  expect(apres, "bandeau de nouveau masque apres le focus").toBeLessThanOrEqual(1);
});

test("/utilisateurs sur le bureau (1440 px) : en-tetes visibles, th triable avec scope=col", async ({ page }) => {
  const tableau = await ouvrirTableau(page, ECRANS[0], 1440);
  const tete = tableau.getByRole("columnheader", { name: /Matricule/ });
  await expect(tete).toBeVisible();
  await expect(tete).toHaveAttribute("scope", "col");
  await expect(tete).toHaveAttribute("aria-sort", /.+/);
  expect((await tete.boundingBox()).height).toBeGreaterThan(20);
});

for (const ecran of ECRANS) {
  test(`${ecran.chemin} a 390 px : axe-core ne releve rien sur le tableau`, async ({ page }) => {
    await ouvrirTableau(page, ecran, 390);
    const resultat = await new AxeBuilder({ page }).include("table").withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    const resume = resultat.violations.map((v) => `${v.id} (${v.impact}) : ${v.nodes.length} noeud(s)`);
    expect(resume, "violations axe-core").toEqual([]);
  });
}
