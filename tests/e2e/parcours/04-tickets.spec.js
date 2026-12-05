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

// Tickets : saisie par l'informatique, fiche du ticket, puis recherche dans la liste.
import { expect, test } from "@playwright/test";
import { PASSAGE } from "../lib/session.js";

const TITRE = `Ecran qui scintille ${PASSAGE}`;

test("Tickets : creer un ticket interne, voir sa fiche puis le retrouver dans la liste", async ({ page }) => {
  await page.goto("/tickets");
  await expect(page.getByRole("heading", { name: "Tickets", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Nouveau ticket…" }).click();

  const saisie = page.getByRole("dialog", { name: "Nouveau ticket" });
  await expect(saisie.getByLabel("Nature").locator("option")).not.toHaveCount(0);
  await saisie.getByLabel("Nature").selectOption("panne_materiel");
  await saisie.getByLabel("Criticité").selectOption({ index: 1 });
  await saisie.getByLabel("Titre").fill(TITRE);
  await saisie.getByLabel("Description").fill("Donnee fictive de test : l'ecran du poste scintille au demarrage.");
  await saisie.getByRole("button", { name: "Créer le ticket" }).click();

  // La creation ouvre directement la fiche du ticket.
  await expect(page).toHaveURL(/\/tickets\/\d+$/);
  await expect(page.getByRole("heading", { level: 1 })).toContainText(TITRE);
  await expect(page.getByRole("heading", { name: "Informations et qualification" })).toBeVisible();
  await expect(page.getByText("l'ecran du poste scintille")).toBeVisible();
  const reference = await page.getByRole("heading", { level: 1 }).locator(".k-id").innerText();
  expect(reference).toMatch(/^TKT-\d{4}-\d+$/);

  // Retour a la liste : le ticket se retrouve par sa reference.
  await page.getByRole("link", { name: "Retour aux tickets" }).click();
  await page.getByRole("searchbox", { name: "Rechercher" }).fill(reference);
  await expect(page.getByRole("row").filter({ hasText: TITRE })).toHaveCount(1);
});
