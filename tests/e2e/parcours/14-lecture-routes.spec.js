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

// Role lecture minimise, PR 2 (backend/app/lecture_minimisee.py) : Besoins, Rapports, Revue des acces, Statistiques et
// Parcours de depart, vus dans le navigateur par un compte lecture. Le serveur ne lui envoie ni service, ni poste, ni
// dates d'arrivee, de sortie ou souhaitee ; l'ecran n'en fait ni colonne ni ligne. Donnees fictives, suffixe propre au
// passage ; les routes elles-memes sont couvertes en detail par tests/lecture_routes_check.py.
import { randomBytes } from "node:crypto";
import { expect, test } from "@playwright/test";
import { PASSAGE, apiPost, ouvrirEtLire, seConnecter } from "../lib/session.js";

const SERVICE = `Service E2E ${PASSAGE}`;
const ARRIVEE = "2031-04-07";  // reprise comme date souhaitee du besoin (regle metier) : ne doit jamais etre vue
const SORTIE = "2099-11-23";
const CATEGORIE = `Portable E2E ${PASSAGE}`;
const CLES_RETIREES = ["service", "code_poste", "date_arrivee", "date_sortie", "date_souhaitee"];

function sansCleRetiree(corps) {
  const texte = JSON.stringify(corps);
  return CLES_RETIREES.filter((cle) => texte.includes(`"${cle}"`));
}

async function preparer(request) {
  const u = await apiPost(request, "/users", {
    nom: `Lecteur${PASSAGE}`, prenom: "Camille", matricule: `E2E-LR-${PASSAGE}`, service: SERVICE, date_arrivee: ARRIVEE,
    statut: "actif",
  });
  const a = await apiPost(request, "/assets", {
    identifiant_interne: `E2E-LR-${PASSAGE}`, type: "PC portable", marque: "Marque fictive", modele: "Modèle 14",
    numero_serie: `SN-LR-${PASSAGE}`, statut: "stock",
  });
  await apiPost(request, "/assignments", { user_id: u.id, asset_ids: [a.id], cree_par: "informatique", sans_charte: true });
  await apiPost(request, "/parametres/categories-besoin", { nom: CATEGORIE });
  await apiPost(request, "/besoins", { user_id: u.id, type: CATEGORIE });  // sans date souhaitee : la date d'arrivee est prise
  await apiPost(request, `/lifecycle/depart/${u.id}`, { date_sortie: SORTIE });
  return u;
}

async function sansDonneeRetireeAffichee(vue) {
  const texte = await vue.locator("#contenu").innerText();
  for (const interdit of [SERVICE, "07/04/2031", "2031-04-07", "23/11/2099", "2099-11-23"]) expect(texte).not.toContain(interdit);
}

test("role lecture : Besoins, Rapports, Revue des acces, Statistiques et Parcours de depart sans service ni dates", async ({ page, browser }) => {
  const u = await preparer(page.request);
  const lecteur = { username: `lecture.lr.${PASSAGE.toLowerCase()}`, password: `Le-${randomBytes(12).toString("hex")}-Aa1` };
  await apiPost(page.request, "/auth/accounts", { ...lecteur, role: "lecture", portee_globale: true, nom_affiche: "Lecture essai" });

  const { baseURL } = test.info().project.use;
  const contexte = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
  try {
    const vue = await contexte.newPage();
    await seConnecter(vue, lecteur);
    await expect(vue.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();

    for (const chemin of ["/tickets", "/tickets/1", "/renouvellements", "/renouveler", "/rgpd", "/stockage", "/sauvegarde", "/journal"]) {
      await vue.goto(chemin);
      await expect(vue.getByRole("heading", { name: "Page introuvable" })).toBeVisible();
      await expect(vue).toHaveTitle("Page introuvable - Kikan");
    }

    // Lot B2 : sur la destination Matériel, la vue « À renouveler » (informatique) n'existe pas pour le role lecture.
    await vue.goto("/materiel");
    await expect(vue.getByRole("heading", { name: "Matériel", exact: true, level: 1 })).toBeVisible();
    const vues = vue.getByRole("group", { name: "Vue du parc" });
    await expect(vues.getByRole("button", { name: "Inventaire" })).toHaveAttribute("aria-pressed", "true");
    await expect(vues.getByRole("button", { name: "Prévisions" })).toBeVisible();
    await expect(vues.getByRole("button", { name: "À renouveler" })).toHaveCount(0);
    await vue.goto("/materiel?vue=renouvellements");
    await expect(vue.getByRole("heading", { name: "Matériel", exact: true, level: 1 })).toBeVisible();  // retombe sur la vue par defaut
    await expect(vues.getByRole("button", { name: "Inventaire" })).toHaveAttribute("aria-pressed", "true");

    // Besoins : ni date d'arrivee ni date souhaitee (qui vaut ici la date d'arrivee), ni colonne pour elles
    const besoins = await ouvrirEtLire(vue, "/besoins", "/besoins");
    expect(sansCleRetiree(besoins)).toEqual([]);
    await expect(vue.getByRole("heading", { name: "Besoins de matériel" })).toBeVisible();
    await expect(vue.getByRole("row").filter({ hasText: `Lecteur${PASSAGE}` })).toHaveCount(1);
    for (const titre of ["Arrivée", "Souhaité le"]) await expect(vue.getByRole("columnheader", { name: titre })).toHaveCount(0);
    await sansDonneeRetireeAffichee(vue);

    // Rapports : pas de colonne Service
    const rapport = await ouvrirEtLire(vue, "/rapports", "/reports/holdings");
    expect(sansCleRetiree(rapport)).toEqual([]);
    await expect(vue.getByRole("row").filter({ hasText: `Lecteur${PASSAGE}` })).toHaveCount(1);
    await expect(vue.getByRole("columnheader", { name: "Service" })).toHaveCount(0);
    await sansDonneeRetireeAffichee(vue);

    // Revue des acces : l'ecran s'ouvre sans service ; "qui a acces a quoi" (charge par un onglet) est lu avec la session
    // du compte lecture, comme l'ecran le ferait
    await vue.goto("/revues");
    await expect(vue.getByRole("heading", { name: "Revue des accès", level: 1 })).toBeVisible();
    // Destination « Acces et revues » (lot B4) : le compte lecture garde les deux vues.
    await expect(vue.getByRole("group", { name: "Vue des accès et des revues" }).getByRole("button")).toHaveCount(2);
    const acces = await vue.request.get("/api/revues/acces", { headers: { "X-Kikan-Request": "1" } });
    expect(acces.status()).toBe(200);
    expect(sansCleRetiree(await acces.json())).toEqual([]);
    await sansDonneeRetireeAffichee(vue);

    // Statistiques : un service d'un seul detenteur n'est jamais nomme
    const stats = await ouvrirEtLire(vue, "/statistiques", "/stats");
    expect(JSON.stringify(stats)).not.toContain(SERVICE);
    await expect(vue.getByRole("heading", { name: "Répartition par service" })).toBeVisible();
    await sansDonneeRetireeAffichee(vue);

    // Parcours de depart : ni date de sortie, ni service, ni surtitre "Aucune date de sortie declaree"
    const parcours = await ouvrirEtLire(vue, `/depart/${u.id}`, `/parcours/depart/${u.id}`);
    expect(Object.keys(parcours.salarie).sort()).toEqual(["entite_id", "id", "nom", "prenom", "statut"]);
    expect(sansCleRetiree(parcours)).toEqual([]);
    await expect(vue.getByRole("heading", { name: `Départ de Camille Lecteur${PASSAGE}` })).toBeVisible();
    await expect(vue.locator("#contenu")).not.toContainText("Aucune date de sortie déclarée");
    await expect(vue.locator("#contenu")).not.toContainText("Sortie prévue le");
    await sansDonneeRetireeAffichee(vue);
  } finally {
    await contexte.close();
  }
});
