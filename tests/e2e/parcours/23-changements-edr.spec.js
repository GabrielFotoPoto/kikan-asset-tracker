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

// Lot Changements EDR, PR 3/10 : ecran « Changements EDR » sous Parc > Materiel,
// encart « Vu par l'EDR » sur la fiche materiel, gestes, 409 et controle des droits.
import { expect, test } from "@playwright/test";
import { simulerChangementsEdr } from "../accessibilite/simulations.js";
import { PASSAGE, apiPost } from "../lib/session.js";

const EMP_A = "a".repeat(64);
const EMP_B = "b".repeat(64);

test("Changements EDR : source desactivee affiche le message sans liste (C2)", async ({ page }) => {
  await page.route(/\/api\/edr\/changements(\?.*)?$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        source_active: false,
        mode_actif: "csv",
        source_injoignable: false,
        avertissement: null,
        derniere_lecture_le: null,
        seuil_obsolescence_jours: 30,
        total_propositions: 0,
        nb_masquees: 0,
        compteurs_par_genre: {},
        propositions: [],
        rattachees: [],
      }),
    }));

  await page.goto("/materiel?vue=changements-edr");
  await expect(page.getByRole("heading", { name: "Changements EDR" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Source désactivée" })).toBeVisible();
  await expect(page.getByRole("table")).toHaveCount(0);
});

test("Changements EDR : source injoignable affiche avertissement et derniere copie (C3)", async ({ page }) => {
  await page.route(/\/api\/edr\/changements(\?.*)?$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        source_active: true,
        mode_actif: "api",
        source_injoignable: true,
        avertissement: "Source EDR injoignable : propositions calculées sur la dernière copie disponible.",
        derniere_lecture_le: "2026-12-28T06:00:00Z",
        seuil_obsolescence_jours: 30,
        total_propositions: 1,
        nb_masquees: 0,
        compteurs_par_genre: { nouvelle_machine: 1 },
        propositions: [
          {
            source_id: 1, machine_edr_id: 101, id_edr: "edr-pc-001", genre: "nouvelle_machine",
            empreinte: EMP_A, nom_hote: "ZZ-TEST-PC-001", numero_serie: "DEMO-SN-0001",
            os_nom: "Windows 11", os_type: "desktop", os_version: "24H2",
            categorie: "poste", etat: "absente", a_part: false, groupable: true, preselectionnable: true,
            asset_id: null, candidats_asset_ids: [], avant: null, apres: "ZZ-TEST-PC-001",
            derniere_vue_le: "2026-12-28T06:00:00Z", jours_absence: null, masquee: false, decision: null, jusqu_au: null,
          },
        ],
        rattachees: [],
      }),
    }));

  await page.goto("/materiel?vue=changements-edr");
  await expect(page.locator(".k-edr-avert")).toContainText("Source injoignable");
  await expect(page.getByText("ZZ-TEST-PC-001")).toBeVisible();
});

test("Changements EDR : preselection prudente, evolutions sans Accepter, et conflit 409", async ({ page }) => {
  await simulerChangementsEdr(page);
  await page.route(/\/api\/assets\/catalogue\/types$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(["PC portable", "PC fixe", "Serveur"]),
    }));
  await page.route(/\/api\/entites$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([{ id: 1, nom: "ZZ-TEST-Entité A", code: "ZZ-A" }]),
    }));
  await page.route(/\/api\/edr\/changements\/accepter$/, (route) =>
    route.fulfill({
      status: 409,
      contentType: "application/json",
      body: JSON.stringify({
        nb_crees: 0,
        nb_conflits: 1,
        resultats: [
          {
            source_id: 1,
            id_edr: "edr-pc-001",
            genre: "nouvelle_machine",
            statut: "conflit",
            asset_id: null,
            identifiant_interne: null,
            message: "La proposition a changé depuis son affichage.",
            proposition_actuelle: {
              source_id: 1, machine_edr_id: 101, id_edr: "edr-pc-001", genre: "nouvelle_machine",
              empreinte: EMP_B, nom_hote: "ZZ-TEST-PC-001-MAJ", numero_serie: "DEMO-SN-0001",
              os_nom: "Windows 11", os_type: "desktop", os_version: "24H2",
              categorie: "poste", etat: "absente", a_part: false, groupable: true, preselectionnable: true,
              asset_id: null, candidats_asset_ids: [], avant: null, apres: "ZZ-TEST-PC-001-MAJ",
              derniere_vue_le: "2026-12-31T06:00:00Z", jours_absence: null, masquee: false, decision: null, jusqu_au: null,
            },
          },
        ],
      }),
    }));

  await page.goto("/materiel?vue=changements-edr");
  await expect(page.getByText("ZZ-TEST-PC-001")).toBeVisible();
  await expect(page.getByText("ZZ-TEST-MOB-001")).toBeVisible();
  await expect(page.getByText("ZZ-TEST-SRV-001")).toBeVisible();

  // Evolutions affichees sans bouton Accepter (PR 4)
  const tableauEvolutions = page.getByRole("table", { name: "Changements sur des fiches existantes" });
  await expect(tableauEvolutions).toBeVisible();
  await expect(tableauEvolutions.getByRole("button", { name: /Accepter/i })).toHaveCount(0);

  // Cocher les absentes ne coche ni le mobile sans serie ni le serveur
  await page.getByRole("button", { name: "Cocher les lignes « Absente » affichées" }).click();
  await expect(page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-PC-001" })).toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-MOB-001" })).not.toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-SRV-001" })).not.toBeChecked();

  // Choisir type et entite, confirmer, puis verifier la gestion du 409 (ligne actualisee)
  await page.getByLabel("Type pour la sélection").selectOption({ index: 1 });
  await page.getByLabel("Entité").selectOption({ label: "ZZ-TEST-Entité A" });
  await page.getByRole("button", { name: "Accepter la sélection..." }).click();
  await page.getByRole("button", { name: "Créer les fiches" }).click();

  await expect(page.locator(".k-edr-avert")).toContainText("ont changé depuis l'affichage");
  await expect(page.getByText("ZZ-TEST-PC-001-MAJ")).toBeVisible();
});

test("Fiche materiel : encart Vu par l'EDR visible et date pour informatique", async ({ page }) => {
  await apiPost(page.request, "/assets", {
    type: "PC portable",
    identifiant_interne: `ZZ-TEST-EDR-${PASSAGE}`,
    numero_serie: `DEMO-EDR-${PASSAGE}`,
    statut: "stock",
  });
  await simulerChangementsEdr(page);
  await page.goto("/materiel");
  await page.getByRole("row").filter({ hasText: `ZZ-TEST-EDR-${PASSAGE}` }).click();
  const encart = page.getByRole("region", { name: "Vu par l'EDR" });
  await expect(encart).toBeVisible();
  await expect(encart).toContainText("ZZ-TEST-PC-120");
  await expect(encart).toContainText("DEMO-SN-0020");
  await expect(encart).toContainText("Windows 11 24H2");
});

test("Droits : un compte non-informatique ne voit ni la vue Changements EDR ni l'encart Vu par l'EDR", async ({ page }) => {
  await apiPost(page.request, "/assets", {
    type: "PC portable",
    identifiant_interne: `ZZ-TEST-EDR-DROIT-${PASSAGE}`,
    numero_serie: `DEMO-EDR-DROIT-${PASSAGE}`,
    statut: "stock",
  });
  // Simule un utilisateur lecture sur /auth/me pour verifier la garde cote interface
  await page.route(/\/api\/auth\/me$/, async (route) => {
    const res = await route.fetch();
    const me = await res.json();
    await route.fulfill({ response: res, json: { ...me, role: "lecture" } });
  });
  let appelVuParEdr = false;
  await page.route(/\/api\/edr\/materiel\/\d+\/vu-par-edr$/, (route) => {
    appelVuParEdr = true;
    return route.fulfill({ status: 404, body: "Not Found" });
  });

  await page.goto("/materiel");
  await expect(page.getByRole("button", { name: /Changements EDR/ })).toHaveCount(0);
  await page.getByRole("row").filter({ hasText: `ZZ-TEST-EDR-DROIT-${PASSAGE}` }).click();
  await expect(page.getByRole("region", { name: "Vu par l'EDR" })).toHaveCount(0);
  expect(appelVuParEdr).toBe(false);

  await page.goto("/changements-edr");
  await expect(page.getByRole("heading", { name: /introuvable/i })).toBeVisible();
});
