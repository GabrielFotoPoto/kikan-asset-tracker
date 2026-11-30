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


// Besoins : un compte RH limite a une entite ajoute, corrige et annule les besoins d'un arrivant de son perimetre, depuis sa fiche
// d'arrivee ; il ne voit ni ne touche les besoins d'une autre entite, ni ceux deja pris en charge par l'informatique. Donnees fictives.
import { randomBytes } from "node:crypto";
import { expect, test } from "@playwright/test";
import { PASSAGE, apiGet, apiPost, seConnecter } from "../lib/session.js";

const ENTETES = { "X-Kikan-Request": "1" };
const CAT = `Portable essai ${PASSAGE}`;
const CAT2 = `Ecran essai ${PASSAGE}`;

async function preparer(request) {
  const ea = await apiPost(request, "/entites", { code: `E2E-BA-${PASSAGE}`, nom: `Entite essai A ${PASSAGE}` });
  const eb = await apiPost(request, "/entites", { code: `E2E-BB-${PASSAGE}`, nom: `Entite essai B ${PASSAGE}` });
  for (const nom of [CAT, CAT2]) await apiPost(request, "/parametres/categories-besoin", { nom });
  const salarie = (cle, entite) => apiPost(request, "/users", {
    matricule: `E2E-BR${cle}-${PASSAGE}`, nom: `Essai${cle}${PASSAGE}`, prenom: "Dominique", entite_id: entite.id,
    statut: "prevu", date_arrivee: "2030-01-15",
  });
  const ua = await salarie("A", ea);
  const ub = await salarie("B", eb);
  const besoinB = await apiPost(request, "/besoins", { user_id: ub.id, type: CAT });
  const rh = { username: `rh.besoins.${PASSAGE.toLowerCase()}`, password: `Rh-${randomBytes(12).toString("hex")}-Aa1` };
  await apiPost(request, "/auth/accounts", { ...rh, role: "rh", portee_globale: false, entites: [ea.id], nom_affiche: "RH essai besoins" });
  return { ua, ub, besoinB, rh };
}

test("compte RH : ajouter, corriger et annuler les besoins d'un arrivant de son perimetre", async ({ page, browser }) => {
  const { ua, ub, besoinB, rh } = await preparer(page.request);
  const { baseURL } = test.info().project.use;
  const contexte = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
  try {
    const vue = await contexte.newPage();
    await seConnecter(vue, rh);
    await expect(vue.getByRole("heading", { name: "Tableau de bord" })).toBeVisible();
    await expect(vue.getByRole("link", { name: "Besoins", exact: true })).toBeVisible();

    // Depuis la fiche d'arrivee, vers la page Besoins filtree sur l'arrivant.
    await vue.goto(`/arrivee/${ua.id}`);
    await expect(vue.getByRole("heading", { name: `Arrivée de Dominique ${ua.nom}` })).toBeVisible();
    await vue.getByRole("link", { name: "Ajouter ou corriger les besoins" }).click();
    await expect(vue).toHaveURL(new RegExp(`/besoins\\?user=${ua.id}$`));
    await expect(vue.getByRole("heading", { name: "Déclarer un besoin" })).toBeVisible();

    // Ajout de deux besoins.
    for (const type of [CAT, CAT2]) {
      await vue.getByLabel("Type de matériel").selectOption({ label: type });
      await vue.getByRole("button", { name: "Ajouter le besoin" }).click();
      await expect(vue.getByRole("row").filter({ hasText: type })).toBeVisible();
    }

    // Correction : quantite 2.
    const ligne = vue.getByRole("row").filter({ hasText: CAT });
    await ligne.getByRole("button", { name: "Modifier" }).click();
    await vue.getByLabel("Quantité").fill("2");
    await vue.getByRole("button", { name: "Enregistrer" }).click();
    await expect(vue.getByText("Besoin modifié.")).toBeVisible();
    await expect(vue.getByRole("row").filter({ hasText: `2 x ${CAT}` })).toBeVisible();
    // Apres une correction, le formulaire garde l'arrivant choisi.
    await expect(vue.locator("form").getByLabel("Salarié")).toHaveValue(String(ua.id));

    // Vue RH de la page Besoins, a relire avant toute copie dans docs/captures (donnees fictives ; rechargee sans notifications).
    await vue.reload();
    await expect(vue.getByRole("row").filter({ hasText: `2 x ${CAT}` })).toBeVisible();
    await vue.locator("#contenu").screenshot({ path: test.info().outputPath("besoins-rh.png"), animations: "disabled" });

    // Annulation du second, confirmee dans la fenetre commune (focus de depart sur Annuler).
    const ligne2 = vue.getByRole("row").filter({ hasText: CAT2 });
    await ligne2.getByRole("button", { name: "Annuler le besoin…" }).click();
    const fenetre = vue.getByRole("alertdialog", { name: "Annuler ce besoin ?" });
    await fenetre.getByRole("button", { name: "Confirmer l'annulation" }).click();
    await expect(vue.getByText("Besoin annulé.")).toBeVisible();
    await expect(vue.getByRole("row").filter({ hasText: CAT2 })).toHaveCount(0);  // filtre par defaut : a traiter

    // Une fois pris en charge par l'informatique, le besoin n'est plus corrigeable par les RH.
    const miens = await apiGet(page.request, `/besoins?user_id=${ua.id}&statut=demande`);
    await apiPost(page.request, `/besoins/${miens[0].id}/statut`, { statut: "en_preparation" });
    await vue.reload();
    const prise = vue.getByRole("row").filter({ hasText: CAT });
    await expect(prise).toContainText("En préparation");
    await expect(prise.getByRole("button")).toHaveCount(0);

    // Hors perimetre : invisible dans la liste, 404 en ecriture comme un besoin inexistant.
    const liste = await (await vue.request.get("/api/besoins", { headers: ENTETES })).json();
    expect(liste.some((b) => b.user_id === ub.id), "besoin d'une autre entite invisible").toBeFalsy();
    expect(liste.every((b) => !("traite_par" in b) && !("assignment_id" in b)), "champs informatique retires").toBeTruthy();
    const hors = await vue.request.put(`/api/besoins/${besoinB.id}`, { headers: ENTETES, data: { quantite: 3 } });
    expect(hors.status(), "correction hors perimetre").toBe(404);
    const annul = await vue.request.post(`/api/besoins/${besoinB.id}/statut`, { headers: ENTETES, data: { statut: "annule" } });
    expect(annul.status(), "annulation hors perimetre").toBe(404);
    const prendre = await vue.request.post(`/api/besoins/${miens[0].id}/statut`, { headers: ENTETES, data: { statut: "demande" } });
    expect(prendre.status(), "les RH ne changent pas le suivi").toBe(403);
    await vue.goto(`/arrivee/${ub.id}`);
    await expect(vue.getByRole("heading", { name: `Arrivée de Dominique ${ub.nom}` })).toHaveCount(0);
  } finally {
    await contexte.close();
  }
});
