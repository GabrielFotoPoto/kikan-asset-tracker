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

// Retient les envois d'une route pour observer l'ecran pendant qu'ils sont en cours, puis les fait echouer.
async function retenirEnvois(page, motif) {
  const envois = [];
  await page.route(motif, (route) => (route.request().method() === "GET" ? route.continue() : envois.push(route)));
  const echouer = () => Promise.all(envois.splice(0).map((route) => route.fulfill({
    status: 500, contentType: "application/json", body: JSON.stringify({ detail: "Panne DEMO" }),
  })));
  return { envois, echouer };
}

test("Appareils d'un correctif : un seul envoi par double clic, bouton rendu après une erreur, date bornée", async ({ page }) => {
  const ticket = await apiPost(page.request, "/tickets", {
    nature_code: "correctif_securite", titre: `Correctif envois ${PASSAGE}`, description: "Donnée fictive de test.",
  });
  await apiPost(page.request, `/tickets/${ticket.id}/correctif/appareils`, { libelle: "Serveur DEMO" });
  await page.goto(`/tickets/${ticket.id}`);
  const carte = page.getByRole("region", { name: "Appareils concernés" });
  const { envois, echouer } = await retenirEnvois(page, `**/tickets/${ticket.id}/correctif/**`);
  const unSeulEnvoi = async (bouton, declencher) => {
    await declencher();
    await expect(bouton).toBeDisabled();
    await page.waitForTimeout(300); // laisse le temps a une seconde requete de partir
    expect(envois).toHaveLength(1);
    await echouer();
    await expect(bouton).toBeEnabled();
  };

  await carte.getByText("Ajouter des appareils").click();
  await carte.getByLabel("Ligne libre (serveur, application absente du parc)").fill("Application DEMO");
  const ajouter = carte.getByRole("button", { name: "Ajouter", exact: true });
  await unSeulEnvoi(ajouter, () => ajouter.dblclick());

  const corrige = carte.getByRole("button", { name: "Corrigé : Serveur DEMO" });
  await unSeulEnvoi(corrige, () => corrige.dblclick());

  await carte.getByRole("button", { name: "Déploiement général terminé" }).click();
  // Ticket ouvert aujourd'hui : les deux bornes sont le jour de Paris.
  const jour = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Paris" }).format(new Date());
  const champDate = carte.getByLabel("Date du déploiement");
  await expect(champDate).toHaveAttribute("min", jour);
  await expect(champDate).toHaveAttribute("max", jour);
  await carte.getByLabel("Outil utilisé").fill("Outil DEMO");
  const valider = carte.getByRole("button", { name: "Valider le déploiement" });
  await unSeulEnvoi(valider, async () => {
    await valider.click();
    await page.getByRole("dialog").getByRole("button", { name: "Valider le déploiement" }).dblclick();
  });
});

test("Appareils d'un correctif : relance unique, cas par cas et résolution bloquée tant qu'il en reste", async ({ page }) => {
  const ticket = await apiPost(page.request, "/tickets", {
    nature_code: "correctif_securite", titre: `Correctif cas ${PASSAGE}`, description: "Donnée fictive de test.",
  });
  await apiPost(page.request, `/tickets/${ticket.id}/correctif/appareils`, { libelle: "Serveur DEMO-1" });
  await apiPost(page.request, `/tickets/${ticket.id}/correctif/appareils`, { libelle: "Serveur DEMO-2" });
  await page.goto(`/tickets/${ticket.id}`);
  const carte = page.getByRole("region", { name: "Appareils concernés" });
  await page.getByRole("button", { name: "Prendre en charge" }).click();

  await carte.getByRole("button", { name: "En échec : Serveur DEMO-1" }).click();
  await carte.getByRole("button", { name: "Noter le résultat : Serveur DEMO-1" }).click();
  await carte.getByLabel("Cause constatée").selectOption("poste_eteint");
  await carte.getByLabel("Résultat", { exact: true }).selectOption("relance");
  await carte.getByRole("button", { name: "Enregistrer" }).click();
  await expect(carte.getByText("Relancé, à vérifier")).toBeVisible();
  await expect(carte.getByText(/À traiter : 1\./)).toBeVisible();

  await page.getByRole("button", { name: "Marquer résolu" }).click();
  await expect(page.getByText(/Appareils restant à traiter : 2\./)).toBeVisible();

  await carte.getByRole("button", { name: "Je m'en occupe : Serveur DEMO-1" }).click();
  await carte.getByRole("button", { name: "Noter le résultat : Serveur DEMO-1" }).click();
  await carte.getByLabel("Action faite").fill("Paquet DEMO installé à la main");
  await carte.getByRole("button", { name: "Enregistrer" }).click();
  await expect(carte.getByText("Paquet DEMO installé à la main")).toBeVisible();

  await carte.getByRole("button", { name: "Noter le résultat : Serveur DEMO-2" }).click();
  await carte.getByLabel("Résultat", { exact: true }).selectOption("exception");
  await carte.getByLabel("Motif").fill("Pas de correctif pour DEMO");
  await carte.getByLabel("À revoir le").fill("2099-01-15");
  await carte.getByRole("button", { name: "Enregistrer" }).click();
  await expect(carte.getByText(/À traiter : 0\. Exceptions : 1\./)).toBeVisible();
  await page.screenshot({ path: `${process.env.KIKAN_E2E_SORTIE || "sortie"}/etape5.png`, fullPage: true });

  await page.getByRole("button", { name: "Marquer résolu" }).click();
  await expect(page.getByRole("button", { name: "Marquer résolu" })).toBeHidden();
});

test("Fiche d'un correctif : « Non concerné » annonce puis résout le ticket", async ({ page }) => {
  const ticket = await apiPost(page.request, "/tickets", {
    nature_code: "correctif_securite", titre: `Correctif non concerne ${PASSAGE}`, description: "Donnée fictive de test.",
  });
  await page.goto(`/tickets/${ticket.id}`);
  const fiche = page.getByRole("region", { name: "Fiche du correctif" });
  const annonce = fiche.getByText(/le ticket passera directement à résolu/);
  await expect(annonce).toBeHidden();
  await fiche.getByRole("group", { name: "Applicabilité" }).getByText("Non concerné").click();
  await expect(annonce).toBeVisible();
  await fiche.getByLabel("Analyse d'applicabilité").fill("Composant DEMO absent");
  await fiche.getByRole("button", { name: "Enregistrer la fiche" }).click();
  await expect(page.getByRole("button", { name: "Marquer résolu" })).toBeHidden();
  await expect(annonce).toBeHidden();
  await expect(page.getByRole("button", { name: "Prendre en charge" })).toBeHidden();
});
