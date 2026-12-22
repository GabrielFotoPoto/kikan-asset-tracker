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

test("Fiche du correctif : saisie, motif exigé, état en attente, lien https cliquable", async ({ page }) => {
  const ticket = await apiPost(page.request, "/tickets", {
    nature_code: "correctif_securite", criticite: "moyenne", titre: `Correctif fictif ${PASSAGE}`, description: "Donnée fictive de test.",
  });
  await page.goto(`/tickets/${ticket.id}`);
  const fiche = page.getByRole("region", { name: "Fiche du correctif" });
  const enregistrer = async (statut) => {
    const reponse = page.waitForResponse((r) => r.url().endsWith(`/api/tickets/${ticket.id}/correctif`) && r.request().method() === "PUT");
    await fiche.getByRole("button", { name: "Enregistrer la fiche" }).click();
    expect((await reponse).status()).toBe(statut);
  };

  await fiche.getByLabel("Lien https de l'avis").fill("http://editeur.exemple.test/avis");
  await enregistrer(422);
  await expect(page.getByText(/Lien invalide/).first()).toBeVisible();

  await fiche.getByLabel("Lien https de l'avis").fill("https://editeur.exemple.test/avis");
  await fiche.getByLabel("Titre de l'avis").fill("Avis fictif <b>1</b>");
  await fiche.getByRole("group", { name: "Importance" }).getByRole("button", { name: "Haute" }).click();
  await fiche.getByRole("group", { name: "Correctif publié par l'éditeur" }).getByRole("button", { name: "Pas encore" }).click();
  await fiche.getByLabel("Contournement").fill("Fonction désactivée.");
  await enregistrer(200);
  await expect(fiche.getByText("En attente de correctif, contournement en place.")).toBeVisible();
  const lien = fiche.getByRole("link", { name: /Avis fictif <b>1<\/b>/ });
  await expect(lien).toHaveAttribute("href", "https://editeur.exemple.test/avis");
  await expect(lien).toHaveAttribute("rel", "noopener noreferrer");

  await fiche.getByRole("group", { name: "Applicabilité" }).getByRole("button", { name: "Non concerné" }).click();
  await fiche.getByRole("button", { name: "Enregistrer la fiche" }).click();
  await expect(fiche.getByLabel("Analyse d'applicabilité"), "motif exigé avant l'envoi").toBeFocused();
  await fiche.getByLabel("Analyse d'applicabilité").fill("Produit absent.");
  // Un collegue change la fiche, puis une autre action recharge la page : la saisie en cours reste, le reste suit le serveur.
  const collegue = await page.request.put(`/api/tickets/${ticket.id}/correctif`, { headers: { "X-Kikan-Request": "1" }, data: { titre: "Avis du collègue" } });
  expect(collegue.status()).toBe(200);
  await page.getByLabel("Réponse publique").last().fill("Message fictif.");
  await page.getByRole("button", { name: /Publier la réponse/ }).click();
  await expect(fiche.getByLabel("Titre de l'avis")).toHaveValue("Avis du collègue");
  await expect(fiche.getByLabel("Analyse d'applicabilité")).toHaveValue("Produit absent.");
  await enregistrer(200);
  await page.route("**/api/tickets/*/correctif", (r) => r.fulfill({ status: 500, json: { detail: "Panne fictive" } }));
  await page.reload();
  await expect(page.getByText("Donnée fictive de test."), "fiche en panne : le ticket reste affiché").toBeVisible();
  await page.unroute("**/api/tickets/*/correctif");
  await page.reload();
  await expect(fiche.getByRole("group", { name: "Applicabilité" }).getByRole("button", { name: "Non concerné" })).toHaveAttribute("aria-pressed", "true");
});
