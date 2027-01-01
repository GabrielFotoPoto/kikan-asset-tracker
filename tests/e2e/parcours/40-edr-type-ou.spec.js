/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

// Etape 6/10 EDR (C28) : carte de correspondance OU -> type de materiel, validation doublon,
// persistance et bilan a 3 nombres sans libelle d'OU. Donnees fictives exemple.test uniquement.
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { apiGet, apiPost, apiPut } from "../lib/session.js";

test.describe.configure({ mode: "serial" });

const SORTIE_CAPTURES = process.env.KIKAN_E2E_SORTIE
  ? join(process.env.KIKAN_E2E_SORTIE, "captures-etape-6-impl")
  : null;

async function capturer(page, nom, largeur, element) {
  if (!SORTIE_CAPTURES) return;
  mkdirSync(SORTIE_CAPTURES, { recursive: true });
  await page.setViewportSize({ width: largeur, height: largeur <= 400 ? 844 : 900 });
  await element.evaluate((el) => el.scrollIntoView({ block: "start", behavior: "instant" }));
  await page.screenshot({ path: join(SORTIE_CAPTURES, `${nom}-${largeur}.png`), animations: "disabled" });
}

const carteOu = (page) => page.getByRole("region", { name: "Type de matériel selon l'unité d'organisation" });
const carteApi = (page) => page.getByRole("region", { name: "État de la dernière lecture API" });

test("etape 6 : reglage correspondance OU (vide, ajout, doublon refuse, enregistrement, rechargement)", async ({ page }) => {
  let types = await apiGet(page.request, "/parametres/types");
  let actifs = types.filter((t) => t.actif);
  if (actifs.length < 2) {
    for (const nom of ["Ordinateur portable", "Ordinateur fixe"]) {
      if (!types.some((t) => t.nom.toLowerCase() === nom.toLowerCase())) {
        await apiPost(page.request, "/parametres/types", { nom });
      }
    }
    types = await apiGet(page.request, "/parametres/types");
    actifs = types.filter((t) => t.actif);
  }
  expect(actifs.length).toBeGreaterThanOrEqual(2);
  const typeA = actifs[0];
  const typeB = actifs[1];

  // Etat initial propre
  await apiPut(page.request, "/edr/reglages", { correspondance_ou: [] });

  await page.goto("/parametres?theme=jetons&onglet=integrations#source-edr");
  const carte = carteOu(page);
  await expect(carte).toBeVisible();
  await expect(carte).toContainText("Aucune correspondance définie");
  await expect(carte).toContainText("0 / 100 règles");
  await capturer(page, "ou-vide", 1280, carte);

  // Ajouter 3 regles fictives (dont une virgule echappee)
  const btnAjouter = carte.getByRole("button", { name: "+ Ajouter une règle" });
  await btnAjouter.click();
  await carte.getByLabel("Unité d'organisation, ligne 1").fill("OU=Portables,OU=Postes,DC=exemple,DC=test");
  await carte.getByLabel("Type de matériel, ligne 1").selectOption(String(typeA.id));

  await btnAjouter.click();
  await carte.getByLabel("Unité d'organisation, ligne 2").fill("OU=Postes,DC=exemple,DC=test");
  await carte.getByLabel("Type de matériel, ligne 2").selectOption(String(typeB.id));

  await btnAjouter.click();
  await carte.getByLabel("Unité d'organisation, ligne 3").fill("OU=Postes\\, atelier,DC=exemple,DC=test");
  await carte.getByLabel("Type de matériel, ligne 3").selectOption(String(typeB.id));

  // Tester le refus de doublon a casse differente
  await btnAjouter.click();
  await carte.getByLabel("Unité d'organisation, ligne 4").fill("ou = postes , dc = exemple , dc = test");
  await carte.getByLabel("Type de matériel, ligne 4").selectOption(String(typeA.id));
  await carte.getByRole("button", { name: "Enregistrer" }).click();
  await expect(carte).toContainText("Doublon : cette unité d'organisation figure déjà dans la liste.");

  // Supprimer le doublon et enregistrer
  await carte.getByRole("button", { name: "Supprimer" }).nth(3).click();
  await expect(carte).toContainText("3 / 100 règles");
  await carte.getByRole("button", { name: "Enregistrer" }).click();
  await expect(carte).toContainText("Enregistré");
  await expect(carte.getByRole("button", { name: "Enregistrer" })).toBeDisabled();

  await capturer(page, "ou-regles", 1280, carte);
  await capturer(page, "ou-regles", 390, carte);

  // Recharger la page et verifier la persistance
  await page.reload();
  await expect(carte).toBeVisible();
  await expect(carte.getByLabel("Unité d'organisation, ligne 1")).toHaveValue("OU=Portables,OU=Postes,DC=exemple,DC=test");
  await expect(carte.getByLabel("Unité d'organisation, ligne 3")).toHaveValue("OU=Postes\\, atelier,DC=exemple,DC=test");
});

test("etape 6 : bilan a 3 nombres sans libelle d'OU (normal et 0 reconnue)", async ({ page }) => {
  const reglagesAvant = await apiGet(page.request, "/edr/reglages");
  await apiPut(page.request, "/edr/reglages", { mode: "api" });

  try {
    // Cas normal : 38 avec unite, 34 reconnues, 4 sans unite
    await page.route("**/api/edr/api/etat", async (route) => {
      const resp = await route.fetch();
      const body = await resp.json();
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ...body,
          dernier_statut: "ok",
          derniere_lecture_le: "2026-12-31T08:00:00Z",
          compte: {
            lues: 42,
            nouvelles: 5,
            mises_a_jour: 37,
            disparues: 0,
            reapparues: 0,
            cves: 12,
            cves_ignorees: 0,
            logiciels: 84,
            colonnes_ignorees: 0,
            sans_date: 0,
          },
          ou_avec_unite: 38,
          ou_reconnues: 34,
          ou_sans_unite: 4,
        }),
      });
    });

    await page.goto("/parametres?theme=jetons&onglet=integrations#source-edr");
    const bilan = page.getByTestId("edr-bilan-ou");
    await expect(bilan).toBeVisible();
    await expect(bilan).toContainText("38 machines avec une unité transmise");
    await expect(bilan).toContainText("34 reconnues par une règle");
    await expect(bilan).toContainText("4 sans unité");
    await expect(bilan).not.toContainText("OU=");
    await capturer(page, "bilan-ou-normal", 1280, carteApi(page));

    // Cas 0 reconnue : message d'aide visible
    await page.unroute("**/api/edr/api/etat");
    await page.route("**/api/edr/api/etat", async (route) => {
      const resp = await route.fetch();
      const body = await resp.json();
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ...body,
          dernier_statut: "ok",
          derniere_lecture_le: "2026-12-31T08:00:00Z",
          compte: {
            lues: 42,
            nouvelles: 5,
            mises_a_jour: 37,
            disparues: 0,
            reapparues: 0,
            cves: 12,
            cves_ignorees: 0,
            logiciels: 84,
            colonnes_ignorees: 0,
            sans_date: 0,
          },
          ou_avec_unite: 38,
          ou_reconnues: 0,
          ou_sans_unite: 4,
        }),
      });
    });

    await page.reload();
    await expect(bilan).toContainText("0 reconnue par une règle");
    await expect(carteApi(page)).toContainText("Aucune machine reconnue : vérifiez le format des règles saisies");
    await capturer(page, "bilan-ou-zero", 1280, carteApi(page));
  } finally {
    await apiPut(page.request, "/edr/reglages", {
      mode: reglagesAvant.mode || "csv",
      correspondance_ou: [],
    });
  }
});
