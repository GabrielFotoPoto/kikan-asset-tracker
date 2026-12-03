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


// Modification d'un salarie par un compte RH (RGPD, minimisation de GET /users) : la liste ne porte ni e-mail ni acronyme,
// le formulaire se remplit depuis la fiche complete et l'enregistrement les conserve. Pendant la lecture de la fiche, l'envoi
// est impossible ; une lecture abandonnee puis remplacee est ignoree ; un echec de lecture referme la feuille. Donnees fictives.
import { randomBytes } from "node:crypto";
import { expect, test } from "@playwright/test";
import { PASSAGE, apiGet, apiPost, seConnecter } from "../lib/session.js";

const NOM = `EssaiModif${PASSAGE}`;

async function preparer(request) {
  const ea = await apiPost(request, "/entites", { code: `E2E-MR-${PASSAGE}`, nom: `Entite essai modif ${PASSAGE}` });
  const salarie = (cle, acronyme) => apiPost(request, "/users", {
    matricule: `E2E-MR${cle}-${PASSAGE}`, nom: `${NOM}${cle}`, prenom: "Camille", entite_id: ea.id, statut: "actif",
    email: `camille.modif${cle.toLowerCase()}.${PASSAGE.toLowerCase()}@exemple.test`, acronyme, date_arrivee: "2030-01-15",
  });
  const u1 = await salarie("A", "CMA");
  const u2 = await salarie("B", "CMB");
  const rh = { username: `rh.modif.${PASSAGE.toLowerCase()}`, password: `Rh-${randomBytes(12).toString("hex")}-Aa1` };
  await apiPost(request, "/auth/accounts", { ...rh, role: "rh", portee_globale: false, entites: [ea.id], nom_affiche: "RH essai modif" });
  return { u1, u2, rh };
}

test("compte RH : modifier un salarie conserve l'e-mail et l'acronyme absents de la liste", async ({ page, browser }) => {
  const { u1, u2, rh } = await preparer(page.request);
  const { baseURL } = test.info().project.use;
  const contexte = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
  try {
    const vue = await contexte.newPage();
    await seConnecter(vue, rh);
    await expect(vue.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
    await vue.goto("/utilisateurs");
    await expect(vue.getByRole("heading", { name: "Utilisateurs" })).toBeVisible();
    await vue.getByRole("searchbox", { name: "Rechercher un salarié" }).fill(NOM);
    const ligne = (u) => vue.getByRole("row").filter({ hasText: u.nom });
    await expect(ligne(u1)).toBeVisible();
    await expect(ligne(u2)).toBeVisible();
    const feuille = (u) => vue.getByRole("dialog", { name: `Modifier la fiche de Camille ${u.nom}` });
    const ouvrir = async (u) => {
      await ligne(u).click();  // fiche 360° du salarie, puis son action principale « Modifier la fiche » (rh, actif)
      await vue.getByRole("button", { name: "Modifier la fiche" }).click();
    };
    // Reponse de GET /users/{id} retenue jusqu'a liberation : la lecture de la fiche reste en cours.
    const retenir = async (u) => {
      let liberer;
      const attente = new Promise((r) => { liberer = r; });
      await vue.route(`**/api/users/${u.id}`, async (route) => {
        if (route.request().method() === "GET") await attente;
        await route.continue();
      });
      return liberer;
    };

    // La liste recue par le navigateur ne porte ni e-mail ni acronyme ; l'inspecteur n'affiche pas de faux tiret.
    const liste = await (await vue.request.get("/api/users", { headers: { "X-Kikan-Request": "1" } })).json();
    const vu = liste.find((u) => u.id === u1.id);
    expect(vu && !("email" in vu) && !("acronyme" in vu), "liste rh sans e-mail ni acronyme").toBeTruthy();

    // Lecture de la fiche en cours : etat de chargement annonce, aucun bouton d'envoi.
    const liberer = await retenir(u1);
    await ouvrir(u1);
    await expect(feuille(u1).getByRole("status", { name: "Chargement de la fiche" })).toBeVisible();
    await expect(feuille(u1).getByRole("button", { name: "Enregistrer" })).toHaveCount(0);
    liberer();
    await expect(feuille(u1).getByLabel("E-mail")).toHaveValue(u1.email);
    await vue.unroute(`**/api/users/${u1.id}`);

    // Modification puis enregistrement : l'e-mail et l'acronyme sont conserves en base.
    await feuille(u1).getByLabel("Date d'arrivée").fill("2030-02-01");
    await feuille(u1).getByRole("button", { name: "Enregistrer" }).click();
    await expect(feuille(u1)).toBeHidden();
    await expect(vue.getByText(`Fiche de Camille ${u1.nom} modifiée.`)).toBeVisible();
    const relu = await apiGet(page.request, `/users/${u1.id}`);
    expect(relu.date_arrivee).toBe("2030-02-01");
    expect(relu.email, "e-mail conserve").toBe(u1.email);
    expect(relu.acronyme, "acronyme conserve").toBe("CMA");

    // Lecture abandonnee (Annuler) puis autre salarie : la fiche perimee, arrivee ensuite, est ignoree.
    const libererLent = await retenir(u1);
    await ouvrir(u1);
    await feuille(u1).getByRole("button", { name: "Annuler" }).click();
    await expect(feuille(u1)).toBeHidden();
    await ouvrir(u2);
    await expect(feuille(u2).getByLabel("E-mail")).toHaveValue(u2.email);
    const reponseLente = vue.waitForResponse((r) => r.url().endsWith(`/api/users/${u1.id}`));
    libererLent();
    await reponseLente;
    await expect(feuille(u2).getByLabel("E-mail")).toHaveValue(u2.email);
    await expect(feuille(u1)).toHaveCount(0);
    await feuille(u2).getByRole("button", { name: "Annuler" }).click();
    await vue.unroute(`**/api/users/${u1.id}`);

    // Echec de lecture : la feuille se referme au lieu de rester ouverte sur un formulaire.
    await vue.route(`**/api/users/${u1.id}`, (route) => (route.request().method() === "GET"
      ? route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ detail: "Salarié introuvable" }) })
      : route.continue()));
    await ouvrir(u1);
    await expect(vue.getByText("Salarié introuvable")).toBeVisible();
    await expect(vue.getByRole("dialog")).toHaveCount(0);
  } finally {
    await contexte.close();
  }
});
