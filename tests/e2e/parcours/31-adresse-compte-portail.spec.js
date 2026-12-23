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

// Comptes : l'adresse changee d'un compte du portail attend la confirmation de l'informatique. Tout au clavier, textes de
// la maquette. Donnees fictives, suffixe propre au passage.
import { expect, test } from "@playwright/test";
import { PASSAGE, apiPost, apiPut } from "../lib/session.js";

const ALERTE = "L'adresse de ce salarié a changé. « Mot de passe oublié » est suspendu pour ce compte. "
  + "Vérifiez l'adresse auprès du salarié, puis confirmez-la.";

test("adresse d'un compte du portail : pastille, confirmation au clavier, champ en lecture seule", async ({ page }) => {
  const suffixe = PASSAGE.toLowerCase();
  const avant = `adresse.avant.${suffixe}@exemple.test`;
  const apres = `adresse.apres.${suffixe}@exemple.test`;
  const fiche = { nom: `Adresse${PASSAGE}`, prenom: "Camille", matricule: `E2E-AD-${PASSAGE}`, statut: "actif" };
  const salarie = await apiPost(page.request, "/users", { ...fiche, email: avant });
  await apiPost(page.request, `/users/${salarie.id}/compte-demandeur`, { mode: "mot_de_passe" });
  await apiPut(page.request, `/users/${salarie.id}`, { ...fiche, email: apres });
  await page.goto("/comptes");

  const ligne = page.getByRole("row").filter({ hasText: avant });
  await expect(ligne).toContainText("Adresse à confirmer");
  await ligne.focus();
  await page.keyboard.press("Enter");
  const panneau = page.locator("aside.k-panneau");
  await expect(panneau).toContainText("Adresse à confirmer");
  await expect(panneau).toContainText(ALERTE);
  await expect(panneau.getByText(apres, { exact: true })).toBeVisible();

  const bouton = panneau.getByRole("button", { name: "Confirmer cette adresse" });
  await bouton.focus();
  await page.keyboard.press("Enter");
  const question = page.getByRole("dialog");
  await expect(question.getByRole("heading")).toHaveText(`Confirmer ${apres} pour Camille ${fiche.nom} ?`);
  await expect(question).toContainText("Les liens déjà envoyés ne fonctionneront plus.");
  await expect(question.getByRole("button", { name: "Annuler" })).toBeFocused();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");

  await expect(page.getByText("Adresse confirmée.")).toBeVisible();
  await expect(panneau).not.toContainText("Adresse à confirmer");
  await expect(ligne).not.toContainText("Adresse à confirmer");
  await expect(panneau.getByRole("heading", { level: 2 })).toBeFocused();

  await panneau.getByRole("button", { name: /^Modifier/ }).focus();
  await page.keyboard.press("Enter");
  const champ = page.getByRole("dialog").locator('input[type="email"]');
  await expect(champ).toHaveAttribute("readonly", "");
  await expect(champ).toHaveValue(apres);
  await expect(page.getByRole("dialog")).toContainText("Adresse reprise de la fiche du salarié.");
  // Lecture seule : grise comme un champ desactive, mais toujours atteignable au clavier et decrit par son aide.
  await expect(champ).toHaveAccessibleDescription("Adresse reprise de la fiche du salarié.");
  await page.getByRole("dialog").getByLabel("Nom de la personne").focus();
  await page.keyboard.press("Tab");
  await expect(champ).toBeFocused();
  for (const [theme, fond, texte] of [["light", "rgb(236, 236, 241)", "rgb(92, 92, 98)"],
    ["dark", "rgb(21, 31, 51)", "rgb(154, 168, 189)"]]) {
    await page.emulateMedia({ colorScheme: theme });
    await expect(champ).toHaveCSS("background-color", fond);
    await expect(champ).toHaveCSS("color", texte);
    await expect(champ).toHaveCSS("cursor", "auto");
  }
});
