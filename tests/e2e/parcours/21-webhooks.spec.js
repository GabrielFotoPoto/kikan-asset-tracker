/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (MiniMax AI).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

// Parametrage > Jetons et assistant > Evenements sortants (lot P16b) : ecran en lecture seule, etats de l'envoi et
// envoi d'un evenement de test apres confirmation. Les reponses du serveur sont simulees (aucun destinataire reel,
// nom d'hote d'exemple) : ce parcours verifie l'affichage et le deroulement du clic, pas la reception par un outil.
import { expect, test } from "@playwright/test";
import { simulerWebhooks } from "../accessibilite/simulations.js";

const ADRESSE = "/parametres?onglet=evenements-sortants";
const carte = (page, nom) => page.getByRole("region", { name: nom });
const boutonTest = (page) => carte(page, "Essayer").getByRole("button", { name: "Envoyer un événement de test" });
const envoyer = async (page) => {
  await boutonTest(page).click();
  await page.getByRole("dialog", { name: "Envoyer un événement de test ?" }).getByRole("button", { name: "Envoyer le test" }).click();
};

test("état normal : lecture seule, nom d'hôte seul, envoi de test après confirmation", async ({ page }) => {
  await simulerWebhooks("normal")(page);
  await page.goto(ADRESSE);
  await expect(page.getByRole("heading", { level: 2, name: "Événements sortants" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: /Sections du paramétrage/ }).getByRole("link", { name: "Événements sortants" })).toBeVisible();

  const etat = carte(page, "État");
  await expect(etat.getByText("Normal", { exact: true })).toBeVisible();
  await expect(etat.getByText("n8n.exemple.local", { exact: true })).toBeVisible();
  await expect(etat.getByText("Défini", { exact: true })).toBeVisible();
  await expect(etat.getByText("Remise signée, Restitution signée, Départ déclaré, Départ clôturé")).toBeVisible();
  // Jamais l'adresse complete, son chemin ni le secret.
  await expect(page.locator(".k-cartes-parametres")).not.toContainText("https://");
  await expect(page.locator(".k-cartes-parametres")).not.toContainText("/chemin");
  // Aucun champ de saisie : l'ecran ne modifie rien.
  await expect(page.locator(".k-cartes-parametres input, .k-cartes-parametres textarea, .k-cartes-parametres select")).toHaveCount(0);

  await expect(boutonTest(page)).toBeEnabled();
  await envoyer(page);
  await expect(carte(page, "Essayer").getByRole("status")).toHaveText("Reçu (code 200, 123 ms)");
});

test("un second test dans la minute est refusé, sans détail technique", async ({ page }) => {
  await simulerWebhooks("test429")(page);
  await page.goto(ADRESSE);
  await envoyer(page);
  await expect(carte(page, "Essayer").getByRole("status")).toHaveText("Un test par minute au plus");
});

test("état en échec : dernier échec, motif et phrase d'avertissement", async ({ page }) => {
  await simulerWebhooks("en_echec")(page);
  await page.goto(ADRESSE);
  const etat = carte(page, "État");
  await expect(etat.getByText("En échec", { exact: true })).toBeVisible();
  await expect(etat.getByText(/délai dépassé/)).toBeVisible();
  await expect(etat.getByRole("status")).toContainText("abandonnés");
  await expect(boutonTest(page)).toBeEnabled();
});

test("envoi désactivé : bouton de test grisé", async ({ page }) => {
  await simulerWebhooks("desactive")(page);
  await page.goto(ADRESSE);
  await expect(carte(page, "État").getByText("Désactivé", { exact: true })).toBeVisible();
  await expect(boutonTest(page)).toBeDisabled();
});

test("configuration refusée : motif affiché, bouton de test grisé", async ({ page }) => {
  await simulerWebhooks("configuration_refusee")(page);
  await page.goto(ADRESSE);
  await expect(carte(page, "État").getByText("Configuration refusée", { exact: true })).toBeVisible();
  await expect(carte(page, "Comment le régler").getByText("Motif : Secret absent")).toBeVisible();
  await expect(boutonTest(page)).toBeDisabled();
});

test("lecture en échec : message sans détail technique", async ({ page }) => {
  await simulerWebhooks("erreur")(page);
  await page.goto(ADRESSE);
  const alerte = page.locator(".k-cartes-parametres").getByRole("alert");
  await expect(alerte).toContainText("indisponible");
  await expect(alerte).not.toContainText("erreur interne");
});
