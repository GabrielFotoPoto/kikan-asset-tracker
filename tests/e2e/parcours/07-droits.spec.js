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

// Droits : un compte RH ne voit ni le Parametrage ni les jetons d'integration, dans l'interface comme dans l'API
// (le serveur reste seul juge ; l'interface ne fait que masquer).
import { randomBytes } from "node:crypto";
import { expect, test } from "@playwright/test";
import { PASSAGE, apiPost, seConnecter } from "../lib/session.js";

test("compte RH : Parametrage et jetons refuses par l'interface et par l'API", async ({ page, browser }) => {
  const rh = { username: `rh.e2e.${PASSAGE.toLowerCase()}`, password: `Rh-${randomBytes(12).toString("hex")}-Aa1` };
  await apiPost(page.request, "/auth/accounts", { ...rh, role: "rh", portee_globale: true, nom_affiche: "RH essai" });

  const { baseURL } = test.info().project.use;
  const contexte = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
  try {
    const vue = await contexte.newPage();
    await seConnecter(vue, rh);
    await expect(vue.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
    await expect(vue.getByRole("link", { name: "Paramétrage" })).toHaveCount(0);

    for (const chemin of ["/parametres", "/stockage", "/sauvegarde", "/renouvellements", "/renouveler", "/journal", "/adresse-inconnue"]) {
      await vue.goto(chemin);
      await expect(vue.getByRole("heading", { name: "Page introuvable" })).toBeVisible();
      await expect(vue).toHaveTitle("Page introuvable - Kikan");
      await expect(vue).toHaveURL(new URL(chemin, baseURL).href);
      await expect(vue.getByRole("navigation", { name: "Fil d'Ariane" })).toHaveCount(0);
    }


    // Destination « Acces et revues » (lot B4) : la RH garde ses deux vues, sans gagner un droit de l'informatique.
    await vue.goto("/acces");
    const destination = vue.getByRole("group", { name: "Vue des accès et des revues" });
    await expect(destination.getByRole("button")).toHaveCount(2);
    await expect(destination.getByRole("button", { name: "Accès applicatifs" })).toHaveAttribute("aria-pressed", "true");
    await expect(vue.getByRole("heading", { name: "Accès applicatifs", level: 1 })).toBeVisible();
    await expect(vue.locator("#contenu .k-btn-principal")).toHaveCount(0);  // Ajouter une application : informatique seulement
    await vue.goto("/acces?vue=revues");
    await expect(destination.getByRole("button", { name: "Revue des accès" })).toHaveAttribute("aria-pressed", "true");
    await expect(vue.getByRole("heading", { name: "Revue des accès", level: 1 })).toBeVisible();
    await expect(vue.getByRole("button", { name: "Retraits à confirmer" })).toHaveCount(0);  // vue de l'informatique

    for (const chemin of ["/api/parametres/postes", "/api/integrations/tokens", "/api/auth/accounts"]) {
      const r = await vue.request.get(chemin, { headers: { "X-Kikan-Request": "1" } });
      expect(r.status(), `RH sur ${chemin}`).toBe(403);
    }
    const ecriture = await vue.request.post("/api/integrations/tokens", {
      headers: { "X-Kikan-Request": "1" }, data: { nom: "jeton pirate", source: "api", droits: ["assets_lecture"], portee_globale: true, jours: 1 },
    });
    expect(ecriture.status(), "RH ne cree pas de jeton").toBe(403);
  } finally {
    await contexte.close();
  }
});
