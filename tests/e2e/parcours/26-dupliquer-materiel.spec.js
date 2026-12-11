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

// Domaine Parc (charte Clarte, lot 5) : Materiel (feuille d'ajout et de modification, inspecteur, liste au clavier,
// recherche et filtres dans l'adresse), Renouvellements (horizon segmente, report dans une feuille), Previsions, et aucun
// style en ligne dans les ecrans du domaine (preparation du retrait de 'unsafe-inline'). Lot B2 : Matériel, Renouvellements
// et Prévisions sont les trois vues de la destination Matériel (/materiel?vue=...) ; les anciennes adresses redirigent.

import { expect, test } from "@playwright/test";
import { PASSAGE, apiGet, apiPost } from "../lib/session.js";

// Dupliquer un materiel (issue #554, maquette validee) : saisie des numeros a la douchette, tout ou rien, retour a la liste filtree.
const MODELE = `E2E-DUP-${PASSAGE}`;
const SERIE_MODELE = `SN-E2E-DUP-${PASSAGE}`;
const serie = (n) => `SN-E2E-DUP${n}-${PASSAGE}`;

test("Dupliquer : douchette, refus par ligne (rien n'est cree), puis retour a la liste filtree", async ({ page }) => {
  const modele = await apiPost(page.request, "/assets", {
    type: "PC portable", marque: "ExempleCo", modele: "X1", identifiant_interne: MODELE, numero_serie: SERIE_MODELE,
    date_achat: "2026-03-02", fin_garantie: "2029-03-02", statut: "stock", notes: `Note ${PASSAGE}`,
  });
  await page.goto(`/materiel?asset=${modele.id}`);
  const inspecteur = page.getByRole("complementary", { name: "ExempleCo X1" });
  await inspecteur.getByRole("button", { name: "Dupliquer…" }).click();
  const feuille = page.getByRole("dialog", { name: `Dupliquer ${MODELE}` });
  await expect(feuille).toBeVisible();
  await expect(feuille.getByLabel("Nombre d'exemplaires")).toBeFocused();
  await expect(feuille.getByRole("checkbox", { name: "Copier aussi les notes" })).not.toBeChecked();   // RGPD : decoche par defaut

  await feuille.getByLabel("Nombre d'exemplaires").fill("3");
  await expect(feuille.getByRole("row")).toHaveCount(4);   // en-tete + 3 lignes
  const bouton = feuille.getByRole("button", { name: "Créer les 3 matériels" });
  await expect(bouton).toBeVisible();

  // Douchette : un code puis Entree, le curseur passe a la ligne suivante ; sur la derniere, Entree ne cree rien.
  const serieLigne = (n) => feuille.getByLabel(`N° de série, ligne ${n}`);
  await serieLigne(1).fill(serie(1));
  await serieLigne(1).press("Enter");
  await expect(serieLigne(2)).toBeFocused();
  await serieLigne(2).fill(SERIE_MODELE);   // deja utilise par le modele
  await serieLigne(2).press("Enter");
  await expect(serieLigne(3)).toBeFocused();
  await serieLigne(3).press("Enter");   // derniere ligne, vide : rien ne part
  await expect(feuille).toBeVisible();
  await expect(feuille.getByRole("alert")).toHaveCount(0);

  // Tout ou rien : la ligne 2 (doublon) et la ligne 3 (vide) sont refusees, aucun materiel n'est cree.
  await bouton.click();
  await expect(feuille.getByRole("alert")).toContainText("2 lignes à corriger");
  await expect(feuille).toContainText(`Déjà utilisé par ${MODELE}.`);
  await expect(feuille).toContainText("Saisissez un n° de série ou un id interne.");
  await expect(serieLigne(2)).toHaveAttribute("aria-invalid", "true");
  await expect(serieLigne(2)).toBeFocused();   // focus sur la premiere ligne a corriger
  const apres = await apiGet(page.request, "/assets");
  expect(apres.filter((a) => (a.numero_serie || "").includes(`DUP1-${PASSAGE}`))).toHaveLength(0);

  // Corrections : succes, retour a la liste filtree sur les 3 nouveaux materiels.
  await serieLigne(2).fill(serie(2));
  await expect(serieLigne(2)).not.toHaveAttribute("aria-invalid", "true");
  await serieLigne(3).fill(serie(3));
  await feuille.getByRole("checkbox", { name: "Copier aussi les notes" }).check();
  await bouton.click();
  await expect(feuille).toBeHidden();
  await expect(page).toHaveURL(/nouveaux=\d+%2C\d+%2C\d+/);
  await expect(page.getByRole("button", { name: "Retirer le filtre Nouveaux matériels (3)" })).toBeVisible();
  const tableau = page.getByRole("table", { name: /Matériel, page affichée/ });
  await expect(tableau.locator("tbody tr")).toHaveCount(3);
  await expect(tableau).toContainText(serie(1));

  const crees = (await apiGet(page.request, "/assets")).filter((a) => (a.numero_serie || "").endsWith(`-${PASSAGE}`) && a.numero_serie !== SERIE_MODELE);
  expect(crees).toHaveLength(3);
  for (const c of crees) {
    expect([c.type, c.marque, c.modele, c.statut, c.date_achat, c.fin_garantie]).toEqual(["PC portable", "ExempleCo", "X1", "stock", "2026-03-02", "2029-03-02"]);
    expect(c.notes).toBe(`Note ${PASSAGE}`);
    expect(c.id_externe ?? null).toBeNull();
  }
});

test("Dupliquer : le nombre d'exemplaires reste entre 1 et 50, Annuler ferme sans rien creer", async ({ page }) => {
  const modele = await apiPost(page.request, "/assets", {
    type: "PC portable", marque: "ExempleCo", modele: "X1", identifiant_interne: `${MODELE}-B`, numero_serie: `${SERIE_MODELE}-B`, statut: "stock",
  });
  await page.goto(`/materiel?asset=${modele.id}`);
  await page.getByRole("complementary").getByRole("button", { name: "Dupliquer…" }).click();
  const feuille = page.getByRole("dialog", { name: `Dupliquer ${MODELE}-B` });
  await feuille.getByLabel("Nombre d'exemplaires").fill("99");
  await expect(feuille.getByRole("row")).toHaveCount(51);   // plafonne a 50 lignes
  await feuille.getByLabel("Nombre d'exemplaires").fill("0");
  await expect(feuille.getByRole("row")).toHaveCount(2);    // au moins une ligne
  await feuille.getByRole("button", { name: "Annuler" }).click();
  await expect(feuille).toBeHidden();
});
