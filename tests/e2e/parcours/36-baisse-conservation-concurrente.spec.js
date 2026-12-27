/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

// Parcours navigateur de la baisse concurrente de conservation (RGPD et veille CERT-FR).
// Verifie C1 (refus serveur + dialogue montrant la valeur actuelle) et C3 (nouveau changement avant clic).
import { expect, test } from "@playwright/test";

const CSRF = { "X-Kikan-Request": "1" };

test("RGPD : baisse concurrente demandes de poste (12 -> 24 puis 24 -> 36 avant clic)", async ({ page }) => {
  await page.goto("/rgpd");
  const champ = page.getByLabel(/Conservation des demandes de poste/);
  await expect(champ).toHaveValue("12");

  // A monte la conservation de 12 a 24 mois pendant que l'ecran de B est ouvert.
  const rA1 = await page.request.put("/api/rgpd/retention", {
    headers: CSRF,
    data: { retention_demandes_poste_mois: 24 },
  });
  expect(rA1.status()).toBe(200);

  try {
    // B saisit 18 (pense monter 12 -> 18) et enregistre : le serveur refuse en 409, le dialogue montre 24.
    await champ.fill("18");
    const btnEnregistrer = champ.locator("xpath=ancestor::form").getByRole("button", { name: /^Enregistrer/ });
    await btnEnregistrer.click();

    const dialogue = page.getByRole("alertdialog");
    await expect(dialogue).toBeVisible();
    await expect(dialogue).toContainText("La durée actuelle est de 24 mois.");

    if (process.env.KIKAN_E2E_SORTIE) {
      await page.screenshot({ path: `${process.env.KIKAN_E2E_SORTIE}/captures-cons/rgpd-confirm-baisse-24.png`, fullPage: false });
    }

    // C3 : avant le clic de B, A monte encore la valeur de 24 a 36 mois.
    const rA2 = await page.request.put("/api/rgpd/retention", {
      headers: CSRF,
      data: { retention_demandes_poste_mois: 36 },
    });
    expect(rA2.status()).toBe(200);

    // B confirme sur l'ancien dialogue (24) : rien n'est ecrit, le dialogue se rouvre avec 36.
    await dialogue.getByRole("button", { name: "Raccourcir" }).click();
    await expect(dialogue).toBeVisible();
    await expect(dialogue).toContainText("La durée actuelle est de 36 mois.");

    // B confirme cette fois avec 36 : enregistre.
    await dialogue.getByRole("button", { name: "Raccourcir" }).click();
    await expect(dialogue).toBeHidden();
    await expect(champ).toHaveValue("18");
  } finally {
    const lu = await (await page.request.get("/api/rgpd/retention")).json();
    if (lu.retention_demandes_poste_mois !== 12) {
      await page.request.put("/api/rgpd/retention", {
        headers: CSRF,
        data: {
          retention_demandes_poste_mois: 12,
          retention_demandes_poste_mois_actuelle: lu.retention_demandes_poste_mois,
        },
      });
    }
  }
});

test("Veille CERT-FR : baisse concurrente de conservation (90 -> 180 puis 180 -> 240 avant clic)", async ({ page }) => {
  await page.goto("/parametres?theme=support&onglet=tickets");
  const champ = page.getByLabel(/Conservation des avis traités/);
  await expect(champ).toHaveValue("90");

  // A monte de 90 a 180 jours.
  const rA1 = await page.request.put("/api/parametres/tickets", {
    headers: CSRF,
    data: { correctif_veille_conservation_jours: 180 },
  });
  expect(rA1.status()).toBe(200);

  try {
    await champ.fill("120");
    const btnEnregistrer = champ.locator("xpath=ancestor::form").getByRole("button", { name: /^Enregistrer/ });
    await btnEnregistrer.click();

    const dialogue = page.getByRole("alertdialog");
    await expect(dialogue).toBeVisible();
    await expect(dialogue).toContainText("La durée actuelle est de 180 jours.");

    if (process.env.KIKAN_E2E_SORTIE) {
      await page.screenshot({ path: `${process.env.KIKAN_E2E_SORTIE}/captures-cons/veille-confirm-baisse-180.png`, fullPage: false });
    }

    // C3 : A passe a 240 avant le clic de confirmation.
    const rA2 = await page.request.put("/api/parametres/tickets", {
      headers: CSRF,
      data: { correctif_veille_conservation_jours: 240 },
    });
    expect(rA2.status()).toBe(200);

    await dialogue.getByRole("button", { name: "Réduire la conservation" }).click();
    await expect(dialogue).toBeVisible();
    await expect(dialogue).toContainText("La durée actuelle est de 240 jours.");

    await dialogue.getByRole("button", { name: "Réduire la conservation" }).click();
    await expect(dialogue).toBeHidden();
    await expect(champ).toHaveValue("120");
  } finally {
    const lu = await (await page.request.get("/api/parametres/tickets")).json();
    if (lu.correctif_veille_conservation_jours !== 90) {
      await page.request.put("/api/parametres/tickets", {
        headers: CSRF,
        data: {
          correctif_veille_conservation_jours: 90,
          correctif_veille_conservation_jours_actuelle: lu.correctif_veille_conservation_jours,
        },
      });
    }
  }
});
