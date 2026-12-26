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
import { simulerVeille, simulerVeilleEnEchec } from "../accessibilite/simulations.js";

// Les compteurs simules relaient le serveur : un test fini pendant cette lecture ferme le contexte sous l'interception.
test.afterEach(({ page }) => page.unrouteAll({ behavior: "wait" }));

test("Accueil : cartes de la veille, puis la vue des avis et ses actions au clavier", async ({ page }) => {
  await simulerVeille(page);
  await page.goto("/");
  await page.getByRole("link", { name: "Voir les avis : Avis à valider" }).click();
  await expect(page).toHaveURL(/\/vulnerabilites$/);
  await expect(page.getByRole("heading", { level: 1, name: "Vulnérabilités" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 2, name: "Avis à valider" })).toBeVisible();
  await expect(page.getByText(/Dernière lecture .* Prochaine vers/)).toBeVisible();
  const avis = page.getByRole("list", { name: "Avis à valider" }).getByRole("listitem");
  await expect(avis).toHaveCount(3);
  // Titre venu de l'exterieur : du texte, jamais du code.
  await expect(avis.first()).toContainText("<script>alert(1)</script>");
  const lien = avis.first().getByRole("link", { name: /Avis officiel/ });
  await expect(lien).toHaveAttribute("rel", "noopener noreferrer");

  await avis.first().getByRole("button", { name: /Écarter/ }).press("Enter");
  await expect(page.getByText("CERTFR-2026-ALE-999 écarté.", { exact: false })).toBeVisible();
  await expect(avis).toHaveCount(2);
  await expect(avis.first().getByRole("button", { name: /Créer le ticket/ }), "le focus reste dans la liste").toBeFocused();

  await page.getByLabel("Tout sélectionner").check();
  await page.getByRole("button", { name: "Écarter la sélection (2)" }).click();
  await expect(page.getByText("Aucun avis à valider.")).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: "Vulnérabilités" })).toBeFocused();

  await page.getByText("Avis écartés (3)").click();
  const ecartes = page.getByRole("list", { name: "Avis écartés" }).getByRole("listitem");
  await ecartes.first().getByRole("button", { name: /Rétablir/ }).click();
  await expect(avis).toHaveCount(1);

  await avis.first().getByRole("button", { name: /Créer le ticket/ }).click();
  await expect(page.getByText("suivi par le ticket TKT-2026-0001. Échéance le 05/01/2027.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Ouvrir le ticket" })).toHaveAttribute("href", "/tickets/1");
});

test("Source en échec : avis toujours utilisables, motif et numéros manqués, sans débordement à 360 px", async ({ page }) => {
  await simulerVeilleEnEchec(page);
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Voir la veille : Veille CERT-FR sans lecture" })).toBeVisible();
  await page.goto("/vulnerabilites");
  await expect(page.getByText("Le CERT-FR ne répond pas depuis 3 jours.")).toBeVisible();
  await expect(page.getByText("3 avis n'ont peut-être pas été lus", { exact: false })).toBeVisible();
  await expect(page.getByRole("list", { name: "Avis à valider" }).getByRole("listitem")).toHaveCount(3);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
});

test("Interrupteur : activable seulement avec l'import enregistré, coupé avec lui", async ({ page }) => {
  // La pile de test resout les hotes du CERT-FR vers sa boucle locale : la veille activee ne peut rien joindre.
  const reglages = page.waitForResponse((r) => r.url().endsWith("/api/parametres/tickets"));
  await page.goto("/parametres?onglet=tickets");
  await reglages;
  const interrupteur = page.getByRole("switch", { name: "Proposer les nouveaux avis" });
  const importer = page.getByLabel("Importer les avis CERT-FR");
  const enregistrer = page.locator("form").filter({ has: importer }).getByRole("button", { name: "Enregistrer" });
  await expect(interrupteur).toBeDisabled();

  await importer.check();
  await expect(interrupteur, "l'import coché mais non enregistré ne suffit pas").toBeDisabled();
  await enregistrer.click();
  await interrupteur.click();
  await expect(interrupteur).toHaveAttribute("aria-checked", "true");
  await page.goto("/vulnerabilites");
  await expect(page.getByRole("heading", { level: 1, name: "Vulnérabilités" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Ouvrir les réglages" })).toHaveCount(0);

  await page.goto("/parametres?onglet=tickets");
  await expect(interrupteur).toHaveAttribute("aria-checked", "true");

  const suivis = page.getByLabel("Mots à suivre, séparés par des virgules");
  await page.getByText("Produits suivis", { exact: true }).click();
  await suivis.fill("a");
  await enregistrer.click();
  await expect(page.getByText("Produits suivis : 50 mots au plus", { exact: false })).toBeVisible();
  await suivis.fill("produit demo a,  produit demo b ,");
  await enregistrer.click();
  await expect(suivis).toHaveValue("produit demo a, produit demo b");
  await page.reload();
  await expect(suivis, "la liste enregistrée s'affiche d'elle-même").toHaveValue("produit demo a, produit demo b");
  await suivis.fill("");
  await enregistrer.click();
  await expect(page.getByText("Réglages des correctifs enregistrés")).toBeVisible();

  await importer.uncheck();
  await enregistrer.click();
  await expect(interrupteur).toHaveAttribute("aria-checked", "false");
  await expect(interrupteur).toBeDisabled();
});

test("Ticket déjà fermé pour la référence : le message le dit, sans annoncer de suivi", async ({ page }) => {
  await simulerVeille(page, { ticketExistant: { statut: "ferme" } });
  await page.goto("/vulnerabilites");
  const avis = page.getByRole("list", { name: "Avis à valider" }).getByRole("listitem");
  await avis.first().getByRole("button", { name: /Créer le ticket/ }).click();
  await expect(page.getByText("porté par le ticket TKT-2026-0001, déjà fermé : aucun nouveau ticket n'est créé.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Ouvrir le ticket" })).toHaveAttribute("href", "/tickets/1");
});

test("Produits suivis : le nombre d'avis ignorés à la dernière lecture, à 360 px sans débordement", async ({ page }) => {
  await page.route(/\/api\/parametres\/tickets$/, async (route) => {
    const reglages = await (await route.fetch()).json();
    await route.fulfill({ json: { ...reglages, correctif_veille_mots: ["produit demo a"] } });
  });
  await page.route(/\/api\/correctifs\/avis\?/, (route) => route.fulfill({
    json: { veille: { active: true, intervalle_heures: 6, conservation_jours: 90, ignores: 1, erreur: null, derniere_lecture: null,
      non_lus: { nombre: 0, au_moins: false, references: [], url_liste: null } }, total: 0, lignes: [] } }));
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto("/parametres?onglet=tickets");
  await expect(page.getByText("1 avis ignoré à la dernière lecture.")).toBeVisible();
  await expect(page.getByText("Pris en compte à la prochaine lecture.")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("Durées de la veille : réduire la conservation demande confirmation avant d'enregistrer", async ({ page }) => {
  await page.goto("/parametres?onglet=tickets");
  // Les champs attendent la reponse du serveur avant de s'afficher.
  await page.waitForLoadState("networkidle");
  const conservation = page.getByLabel("Conservation des avis traités (jours)");
  await expect(conservation).toHaveValue("90");
  await expect(page.getByLabel("Intervalle entre deux lectures (heures)")).toHaveValue("6");
  await expect(page.getByLabel("Signaler sur l'accueil après (heures sans lecture)")).toHaveValue("48");
  const carte = page.locator("form").filter({ has: conservation });
  const enregistrer = carte.getByRole("button", { name: "Enregistrer" });
  const lu = async () => (await (await page.request.get("/api/parametres/tickets")).json()).correctif_veille_conservation_jours;

  await conservation.fill("30");
  await enregistrer.click();
  const dialogue = page.getByRole("alertdialog", { name: "Réduire la conservation des avis traités ?" });
  await expect(dialogue).toContainText("Les avis traités depuis plus de 30 jours seront effacés à la prochaine purge.");
  await dialogue.getByRole("button", { name: "Annuler" }).click();
  expect(await lu()).toBe(90);

  await enregistrer.click();
  await dialogue.getByRole("button", { name: "Réduire la conservation" }).click();
  await expect.poll(lu).toBe(30);
  await page.setViewportSize({ width: 1280, height: 1600 });
  await carte.screenshot({ path: `${process.env.KIKAN_E2E_SORTIE}/captures/veille-durees.png` });

  await conservation.fill("90");
  await enregistrer.click();
  await expect.poll(lu).toBe(90);
});

test("Durées de la veille : une page chargée avant n'annule pas la conservation réglée depuis une autre", async ({ page, context }) => {
  const ouvrir = async (onglet) => {
    await onglet.goto("/parametres?onglet=tickets");
    await onglet.waitForLoadState("networkidle");
    const conservation = onglet.getByLabel("Conservation des avis traités (jours)");
    const enregistrer = onglet.locator("form").filter({ has: conservation }).getByRole("button", { name: "Enregistrer" });
    return { conservation, enregistrer, intervalle: onglet.getByLabel("Intervalle entre deux lectures (heures)") };
  };
  const lus = async () => (await page.request.get("/api/parametres/tickets")).json();

  const ancienne = await ouvrir(page);
  const autre = await ouvrir(await context.newPage());
  await autre.conservation.fill("365");
  await autre.enregistrer.click();
  await expect.poll(async () => (await lus()).correctif_veille_conservation_jours).toBe(365);

  await ancienne.intervalle.fill("12");
  await ancienne.enregistrer.click();
  await expect.poll(async () => (await lus()).correctif_veille_intervalle_heures).toBe(12);
  expect((await lus()).correctif_veille_conservation_jours).toBe(365);
  await expect(ancienne.conservation).toHaveValue("365");

  await ancienne.intervalle.fill("6");
  await ancienne.conservation.fill("90");
  await ancienne.enregistrer.click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Réduire la conservation" }).click();
  await expect.poll(async () => (await lus()).correctif_veille_conservation_jours).toBe(90);
});
