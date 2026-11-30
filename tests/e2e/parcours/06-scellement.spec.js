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

// Remise de materiel signee a la souris puis scellee : le PDF telecharge porte une signature PAdES.
// Le salarie et le materiel sont prepares par l'API (deja couverts par leurs propres parcours).
import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";
import { PASSAGE, apiPost } from "../lib/session.js";

const NOM = `Scelle${PASSAGE}`;
const SERIE = `SN-SCEL-${PASSAGE}`;

async function signerALaSouris(page) {
  const zone = page.getByLabel("Zone de signature");
  const cadre = await zone.boundingBox();
  const x0 = cadre.x + cadre.width * 0.15;
  const y0 = cadre.y + cadre.height * 0.6;
  await page.mouse.move(x0, y0);
  await page.mouse.down();
  for (let i = 1; i <= 24; i += 1) {
    await page.mouse.move(x0 + i * cadre.width * 0.028, y0 - Math.sin(i / 3) * cadre.height * 0.25);
  }
  await page.mouse.up();
}

test("Remise : creer l'affectation, signer a la souris, telecharger le PDF scelle", async ({ page }) => {
  await apiPost(page.request, "/users", { nom: NOM, prenom: "Alex", matricule: `SCEL-${PASSAGE}`, email: `alex.${PASSAGE.toLowerCase()}@exemple.test` });
  await apiPost(page.request, "/assets", { identifiant_interne: `E2E-TEL-${PASSAGE}`, type: "Smartphone", marque: "Samsung", modele: "Galaxy A55", numero_serie: SERIE, statut: "stock" });

  await page.goto("/remises");
  await expect(page.getByRole("heading", { name: "Remises de matériel" })).toBeVisible();
  await page.getByRole("button", { name: "Nouvelle remise…" }).click();
  const feuille = page.getByRole("dialog", { name: "Nouvelle remise" });
  await feuille.getByRole("combobox", { name: /^Salarié/ }).selectOption({ label: `Alex ${NOM}` });
  await feuille.getByLabel("Rechercher dans le matériel en stock").fill(SERIE);
  await feuille.getByRole("checkbox", { name: SERIE }).check();
  await feuille.getByRole("button", { name: "Créer l'affectation" }).click();
  await expect(feuille).toBeHidden();

  const ligne = page.getByRole("row").filter({ hasText: `Alex ${NOM}` });
  await expect(ligne).toContainText("Non signée");
  await ligne.getByRole("button", { name: "Signer" }).click();

  await expect(page).toHaveURL(/\/signer\/remise\/\d+$/);
  await expect(page.getByRole("heading", { name: `Alex ${NOM}` })).toBeVisible();
  const valider = page.getByRole("button", { name: "Valider et signer" });
  await expect(valider).toBeDisabled();  // ni consentement ni signature
  await page.getByRole("checkbox", { name: /Je reconnais avoir reçu le matériel/ }).check();
  await signerALaSouris(page);
  await expect(valider).toBeEnabled();
  await valider.click();

  await expect(page.getByRole("heading", { name: "Document signé et scellé" })).toBeVisible({ timeout: 30_000 });
  const [telechargement] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Télécharger le PDF scellé" }).click(),
  ]);
  const pdf = (await readFile(await telechargement.path())).toString("latin1");
  expect(pdf.startsWith("%PDF-"), "fichier PDF").toBeTruthy();
  expect(pdf, "signature electronique presente").toContain("/ByteRange");
  expect(pdf, "signature au format PAdES").toContain("ETSI.CAdES.detached");
});
