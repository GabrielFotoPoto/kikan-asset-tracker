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

// Etape 7/10 EDR (C19-C25, C29-C35) : carte Suivi du dernier utilisateur (coupee par defaut,
// rappel RGPD + confirmation serveur a l'activation, aide "Option coupee" affichee seulement quand coupee,
// erreurs hors bornes, alerte coupure) et proposition « Utilisateur different » dans Changements EDR
// ouvrant le parcours habituel sans donnee personnelle dans l'URL (C23). Donnees fictives uniquement.
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { apiPut } from "../lib/session.js";

test.describe.configure({ mode: "serial" });

const SORTIE_CAPTURES = process.env.KIKAN_E2E_SORTIE
  ? join(process.env.KIKAN_E2E_SORTIE, "captures-etape-7-impl")
  : null;

async function capturer(page, nom, largeur, element) {
  if (!SORTIE_CAPTURES) return;
  mkdirSync(SORTIE_CAPTURES, { recursive: true });
  await page.setViewportSize({ width: largeur, height: largeur <= 400 ? 844 : 900 });
  await element.evaluate((el) => el.scrollIntoView({ block: "start", behavior: "instant" }));
  await page.screenshot({ path: join(SORTIE_CAPTURES, `${nom}-${largeur}.png`), animations: "disabled" });
}

const carteUser = (page) => page.getByRole("region", { name: "Suivi du dernier utilisateur (EDR)" });

test("etape 7 : carte dernier utilisateur (coupee, rappel RGPD, activation, erreurs bornes, coupure)", async ({ page }) => {
  await apiPut(page.request, "/edr/reglages", {
    suivre_dernier_utilisateur: false,
    seuil_dernier_utilisateur_jours: 7,
    conservation_dernier_utilisateur_jours: 30,
    comptes_ignores: ["admin", "administrateur", "adm-*", "adm_*", "svc*"],
  });

  await page.goto("/parametres?theme=jetons&onglet=integrations#source-edr");
  const carte = carteUser(page);
  await expect(carte).toBeVisible();

  // Etat coupee par defaut : aide visible
  const chkActif = carte.locator("#edr-user-actif");
  await expect(chkActif).not.toBeChecked();
  await expect(carte).toContainText("Option coupée : aucun champ utilisateur n'est lu");
  await capturer(page, "source-edr-user-coupee", 1280, carte);

  // Activation : l'aide "Option coupee" disparait, le rappel RGPD apparait
  await chkActif.check();
  await expect(carte).not.toContainText("Option coupée : aucun champ utilisateur n'est lu");
  await expect(carte).toContainText("Information préalable des salariés requise");
  await capturer(page, "source-edr-user-activation", 1280, carte);

  // Sans confirmation : refus avant enregistrement
  await carte.getByRole("button", { name: "Enregistrer" }).click();
  await expect(carte).toContainText("Confirmez l'information préalable des salariés avant d'activer.");

  // Avec confirmation : enregistrement OK, etat actif
  await carte.locator("#edr-user-confirmer-info").check();
  await carte.getByRole("button", { name: "Enregistrer" }).click();
  await expect(carte).toContainText("Enregistré");
  await expect(carte).not.toContainText("Option coupée : aucun champ utilisateur n'est lu");
  await capturer(page, "source-edr-user-actif", 1280, carte);

  // Erreurs hors bornes (seuil 120, conservation 45)
  await carte.locator("#edr-user-seuil").fill("120");
  await carte.locator("#edr-user-conservation").fill("45");
  await expect(carte).toContainText("Le seuil doit être un entier compris entre 1 et 90 jours.");
  await expect(carte).toContainText("La durée de conservation doit être un entier compris entre 1 et 30 jours.");
  await capturer(page, "source-edr-user-erreurs", 1280, carte);

  // Annuler puis couper : alerte d'effacement immediat
  await carte.getByRole("button", { name: "Annuler" }).click();
  await chkActif.uncheck();
  await expect(carte).toContainText("Effacement immédiat :");
  await carte.getByRole("button", { name: "Enregistrer" }).click();
  await expect(carte).toContainText("Enregistré");
  await expect(carte).toContainText("Option coupée : aucun champ utilisateur n'est lu");
});

test("etape 7 : Changements EDR utilisateur_different ouvre Remise/Echange sans donnee dans l'URL (C23)", async ({ page }) => {
  await page.route("**/api/assets", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([
        { id: 901, identifiant_interne: "ZZ-TEST-PC-040", numero_serie: "SN-ZZ-040", type: "Portable", statut: "affecte" },
        { id: 902, identifiant_interne: "ZZ-TEST-PC-041", numero_serie: "SN-ZZ-041", type: "Portable", statut: "stock" },
        { id: 903, identifiant_interne: "ZZ-TEST-PC-042", numero_serie: "SN-ZZ-042", type: "Portable", statut: "rendu" },
      ]),
    });
  });

  // Interception locale de GET /edr/changements pour verifier le rendu et la navigation C23
  await page.route("**/edr/changements*", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        source_active: true,
        mode_actif: "api",
        source_injoignable: false,
        avertissement: null,
        derniere_lecture_le: "2026-12-31T08:00:00Z",
        seuil_obsolescence_jours: 7,
        total_propositions: 3,
        nb_masquees: 0,
        compteurs_par_genre: { utilisateur_different: 3 },
        rattachees: [],
        propositions: [
          {
            source_id: 1,
            machine_edr_id: 101,
            id_edr: "11111111-1111-1111-1111-111111111140",
            genre: "utilisateur_different",
            empreinte: "emp-u-40",
            empreinte_acceptation: "emp-acc-u-40",
            nom_hote: "ZZ-TEST-PC-040",
            numero_serie: "SN-ZZ-040",
            categorie: "poste",
            groupable: false,
            preselectionnable: false,
            asset_id: 901,
            identifiant_interne_actuel: "ZZ-TEST-PC-040",
            asset_statut: "affecte",
            attributaire_actuel_id: 501,
            attributaire_actuel_nom: "Alex Démo",
            utilisateur_reconnu_id: 502,
            utilisateur_reconnu_nom: "Camille Exemple",
            jours_observation: 12,
            masquee: false,
          },
          {
            source_id: 1,
            machine_edr_id: 102,
            id_edr: "11111111-1111-1111-1111-111111111141",
            genre: "utilisateur_different",
            empreinte: "emp-u-41",
            empreinte_acceptation: "emp-acc-u-41",
            nom_hote: "ZZ-TEST-PC-041",
            numero_serie: "SN-ZZ-041",
            categorie: "poste",
            groupable: false,
            preselectionnable: false,
            asset_id: 902,
            identifiant_interne_actuel: "ZZ-TEST-PC-041",
            asset_statut: "stock",
            attributaire_actuel_id: null,
            attributaire_actuel_nom: null,
            utilisateur_reconnu_id: 503,
            utilisateur_reconnu_nom: "Sacha Fictif",
            jours_observation: 9,
            masquee: false,
          },
          {
            source_id: 1,
            machine_edr_id: 103,
            id_edr: "11111111-1111-1111-1111-111111111142",
            genre: "utilisateur_different",
            empreinte: "emp-u-42",
            empreinte_acceptation: "emp-acc-u-42",
            nom_hote: "ZZ-TEST-PC-042",
            numero_serie: "SN-ZZ-042",
            categorie: "poste",
            groupable: false,
            preselectionnable: false,
            asset_id: 903,
            identifiant_interne_actuel: "ZZ-TEST-PC-042",
            asset_statut: "rendu",
            attributaire_actuel_id: null,
            attributaire_actuel_nom: null,
            utilisateur_reconnu_id: 504,
            utilisateur_reconnu_nom: "Lou Test",
            jours_observation: 10,
            masquee: false,
          },
        ],
      }),
    });
  });

  await page.goto("/materiel?vue=changements-edr");
  await expect(page.getByText("ZZ-TEST-PC-040")).toBeVisible();
  await expect(page.getByText("Camille Exemple")).toBeVisible();
  await expect(page.getByText("Vu depuis 12 jours")).toBeVisible();
  await expect(page.getByText("Sacha Fictif")).toBeVisible();
  await expect(page.getByText("Aucun attributaire").first()).toBeVisible();
  await expect(page.getByText("Lou Test")).toBeVisible();
  await expect(page.locator("tr", { hasText: "ZZ-TEST-PC-042" })).toContainText("Rendu");
  await expect(page.locator("tr", { hasText: "ZZ-TEST-PC-042" })).not.toContainText("En stock");

  const zoneTableau = page.getByRole("heading", { name: "Évolutions des fiches" });
  await capturer(page, "changements-edr-user-diff", 1280, zoneTableau);

  // Clic "Preparer la remise" -> ouvre /remises sans aucune donnee personnelle dans l'URL (C23)
  await page.locator("tr", { hasText: "ZZ-TEST-PC-041" }).getByRole("button", { name: "Préparer la remise" }).click();
  await expect(page).toHaveURL(/\/remises$/);
  expect(page.url()).not.toContain("Sacha");
  expect(page.url()).not.toContain("503");
  expect(page.url()).not.toContain("?");
});
