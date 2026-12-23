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

// Parametrage > Postes, puis fiche salarie qui utilise ce poste (donnees fictives, suffixe propre au passage).
import { expect, test } from "@playwright/test";
import { PASSAGE, apiGet, apiPost } from "../lib/session.js";

const POSTE = `Technicien essai ${PASSAGE}`;
const NOM = `Essai${PASSAGE}`;

test.describe.configure({ mode: "serial" });

test("Parametrage > Postes : ajouter un poste", async ({ page }) => {
  await page.goto("/parametres");
  await expect(page.getByRole("heading", { name: "Paramétrage" })).toBeVisible();
  await page.getByRole("navigation", { name: "Sections du paramétrage" }).getByRole("link", { name: "Postes", exact: true }).click();  // reglages : sections en liens (charte, lot 5)

  const ajout = page.locator("form").filter({ has: page.getByPlaceholder("Ex. Agent de silo") });
  await ajout.getByLabel("Libellé").fill(POSTE);
  await expect(ajout.getByLabel("Code (proposé")).not.toHaveValue("");  // code propose a partir du libelle
  await ajout.getByRole("button", { name: "Ajouter" }).click();

  await expect(page.getByRole("row").filter({ hasText: POSTE })).toBeVisible();
  const postes = await apiGet(page.request, "/parametres/postes");
  expect(postes.some((p) => p.libelle === POSTE && p.actif)).toBeTruthy();
});

test("Utilisateurs : creer un salarie avec ce poste puis le retrouver", async ({ page }) => {
  await page.goto("/utilisateurs");
  await expect(page.getByRole("heading", { name: "Utilisateurs" })).toBeVisible();
  await page.getByRole("button", { name: "Ajouter un salarié…" }).click();  // fiche dans une feuille (charte, lot 5)
  const fiche = page.getByRole("dialog", { name: "Ajouter un salarié" });
  await fiche.getByLabel("Matricule").fill(`E2E-${PASSAGE}`);
  await fiche.getByLabel("Nom", { exact: true }).fill(NOM);
  await fiche.getByLabel("Prénom").fill("Camille");
  await fiche.getByLabel("E-mail").fill(`camille.${PASSAGE.toLowerCase()}@exemple.test`);
  await fiche.getByLabel("Poste", { exact: true }).selectOption({ label: POSTE });
  await fiche.getByRole("button", { name: "Ajouter", exact: true }).click();
  await expect(fiche).toBeHidden();

  const adresses = [];
  page.on("request", (r) => adresses.push(r.url()));
  await page.getByRole("searchbox", { name: "Rechercher un salarié" }).fill(NOM);
  const ligne = page.getByRole("row").filter({ hasText: NOM });
  await expect(ligne).toHaveCount(1);
  await expect(ligne).toContainText("Camille");
  // RGPD : la recherche se fait dans le navigateur, le nom cherche ne passe dans aucune adresse (journaux d'acces).
  expect(adresses.filter((a) => decodeURIComponent(a).includes(NOM)), "nom cherche absent des adresses appelees").toEqual([]);

  const salaries = await apiGet(page.request, "/users");
  const cree = salaries.find((u) => u.nom === NOM);
  expect(cree, "salarie cree visible par l'API").toBeTruthy();
  expect(cree.code_poste).toBeTruthy();
});

test("Demande de poste : le demandeur annule sa demande en attente, apres confirmation", async ({ page }) => {
  const libelle = `Poste annulable ${PASSAGE}`;
  await page.goto("/utilisateurs");
  await page.getByRole("button", { name: "Ajouter un salarié…" }).click();  // le lien de demande est dans la fiche
  await page.getByRole("button", { name: "Demander un nouveau poste" }).click();
  const fenetre = page.getByRole("dialog", { name: "Demander un nouveau poste" });
  await fenetre.getByLabel("Libellé proposé").fill(libelle);
  await fenetre.getByRole("button", { name: "Envoyer la demande" }).click();
  const ligne = fenetre.getByRole("row").filter({ hasText: libelle });
  await expect(ligne).toContainText("en attente");

  await ligne.getByRole("button", { name: `Annuler ma demande : ${libelle}` }).click();
  const confirmation = page.getByRole("alertdialog", { name: "Annuler cette demande ?" });
  await confirmation.getByRole("button", { name: "Oui, annuler ma demande" }).click();
  await expect(ligne).toContainText("annulée");
  await expect(ligne.getByRole("button", { name: /Annuler ma demande/ })).toHaveCount(0);
  const miennes = await apiGet(page.request, "/postes/demandes/miennes");
  expect(miennes.find((d) => d.libelle_propose === libelle)?.statut, "annulee cote serveur").toBe("annulee");
});

test("Ecritures simultanees : le 409 affiche son message et garde la saisie", async ({ page }) => {
  // Le serveur est simule : l'interblocage reel est couvert par tests/interblocage_409_check.py.
  const message = "Une autre modification était en cours, réessayez";
  await page.route("**/api/users", (route) => (route.request().method() === "POST"
    ? route.fulfill({ status: 409, json: { detail: message, code: "modification_concurrente" } })
    : route.continue()));
  await page.goto("/utilisateurs");
  await page.getByRole("button", { name: "Ajouter un salarié…" }).click();
  const fiche = page.getByRole("dialog", { name: "Ajouter un salarié" });
  await fiche.getByLabel("Nom", { exact: true }).fill("ZZConflit");
  await fiche.getByLabel("Prénom").fill("Camille");
  await fiche.getByRole("button", { name: "Ajouter", exact: true }).click();

  await expect(fiche.getByText(message)).toBeVisible();
  await expect(fiche.getByLabel("Nom", { exact: true })).toHaveValue("ZZConflit");
  await expect(fiche.getByLabel("Prénom")).toHaveValue("Camille");
});

test("Comptes du portail en lot : le conflit est explique et reste coche, les autres ignores gardent leur texte", async ({ page }) => {
  // Le serveur est simule : l'interblocage reel est couvert par tests/interblocage_409_check.py.
  const raison = "Une autre modification était en cours, réessayez";
  await page.route("**/api/users/comptes-demandeurs-lot", (route) => {
    const [conflit, existant] = route.request().postDataJSON().ids;
    return route.fulfill({ status: 201, json: { crees: [], ignores: [
      { user_id: conflit, raison, code: "modification_concurrente" },
      { user_id: existant, raison: "Ce salarié possède déjà un compte" },
    ] } });
  });
  const nom = `Lot${PASSAGE}`;
  for (const prenom of ["Alix", "Sacha"]) {
    await apiPost(page.request, "/users", { matricule: `E2E-${prenom}-${PASSAGE}`, nom, prenom, statut: "actif" });
  }
  await page.goto("/utilisateurs");
  await page.getByRole("searchbox", { name: "Rechercher un salarié" }).fill(nom);
  const cases = page.getByRole("row").filter({ hasText: nom }).getByRole("checkbox");
  await cases.nth(0).check();
  await cases.nth(1).check();
  await page.getByRole("button", { name: "Créer les comptes portail" }).click();

  const fenetre = page.getByRole("dialog", { name: /Comptes portail créés/ });
  await expect(fenetre.getByText(`1 salarié non traité : ${raison}. Il reste coché : relancez la création des comptes.`)).toBeVisible();
  await expect(fenetre.getByText("1 salarié ignoré : compte déjà existant ou salarié non actif.")).toBeVisible();
  await fenetre.getByRole("button", { name: "J'ai noté les mots de passe" }).click();
  await expect(cases.nth(0)).toBeChecked();
  await expect(cases.nth(1)).not.toBeChecked();
});
