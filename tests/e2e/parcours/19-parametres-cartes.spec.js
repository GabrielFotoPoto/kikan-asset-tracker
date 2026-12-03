/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Mistral, Mistral AI).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

// Parametrage en cartes (charte Clarte, lot E1, PR 2) : les quatre cartes d'E-mails partagent un seul reglage cote
// serveur. Enregistrer une carte n'envoie que ses cles (les brouillons des autres ne partent pas) et ne les efface pas ;
// Annuler une carte rend ses seules cles. Quitter une section ou un theme dont une carte est modifiee demande
// confirmation, et refuser la confirmation garde le brouillon. La garde couvre aussi les sorties du navigateur
// lui-meme : rechargement (F5, demande du navigateur) et bouton precedent (confirmation de la page). Donnees fictives.
import { expect, test } from "@playwright/test";
import { apiGet } from "../lib/session.js";

test.describe.configure({ mode: "serial" });

const smtp = (page) => page.getByRole("region", { name: "Serveur de messagerie (SMTP)" });
const envoi = (page) => page.getByRole("region", { name: "Envoi" });
const rapport = (page) => page.getByRole("region", { name: "Rapport mensuel" });
const ENREGISTRE = "Enregistré";
const MODIFIE = "Modifications non enregistrées";

test("E-mails : enregistrer une carte n'envoie ni n'efface les brouillons des autres", async ({ page, request }) => {
  const avant = await apiGet(request, "/mail/config");
  await page.goto("/parametres?onglet=mail");

  // Deux cartes en brouillon : le port du serveur et l'envoi active.
  await smtp(page).getByLabel("Port", { exact: true }).fill("2525");
  await envoi(page).getByRole("checkbox", { name: "Activer l'envoi d'e-mails" }).check();
  await expect(envoi(page).getByText(MODIFIE, { exact: true })).toBeVisible();

  await smtp(page).getByRole("button", { name: "Enregistrer" }).click();
  await expect(smtp(page).getByText(ENREGISTRE, { exact: true })).toBeVisible();

  // Le brouillon de la carte Envoi n'est ni parti avec l'enregistrement, ni efface apres coup.
  await expect(envoi(page).getByText(MODIFIE, { exact: true })).toBeVisible();
  const apres = await apiGet(request, "/mail/config");
  expect(apres.config.port).toBe(2525);
  expect(apres.config.actif, "enregistrer SMTP n'active pas l'envoi").toBe(avant.config.actif);

  // Annuler une carte rend ses seules cles : le brouillon de la carte Envoi reste.
  await rapport(page).getByLabel("Rapport mensuel : jour d'envoi").fill("12");
  await expect(rapport(page).getByText(MODIFIE, { exact: true })).toBeVisible();
  await rapport(page).getByRole("button", { name: "Annuler" }).click();
  await expect(rapport(page).getByText(ENREGISTRE, { exact: true })).toBeVisible();
  await expect(envoi(page).getByText(MODIFIE, { exact: true })).toBeVisible();

  // Remise en etat du port pour les autres tests.
  await smtp(page).getByLabel("Port", { exact: true }).fill(String(avant.config.port));
  await smtp(page).getByRole("button", { name: "Enregistrer" }).click();
  await expect(smtp(page).getByText(ENREGISTRE, { exact: true })).toBeVisible();
});

test("Quitter une section dont une carte est modifiee demande confirmation et garde le brouillon si l'on refuse", async ({ page }) => {
  await page.goto("/parametres?onglet=mail");
  await smtp(page).getByLabel("Port", { exact: true }).fill("2526");
  await expect(smtp(page).getByText(MODIFIE, { exact: true })).toBeVisible();

  const confirmation = page.getByRole("dialog", { name: "Modifications non enregistrées" });
  const sections = page.getByRole("navigation", { name: "Sections du paramétrage" });

  await sections.getByRole("link", { name: "Tickets", exact: true }).click();
  await expect(confirmation).toBeVisible();
  await expect(confirmation).toContainText("Quitter sans enregistrer ?");
  await confirmation.getByRole("button", { name: "Annuler" }).click();
  await expect(confirmation).toBeHidden();
  // Toujours sur E-mails, brouillon conserve : rien n'a ete perdu en silence.
  await expect(smtp(page).getByLabel("Port", { exact: true })).toHaveValue("2526");
  await expect(smtp(page).getByText(MODIFIE, { exact: true })).toBeVisible();

  // Un changement de theme passe par la meme garde ; Quitter abandonne le brouillon et ouvre le theme demande.
  await page.getByRole("tab", { name: "Référentiels métier" }).click();
  await expect(confirmation).toBeVisible();
  await confirmation.getByRole("button", { name: "Quitter" }).click();
  await expect(page.getByRole("heading", { level: 2, name: "Types d'actifs" })).toBeVisible();
  await expect(page).toHaveURL(/theme=referentiels/);
});

// Une vraie entree precedente dans l'historique (l'ecran d'avant le parametrage), pour tester le bouton retour.
async function arriverDepuisLeTableauDeBord(page) {
  await page.goto("/");
  await page.goto("/parametres?onglet=mail");
  await expect(page.getByRole("heading", { level: 2, name: "E-mails" })).toBeVisible();
}

test("F5 : le navigateur demande confirmation du rechargement quand une carte est modifiee, jamais sinon", async ({ page }) => {
  await page.goto("/parametres?onglet=mail");
  const port = smtp(page).getByLabel("Port", { exact: true });
  await expect(smtp(page).getByText(ENREGISTRE, { exact: true })).toBeVisible();
  const valeurEnregistree = await port.inputValue();

  // Sans modification : rechargement direct, aucune demande du navigateur.
  const demandes = [];
  page.on("dialog", (d) => demandes.push(d.type()));
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: "Paramétrage" })).toBeVisible();
  expect(demandes, "aucune demande du navigateur sans modification").toEqual([]);

  // Avec modification : le navigateur demande (beforeunload, texte non personnalisable).
  await port.fill("2527");
  await expect(smtp(page).getByText(MODIFIE, { exact: true })).toBeVisible();

  // Refuser : le rechargement est annule, la saisie reste sur place. Rechargement lance depuis la page meme, sans
  // attendre son retour : la demande du navigateur bloque le rendu, l'evaluation ne revient qu'une fois fermee.
  const demandeRefusee = page.waitForEvent("dialog");
  page.evaluate(() => window.location.reload()).catch(() => null);
  const refus = await demandeRefusee;
  expect(refus.type()).toBe("beforeunload");
  await refus.dismiss();
  await expect(port).toHaveValue("2527", "la page n'a pas recharge : brouillon garde");
  await expect(smtp(page).getByText(MODIFIE, { exact: true })).toBeVisible();

  // Accepter : la page se recharge et le brouillon est perdu.
  const demandeAcceptee = page.waitForEvent("dialog");
  const rechargementAccepte = page.reload().catch(() => null);
  const acceptation = await demandeAcceptee;
  expect(acceptation.type()).toBe("beforeunload");
  await acceptation.accept();
  await rechargementAccepte;
  await expect(page.getByRole("heading", { level: 1, name: "Paramétrage" })).toBeVisible();
  await expect(port).toHaveValue(valeurEnregistree, "brouillon perdu au rechargement accepte");
});

test("Retour du navigateur : confirmation, Annuler garde la saisie sur place, Quitter revient a l'ecran d'avant", async ({ page }) => {
  await arriverDepuisLeTableauDeBord(page);
  const port = smtp(page).getByLabel("Port", { exact: true });
  await port.fill("2527");
  await expect(smtp(page).getByText(MODIFIE, { exact: true })).toBeVisible();
  const confirmation = page.getByRole("dialog", { name: "Modifications non enregistrées" });

  // Le bouton precedent declenche la meme confirmation que les clics internes.
  await page.goBack();
  await expect(confirmation).toBeVisible();
  await expect(confirmation).toContainText("Quitter sans enregistrer ?");

  // Annuler : la page ne bouge pas et le brouillon est conserve.
  await confirmation.getByRole("button", { name: "Annuler" }).click();
  await expect(confirmation).toBeHidden();
  await expect(page.getByRole("heading", { level: 2, name: "E-mails" })).toBeVisible();
  await expect(port).toHaveValue("2527");
  await expect(smtp(page).getByText(MODIFIE, { exact: true })).toBeVisible();

  // Quitter : retour a l'ecran d'avant le parametrage, brouillon abandonne, sans que le navigateur repose sa question.
  await page.goBack();
  await expect(confirmation).toBeVisible();
  await confirmation.getByRole("button", { name: "Quitter" }).click();
  await expect(page).toHaveURL("/");

  // Apres une sortie confirmee, la confirmation disparue ne se reouvre pas (aucune boucle de retour).
  await expect(confirmation).toBeHidden();
});

test("Retour du navigateur sans modification : retour direct, aucune confirmation", async ({ page }) => {
  await arriverDepuisLeTableauDeBord(page);
  const confirmation = page.getByRole("dialog", { name: "Modifications non enregistrées" });
  await page.goBack();
  await expect(page).toHaveURL("/");
  await expect(confirmation).toBeHidden();
});
