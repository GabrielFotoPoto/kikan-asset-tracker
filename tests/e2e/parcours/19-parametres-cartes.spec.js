/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Mistral, Mistral AI).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

// Parametrage en cartes (charte Clarte, lot E1, PR 2) : les quatre cartes d'E-mails partagent un seul reglage cote
// serveur. Enregistrer une carte n'envoie que ses cles (les brouillons des autres ne partent pas) et ne les efface pas ;
// Annuler une carte rend ses seules cles. Quitter une section ou un theme dont une carte est modifiee demande
// confirmation, et refuser la confirmation garde le brouillon. Donnees fictives.
import { expect, test } from "@playwright/test";
import { apiGet } from "../lib/session.js";

test.describe.configure({ mode: "serial" });

const smtp = (page) => page.getByRole("region", { name: "Serveur de messagerie (SMTP)" });
const envoi = (page) => page.getByRole("region", { name: "Envoi" });
const rapport = (page) => page.getByRole("region", { name: "Rapport mensuel" });
const ENREGISTRE = "Enregistré";
const MODIFIE = "Modifications non enregistrées";

test("E-mails : enregistrer une carte n'envoie ni n'efface les brouillons des autres", async ({ page, request }) => {
  const avant = await apiGet(request, "/mail/config");
  await page.goto("/parametres?onglet=mail");

  // Deux cartes en brouillon : le port du serveur et l'envoi active.
  await smtp(page).getByLabel("Port", { exact: true }).fill("2525");
  await envoi(page).getByRole("checkbox", { name: "Activer l'envoi d'e-mails" }).check();
  await expect(envoi(page).getByText(MODIFIE, { exact: true })).toBeVisible();

  await smtp(page).getByRole("button", { name: "Enregistrer" }).click();
  await expect(smtp(page).getByText(ENREGISTRE, { exact: true })).toBeVisible();

  // Le brouillon de la carte Envoi n'est ni parti avec l'enregistrement, ni efface apres coup.
  await expect(envoi(page).getByText(MODIFIE, { exact: true })).toBeVisible();
  const apres = await apiGet(request, "/mail/config");
  expect(apres.config.port).toBe(2525);
  expect(apres.config.actif, "enregistrer SMTP n'active pas l'envoi").toBe(avant.config.actif);

  // Annuler une carte rend ses seules cles : le brouillon de la carte Envoi reste.
  await rapport(page).getByLabel("Rapport mensuel : jour d'envoi").fill("12");
  await expect(rapport(page).getByText(MODIFIE, { exact: true })).toBeVisible();
  await rapport(page).getByRole("button", { name: "Annuler" }).click();
  await expect(rapport(page).getByText(ENREGISTRE, { exact: true })).toBeVisible();
  await expect(envoi(page).getByText(MODIFIE, { exact: true })).toBeVisible();

  // Remise en etat du port pour les autres tests.
  await smtp(page).getByLabel("Port", { exact: true }).fill(String(avant.config.port));
  await smtp(page).getByRole("button", { name: "Enregistrer" }).click();
  await expect(smtp(page).getByText(ENREGISTRE, { exact: true })).toBeVisible();
});

test("Quitter une section dont une carte est modifiee demande confirmation et garde le brouillon si l'on refuse", async ({ page }) => {
  await page.goto("/parametres?onglet=mail");
  await smtp(page).getByLabel("Port", { exact: true }).fill("2526");
  await expect(smtp(page).getByText(MODIFIE, { exact: true })).toBeVisible();

  const confirmation = page.getByRole("dialog", { name: "Modifications non enregistrées" });
  const sections = page.getByRole("navigation", { name: "Sections du paramétrage" });

  await sections.getByRole("link", { name: "Tickets", exact: true }).click();
  await expect(confirmation).toBeVisible();
  await expect(confirmation).toContainText("Quitter sans enregistrer ?");
  await confirmation.getByRole("button", { name: "Annuler" }).click();
  await expect(confirmation).toBeHidden();
  // Toujours sur E-mails, brouillon conserve : rien n'a ete perdu en silence.
  await expect(smtp(page).getByLabel("Port", { exact: true })).toHaveValue("2526");
  await expect(smtp(page).getByText(MODIFIE, { exact: true })).toBeVisible();

  // Un changement de theme passe par la meme garde ; Quitter abandonne le brouillon et ouvre le theme demande.
  await page.getByRole("tab", { name: "Référentiels métier" }).click();
  await expect(confirmation).toBeVisible();
  await confirmation.getByRole("button", { name: "Quitter" }).click();
  await expect(page.getByRole("heading", { level: 2, name: "Types d'actifs" })).toBeVisible();
  await expect(page).toHaveURL(/theme=referentiels/);
});
