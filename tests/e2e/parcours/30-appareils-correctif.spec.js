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

import { expect, test } from "@playwright/test";
import { apiPost, PASSAGE } from "../lib/session.js";

test("Appareils d'un correctif : ajout collé, pilote en échec, déploiement général annoncé puis confirmé", async ({ page }) => {
  const noms = [1, 2, 3, 4].map((n) => `DEMO-COR-${PASSAGE}-${n}`);
  for (const identifiant_interne of noms) {
    await apiPost(page.request, "/assets", { type: "Ordinateur portable", identifiant_interne });
  }
  const ticket = await apiPost(page.request, "/tickets", {
    nature_code: "correctif_securite", titre: `Correctif appareils ${PASSAGE}`, description: "Donnée fictive de test.",
  });
  await page.goto(`/tickets/${ticket.id}`);
  const carte = page.getByRole("region", { name: "Appareils concernés" });

  await carte.getByText("Ajouter des appareils").click();
  const liste = carte.getByLabel("Identifiants internes ou numéros de série");
  await liste.fill(`${noms.join("\n")}\nZZ-INCONNU`);
  await carte.getByRole("button", { name: "Ajouter", exact: true }).click();
  await expect(page.getByText(/ZZ-INCONNU/).first()).toBeVisible();
  await expect(carte.getByText(/Appareils : 0\./)).toBeVisible();
  await liste.fill(noms.join("\n"));
  await carte.getByLabel("Ligne libre (serveur, application absente du parc)").fill("Application DEMO <b>web</b>");
  await carte.getByRole("button", { name: "Ajouter", exact: true }).click();
  await expect(carte.getByText(/Appareils : 5\./)).toBeVisible();
  await expect(carte.getByText("Application DEMO <b>web</b>")).toBeVisible();

  await carte.getByRole("button", { name: `Au pilote : ${noms[0]}` }).click();
  await carte.getByRole("button", { name: `En échec : ${noms[0]}` }).click();
  await expect(carte.getByText(/en échec : 1,/)).toBeVisible();

  await carte.getByRole("button", { name: "Déploiement général terminé" }).click();
  await carte.getByLabel("Outil utilisé").fill("Outil DEMO");
  await carte.getByLabel(`Sélectionner ${noms[1]}`).check();
  await carte.getByLabel("Identifiants en échec ou non mis à jour").fill("zz-inconnu");
  await expect(carte.getByRole("button", { name: "Valider le déploiement" })).toBeDisabled();
  await carte.getByLabel("Identifiants en échec ou non mis à jour").fill(noms[2].toLowerCase());
  // Pilote (déjà en échec) hors compte, un coché et un collé : restent le 4e et la ligne libre.
  await expect(carte.getByText("En échec signalés : 2. Seront notés corrigés : 2.")).toBeVisible();
  await carte.getByRole("button", { name: "Valider le déploiement" }).click();
  const dialogue = page.getByRole("dialog");
  await expect(dialogue).toContainText("Outil DEMO");
  await dialogue.getByRole("button", { name: "Valider le déploiement" }).click();
  await expect(carte.getByText("Appareils : 5. Corrigés : 2, en échec : 3, à faire : 0. Groupe pilote : 1.")).toBeVisible();

  await carte.getByRole("button", { name: `Retirer : ${noms[3]}` }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Retirer" }).click();
  await expect(carte.getByText(/Appareils : 4\./)).toBeVisible();
});
