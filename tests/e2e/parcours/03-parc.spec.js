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

// Parc materiel : ajout par le formulaire (champs a suggestions), recherche et filtre conserve dans l'adresse.
import { expect, test } from "@playwright/test";
import { PASSAGE, apiGet } from "../lib/session.js";

const ID_INTERNE = `E2E-PC-${PASSAGE}`;
const SERIE = `SN-E2E-${PASSAGE}`;

async function remplirSuggestion(formulaire, libelle, valeur) {
  const champ = formulaire.getByRole("combobox", { name: libelle });
  await champ.fill(valeur);
  await champ.press("Escape");  // ferme la liste de suggestions sans en choisir une
}

test("Materiel : ajouter un PC en stock puis le retrouver par la recherche", async ({ page }) => {
  await page.goto("/materiel");
  await expect(page.getByRole("heading", { name: "Materiel", exact: true })).toBeVisible();

  const ajout = page.locator(".card").filter({ has: page.getByRole("heading", { name: "Ajouter" }) });
  await ajout.getByLabel("Id interne").fill(ID_INTERNE);
  await remplirSuggestion(ajout, "Type", "PC portable");
  await remplirSuggestion(ajout, "Marque", "Dell");
  await remplirSuggestion(ajout, "Modele", "Latitude 5550");
  await ajout.getByLabel("N de serie").fill(SERIE);
  await ajout.getByLabel("Statut").selectOption("stock");
  await ajout.getByRole("button", { name: "Ajouter" }).click();

  await page.getByPlaceholder("N de serie, marque, modele, id interne").fill(SERIE);
  const ligne = page.getByRole("row").filter({ hasText: ID_INTERNE });
  await expect(ligne).toHaveCount(1);
  await expect(ligne).toContainText("Latitude 5550");
  await expect(page).toHaveURL(/q=/);  // la recherche est gardee dans l'adresse (lien partageable)

  const enStock = await apiGet(page.request, "/assets?statut=stock");
  const cree = enStock.find((a) => a.identifiant_interne === ID_INTERNE);
  expect(cree, "materiel cree visible par l'API").toBeTruthy();
  expect(cree.numero_serie).toBe(SERIE);
});

test("Materiel : titre d'onglet propre a l'ecran et un seul h1, celui de la page", async ({ page }) => {
  await page.goto("/materiel");
  await expect(page).toHaveTitle("Materiel - Kikan");
  await expect(page.locator("h1")).toHaveCount(1);
  await expect(page.locator("h1")).toHaveText("Materiel");
});

test("Materiel : un envoi sans identifiant est refuse par l'interface et par le serveur (regle proposee)", async ({ page }) => {
  await page.goto("/materiel");
  const ajout = page.locator(".card").filter({ has: page.getByRole("heading", { name: "Ajouter" }) });
  await remplirSuggestion(ajout, "Type", "PC portable");
  await ajout.getByRole("button", { name: "Ajouter" }).click();
  await expect(page.getByRole("alert")).toContainText("Champs obligatoires manquants : numero de serie ou identifiant interne");
  await expect(ajout.getByLabel("N de serie")).toBeFocused();

  const vide = await page.request.post("/api/assets", { headers: { "X-Kikan-Request": "1" }, data: {} });
  expect(vide.status()).toBe(422);
  expect((await vide.json()).detail).toBe("Champs obligatoires manquants : type ; numero de serie ou identifiant interne");
});

test("Materiel : la suppression en deux temps garde le focus clavier", async ({ page }) => {
  await page.goto("/materiel");
  await page.getByPlaceholder("N de serie, marque, modele, id interne").fill(SERIE);
  const ligne = page.getByRole("row").filter({ hasText: ID_INTERNE });
  await expect(ligne).toHaveCount(1);
  await ligne.getByRole("button", { name: "Supprimer" }).click();
  await expect(ligne.getByRole("button", { name: "Confirmer la suppression" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(ligne.getByRole("button", { name: "Supprimer" })).toBeFocused();
});

