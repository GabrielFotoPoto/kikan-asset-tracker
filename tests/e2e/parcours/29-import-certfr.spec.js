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

// L'import reste desactive sur la pile de test : aucun appel ne sort vers le CERT-FR.
const REFERENCE = "CERTFR-2026-AVI-0001";

const ouvrirImport = async (page) => {
  await page.goto("/tickets");
  await expect(page.getByRole("button", { name: "Importer un avis CERT-FR" })).toHaveCount(0);
  await page.goto("/vulnerabilites");
  await page.getByRole("button", { name: "Importer un avis CERT-FR" }).click();
  return page.getByRole("dialog", { name: "Ticket de correctif depuis un avis" });
};

test("Import CERT-FR désactivé : saisie refusée sans appel, ticket créé avec le lien, exploitation active proposée Critique", async ({ page }) => {
  const feuille = await ouvrirImport(page);
  const saisie = feuille.getByLabel("Référence ou lien CERT-FR");
  await saisie.fill("https://autre.exemple.test/avis/CERTFR-2026-AVI-0001/");
  await saisie.press("Enter");
  await expect(feuille.getByRole("alert")).toContainText("Aucun appel effectué.");

  await saisie.fill(REFERENCE);
  await saisie.press("Enter");
  await expect(feuille.getByText("L'import des avis est désactivé")).toBeVisible();
  await feuille.getByRole("button", { name: "Créer le ticket" }).click();

  const avis = page.getByRole("region", { name: "Avis importé" });
  await expect(avis.getByText(`Avis ${REFERENCE} non importé`)).toBeVisible();
  await expect(avis.getByRole("button")).toHaveCount(0);

  const fiche = page.getByRole("region", { name: "Fiche du correctif" });
  await fiche.getByRole("group", { name: "Exploitation" }).getByRole("button", { name: "Active" }).click();
  await expect(fiche.getByText(/Importance proposée : Critique \(exploitation active\)/)).toBeVisible();
  await expect(fiche.getByText("appliquer un contournement immédiat")).toBeVisible();
  await expect(fiche.getByRole("group", { name: "Importance" }).getByRole("button", { name: "Non renseignée" })).toHaveAttribute("aria-pressed", "true");
  await fiche.getByRole("button", { name: "Enregistrer la fiche" }).click();
  await expect(page.getByText("Exploitation active", { exact: true })).toBeVisible();
  await expect(fiche.getByRole("group", { name: "Importance" }).getByRole("button", { name: "Non renseignée" })).toHaveAttribute("aria-pressed", "true");
});

test("Aperçu d'un avis : contenu distant en texte, lien non https non cliquable, champ absent signalé", async ({ page }) => {
  await page.route("**/api/correctifs/apercu", (route) => route.fulfill({
    json: {
      reference: REFERENCE, type: "avis", lien: `https://cert.cyber.gouv.fr/avis/${REFERENCE}/`, import_actif: true, erreur: null,
      avis: {
        titre: "Avis fictif <b>gras</b>", resume: "<img src=x onerror=alert(1)>", date_publication: "2026-12-17", date_revision: "2026-12-18",
        date_cloture: null, cves: ["CVE-2026-99001"], produits: [], risques: ["Risque fictif"],
        liens: [{ titre: "Lien non chiffré", url: "http://editeur.exemple.test/a", cliquable: false }],
        avis_editeurs: [], revisions: [], champs_manquants: ["produits", "avis_editeurs"],
        url_source: `https://cert.cyber.gouv.fr/avis/${REFERENCE}/`,
      },
    },
  }));
  const feuille = await ouvrirImport(page);
  await feuille.getByLabel("Référence ou lien CERT-FR").fill(REFERENCE);
  await feuille.getByRole("button", { name: "Voir l'aperçu" }).click();
  await expect(feuille.getByText("Avis fictif <b>gras</b>")).toBeVisible();
  await expect(feuille.getByText("<img src=x onerror=alert(1)>")).toBeVisible();
  await expect(feuille.locator("img")).toHaveCount(0);
  await expect(feuille.getByRole("link", { name: /CVE-2026-99001/ })).toHaveAttribute("href", "https://www.cve.org/CVERecord?id=CVE-2026-99001");
  await expect(feuille.getByText("Non fourni par l'avis").first()).toBeVisible();
  await feuille.getByText("Liens (1)").click();
  await expect(feuille.getByText("Lien non chiffré (http://editeur.exemple.test/a)")).toBeVisible();
  await expect(feuille.getByRole("link", { name: /Lien non chiffré/ })).toHaveCount(0);
});

test("Réglage de l'adresse du CERT-FR : une nouvelle adresse se teste avant l'enregistrement", async ({ page }) => {
  // Garde : seule une adresse refusee avant tout appel atteint le serveur.
  await page.route("**/api/correctifs/certfr/tester", (route) => (
    route.request().postDataJSON().hote === "127.0.0.1" ? route.continue() : route.abort()));
  // La saisie attend les reglages du serveur, qui sinon l'ecraseraient a leur arrivee.
  const reglages = page.waitForResponse((r) => r.url().endsWith("/api/parametres/tickets"));
  await page.goto("/parametres?onglet=tickets");
  await reglages;
  await expect(page.getByLabel(/Alerte avant/)).toBeVisible();
  const adresse = page.getByLabel("Adresse du CERT-FR");
  await expect(adresse).toHaveValue("cert.cyber.gouv.fr");
  await expect(page.getByLabel("Importer les avis CERT-FR")).not.toBeChecked();

  await adresse.fill("127.0.0.1");
  await page.getByRole("button", { name: "Tester", exact: true }).click();
  await expect(page.getByText(/Adresse du CERT-FR invalide/).first()).toBeVisible();

  await adresse.fill("certfr.exemple.test");
  await page.locator("form").filter({ has: adresse }).getByRole("button", { name: "Enregistrer" }).click();
  await expect(page.getByText("Testez la nouvelle adresse du CERT-FR avant de l'enregistrer.").first()).toBeVisible();

  await page.getByRole("button", { name: "Rétablir l'adresse par défaut" }).click();
  await expect(adresse).toHaveValue("cert.cyber.gouv.fr");
});

test("Sans droit d'import : aucun bouton sur Vulnérabilités ni sur Tickets", async ({ page }) => {
  await page.route("**/api/auth/me", (route) => route.fulfill({ json: { id: 99, username: "lecture.test", role: "lecture", langue: "fr", must_change_password: false } }));
  await page.route("**/api/correctifs/avis*", (route) => route.fulfill({ status: 404, json: { detail: "Introuvable" } }));
  await page.goto("/vulnerabilites");
  await expect(page.getByRole("button", { name: "Importer un avis CERT-FR" })).toHaveCount(0);
  await page.goto("/tickets");
  await expect(page.getByRole("button", { name: "Importer un avis CERT-FR" })).toHaveCount(0);
});

test("Avis en erreur 503 avec nature de correctif active : le bouton reste disponible sur Vulnérabilités", async ({ page }) => {
  await page.route("**/api/correctifs/avis*", (route) => route.fulfill({ status: 503, json: { detail: "Service indisponible" } }));
  await page.goto("/vulnerabilites");
  const bouton = page.getByRole("button", { name: "Importer un avis CERT-FR" });
  await expect(bouton).toBeVisible();
  await bouton.click();
  await expect(page.getByRole("dialog", { name: "Ticket de correctif depuis un avis" })).toBeVisible();
});
