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

// Domaine Personnes (charte Clarte lot 5, refonte Nuit lot D2) : Utilisateurs (tuiles de synthese par statut, filtres
// dont feuille sur telephone, colonne Derniere activite Kikan, feuille d'ajout et de modification, inspecteur, recherche
// hors adresse, minimisation pour le role lecture, suppression en lot), Entites (feuille, dialogue de suppression), Acces
// applicatifs, Revue des acces (vues en controle segmente), et aucun style en ligne dans les ecrans du domaine.
// Donnees fictives, suffixe propre au passage.
import { randomBytes } from "node:crypto";
import { expect, test } from "@playwright/test";
import { PASSAGE, apiGet, apiPost, ouvrirEtLire, seConnecter } from "../lib/session.js";

const NOM = `Personne${PASSAGE}`;
const PRENOM = "Alexis";
const MATRICULE = `E2E-P-${PASSAGE}`;
const EMAIL = `alexis.${PASSAGE.toLowerCase()}@exemple.test`;
const NOM_COMPLET = `${PRENOM} ${NOM}`;

// Le salarie fictif du passage : cree par le parcours d'ajout ; recree par l'API si un test est rejoue seul (un echec
// relance le processus de test, et PASSAGE change avec lui).
async function assurerSalarie(request) {
  const tous = await apiGet(request, "/users");
  if (tous.some((u) => u.matricule === MATRICULE)) return;
  await apiPost(request, "/users", { matricule: MATRICULE, nom: NOM, prenom: PRENOM, email: EMAIL, statut: "actif" });
}

// Role lecture : exactement ces champs dans GET /users (backend/app/vue_salarie.py, CHAMPS_LECTURE).
const CHAMPS_LECTURE = ["entite_id", "id", "matricule", "nom", "prenom", "statut"];
function attendreChampsLecture(u) {
  expect(Object.keys(u).sort()).toEqual(CHAMPS_LECTURE);
}

async function chercher(page, texte) {
  await page.getByRole("searchbox", { name: "Rechercher un salarié" }).fill(texte);
  const ligne = page.getByRole("row").filter({ hasText: NOM });
  await expect(ligne).toHaveCount(1);
  return ligne;
}

test("Utilisateurs : titre d'onglet, un seul h1 et un seul bouton principal", async ({ page }) => {
  await page.goto("/utilisateurs");
  await expect(page).toHaveTitle("Utilisateurs - Kikan");
  await expect(page.locator("h1")).toHaveCount(1);
  await expect(page.locator("h1")).toHaveText("Utilisateurs");
  await expect(page.locator("#contenu .k-btn-principal")).toHaveCount(1);
});

// Nuit, lot D2 : trois tuiles de synthese par statut, chiffre sur le denominateur des presents, anneau de ratio ; un
// clic filtre la liste sur ce statut (filtre en puce retirable, dans l'adresse comme le tri). Salarie dedict au test :
// jamais le nom du parcours d'ajout ci-dessous, sinon sa fenetre d'homonyme s'ouvre et bloque le test.
const NOM_TUILE = `Tuile${PASSAGE}`;

test("Utilisateurs : trois tuiles filtrent par statut, avec dénominateur et anneau de ratio", async ({ page }) => {
  const matricule = `E2E-TUI-${PASSAGE}`;
  await apiPost(page.request, "/users", {
    matricule, nom: NOM_TUILE, prenom: "Theo", email: `theo.${PASSAGE.toLowerCase()}@exemple.test`, statut: "actif",
  });
  await page.goto("/utilisateurs");
  const synthese = page.getByRole("list", { name: "Synthèse par statut" });
  await expect(synthese).toBeVisible();
  const tuiles = synthese.getByRole("button");
  await expect(tuiles).toHaveCount(3);
  for (const libelle of ["Actifs", "Arrivées prévues", "Départs à suivre"]) {
    await expect(synthese.getByRole("button", { name: new RegExp(`^${libelle} `) })).toBeVisible();
  }
  // Chaque tuile porte son denominateur ("/ N") et son anneau de pourcentage, tous deux masques aux lecteurs d'ecran.
  const actifs = synthese.getByRole("button", { name: /^Actifs / });
  await expect(actifs.locator("b")).toHaveText(/\d+/);
  await expect(actifs.locator(".k-tuile-sur")).toContainText(/ sur \d+/);
  await expect(actifs.locator(".k-tuile-sur")).toContainText(/\/\s*\d+/);
  await expect(actifs.locator("svg.k-anneau")).toBeVisible();
  await expect(actifs.locator(".k-anneau-pct")).toHaveText(/\d+%/);

  // La tuile filtre la liste sur son statut et se signale appuyee ; le filtre part en puce retirable et dans l'adresse.
  await actifs.click();
  await expect(actifs).toHaveAttribute("aria-pressed", "true");
  await expect(page).toHaveURL(/statut=actif/);
  await expect(page.getByRole("button", { name: "Retirer le filtre Statut : Actif" })).toBeVisible();
  const ligne = page.getByRole("row").filter({ hasText: NOM_TUILE });
  await expect(ligne).toBeVisible();  // salarie actif du passage
  await page.getByRole("button", { name: "Retirer le filtre Statut : Actif" }).click();
  await expect(actifs).toHaveAttribute("aria-pressed", "false");
  await expect(page).not.toHaveURL(/statut=/);
  await expect(page.getByRole("button", { name: /Retirer le filtre/ })).toHaveCount(0);
});

// Nuit, lot D2 : sous 640 px les tuiles perdent l'anneau (trois colonnes), et les filtres passent dans une feuille
// ouverte par le bouton Filtres, avec la pastille du nombre de filtres actifs et les puces retirables.
test("Utilisateurs : à 390 px, tuiles sans anneau et filtres dans une feuille, pastille et puces retirables", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/utilisateurs");
  const synthese = page.getByRole("list", { name: "Synthèse par statut" });
  // Sous 640 px l'anneau et la phrase d'aide sont retires du rendu (trois tuiles sur trois colonnes).
  expect(await synthese.locator(".k-anneau").evaluateAll((els) => els.every((e) => getComputedStyle(e).display === "none")),
    "anneau encore affiche").toBe(true);
  expect(await synthese.locator(".k-tuile-aide").evaluateAll((els) => els.every((e) => getComputedStyle(e).display === "none")),
    "phrase d'aide encore affichee").toBe(true);

  const boutonFiltres = page.getByRole("button", { name: /^Filtres/ });
  await expect(boutonFiltres).toBeVisible();
  await expect(boutonFiltres).toHaveAttribute("aria-haspopup", "dialog");
  await expect(boutonFiltres).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByLabel("Filiale / entité")).toBeHidden();  // fermee : les filtres ne s'affichent pas en double

  await boutonFiltres.click();
  const feuille = page.getByRole("dialog", { name: "Filtrer les salariés" });
  await expect(feuille).toBeVisible();
  await expect(boutonFiltres).toHaveAttribute("aria-expanded", "true");
  await expect(feuille.getByLabel("Filiale / entité")).toBeVisible();
  await expect(feuille.getByLabel("Service")).toBeVisible();  // informatique : role detaille
  await feuille.getByLabel("Inclure les salariés sortis").click();  // coche la case : le filtre part dans l'adresse
  await expect(page).toHaveURL(/sortis=1/);
  await page.keyboard.press("Escape");
  await expect(feuille).toBeHidden();
  await expect(boutonFiltres).toBeFocused();

  // La pastille compte les filtres actifs, la puce se retire d'un clic.
  await expect(boutonFiltres.locator(".k-pastille-nb")).toHaveText("1");
  const puce = page.getByRole("button", { name: "Retirer le filtre Sortis inclus" });
  await expect(puce).toBeVisible();
  await expect(page.getByRole("button", { name: /Tout effacer/ })).toBeVisible();
  await puce.click();
  await expect(page.getByRole("button", { name: /Retirer le filtre/ })).toHaveCount(0);
  await expect(boutonFiltres.locator(".k-pastille-nb")).toHaveCount(0);
  await expect(page).not.toHaveURL(/sortis=/);
});

// Nuit, lot D2 : la colonne Derniere activite Kikan n'existe que si GET /users renvoie le champ (informatique et RH,
// lot D1). "Pas encore" sans evenement conserve, anciennete en relatif et infobulle date (jamais le contenu).
test("Utilisateurs : colonne Dernière activité Kikan, « Pas encore » puis événement, tri sur la colonne", async ({ page, browser }) => {
  const matricule = `E2E-ACT-${PASSAGE}`;
  const nom = `Activite${PASSAGE}`;
  const salarie = await apiPost(page.request, "/users", {
    matricule, nom, prenom: "Pascal", email: `pascal.${PASSAGE.toLowerCase()}@exemple.test`, statut: "actif",
  });
  await page.goto("/utilisateurs");
  const colonne = page.getByRole("columnheader", { name: "Dernière activité Kikan" });
  await expect(colonne).toHaveCount(1);
  let ligne = page.getByRole("row").filter({ hasText: matricule });
  await expect(ligne).toContainText("Pas encore");

  // Un evenement Kikan (un besoin) : anciennete du jour, infobulle = la date seule, jamais le contenu de l'evenement.
  const categorie = `Catégorie activité ${PASSAGE}`;
  await apiPost(page.request, "/parametres/categories-besoin", { nom: categorie });
  await apiPost(page.request, "/besoins", { user_id: salarie.id, type: categorie });
  await page.reload();
  ligne = page.getByRole("row").filter({ hasText: matricule });
  await expect(ligne.locator(".k-relatif")).toHaveText("aujourd'hui");
  const attendu = new Intl.DateTimeFormat("fr-FR", {
    timeZone: "Europe/Paris", day: "2-digit", month: "2-digit", year: "numeric",
  }).format(new Date());
  await expect(ligne.locator(".k-relatif")).toHaveAttribute("title", `Dernier événement Kikan le ${attendu}`);

  // Tri croissant sur la colonne : le salarie venu aujourd'hui passe devant un salarie sans evenement (les valeurs
  // vides restent en fin de tri, quelle que soit la page).
  const matricule2 = `E2E-ACT2-${PASSAGE}`;
  await apiPost(page.request, "/users", {
    matricule: matricule2, nom: `SansEvenement${PASSAGE}`, prenom: "Sylvie",
    email: `sylvie.${PASSAGE.toLowerCase()}@exemple.test`, statut: "actif",
  });
  // Taille de page 50 : le tri croissant place les salaries sans evenement en fin de liste, au-dela d'une page de 20.
  await page.goto(`/utilisateurs?taille=50`);
  await colonne.getByRole("button", { name: "Dernière activité Kikan" }).click();
  await expect(colonne).toHaveAttribute("aria-sort", "ascending");
  await expect(page).toHaveURL(/tri=derniere_activite/);
  await expect(page.getByRole("row").filter({ hasText: matricule2 })).toContainText("Pas encore");
  const rang = (mat) => page.getByRole("row").filter({ hasText: mat }).evaluate((el) => el.rowIndex);
  expect(await rang(matricule2), "sans evenement apres le salarie actif du jour").toBeGreaterThan(await rang(matricule));

  // Les RH voient la meme colonne (champ renvoye par GET /users au role rh, lot D1).
  const rh = { username: `rh.activite.${PASSAGE.toLowerCase()}`, password: `Rh-${randomBytes(12).toString("hex")}-Aa1` };
  await apiPost(page.request, "/auth/accounts", { ...rh, role: "rh", portee_globale: true, nom_affiche: "RH essai activite" });
  const { baseURL } = test.info().project.use;
  const contexte = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
  try {
    const vue = await contexte.newPage();
    await seConnecter(vue, rh);
    await expect(vue.getByRole("heading", { name: "Tableau de bord" })).toBeVisible();  // session ouverte avant de naviguer
    await vue.goto("/utilisateurs");
    await expect(vue.getByRole("columnheader", { name: "Dernière activité Kikan" })).toHaveCount(1);
    await expect(vue.getByRole("row").filter({ hasText: matricule }).locator(".k-relatif")).toHaveText("aujourd'hui");
  } finally {
    await contexte.close();
  }
});

test("Utilisateurs : ajouter un salarie dans la feuille, puis le retrouver sans que la recherche parte dans une adresse", async ({ page }) => {
  const adresses = [];
  page.on("request", (r) => adresses.push(r.url()));
  await page.goto("/utilisateurs");
  await page.getByRole("button", { name: "Ajouter un salarié…" }).click();
  const feuille = page.getByRole("dialog", { name: "Ajouter un salarié" });
  await expect(feuille).toBeVisible();
  await expect(feuille.getByLabel("Matricule")).toBeFocused();  // premier champ
  await feuille.getByLabel("Matricule").fill(MATRICULE);
  await feuille.getByLabel("Nom", { exact: true }).fill(NOM);
  await feuille.getByLabel("Prénom").fill(PRENOM);
  await feuille.getByLabel("E-mail").fill(EMAIL);
  await feuille.getByRole("button", { name: "Ajouter", exact: true }).click();
  await expect(feuille).toBeHidden();
  await expect(page.getByText(`${PRENOM} ${NOM} ajouté`)).toBeVisible();

  const ligne = await chercher(page, NOM.toLowerCase());
  await expect(ligne).toContainText("Actif");  // statut en libelle, jamais le code brut
  await expect(ligne.locator(".k-id").first()).toHaveText(MATRICULE);  // identifiant en chasse fixe
  await expect(page).not.toHaveURL(/q=/);
  // Aucune requete de la page ne porte de recherche dans l'adresse (comparaison sans casse, adresse decodee).
  const cherche = NOM.toLowerCase();
  expect(adresses.filter((u) => /\/api\/users\?([^#]*&)?q=/.test(u) || decodeURIComponent(u).toLowerCase().includes(cherche)),
    "terme cherche dans une adresse").toEqual([]);
});

test("Utilisateurs : inspecteur au clavier, modification dans la feuille, Echap ferme et rend le focus", async ({ page }) => {
  await assurerSalarie(page.request);
  await page.goto("/utilisateurs");
  const ligne = await chercher(page, MATRICULE);
  await ligne.focus();
  await page.keyboard.press("Enter");
  const inspecteur = page.getByRole("complementary", { name: NOM_COMPLET });
  await expect(inspecteur).toBeVisible();
  await expect(inspecteur.getByRole("heading", { name: NOM_COMPLET })).toBeFocused();
  await expect(inspecteur).toContainText(EMAIL);  // informatique : fiche complete
  await expect(ligne).toHaveAttribute("aria-current", "true");

  const modifier = inspecteur.getByRole("button", { name: "Modifier…" });
  await modifier.click();
  const feuille = page.getByRole("dialog", { name: `Modifier la fiche de ${NOM_COMPLET}` });
  await expect(feuille).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(feuille).toBeHidden();
  await expect(modifier).toBeFocused();

  await modifier.click();
  await feuille.getByLabel("Date d'arrivée").fill("2026-02-03");
  await feuille.getByRole("button", { name: "Enregistrer" }).click();
  await expect(feuille).toBeHidden();
  await expect(inspecteur).toContainText("03/02/2026");

  await inspecteur.getByRole("heading", { name: NOM_COMPLET }).focus();
  await page.keyboard.press("Escape");
  await expect(inspecteur).toBeHidden();
});

test("Utilisateurs : le role lecture voit la liste sans e-mail, service, poste, dates ni action (minimisation)", async ({ page, browser }) => {
  await assurerSalarie(page.request);
  const lecteur = { username: `lecture.e2e.${PASSAGE.toLowerCase()}`, password: `Le-${randomBytes(12).toString("hex")}-Aa1` };
  await apiPost(page.request, "/auth/accounts", { ...lecteur, role: "lecture", portee_globale: true, nom_affiche: "Lecture essai" });
  const { baseURL } = test.info().project.use;
  const contexte = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
  try {
    const vue = await contexte.newPage();
    await seConnecter(vue, lecteur);
    await expect(vue.getByRole("heading", { name: "Tableau de bord" })).toBeVisible();  // session ouverte avant de naviguer
    // Le serveur ne renvoie au role lecture que de quoi reconnaitre le salarie et son statut.
    const recus = await ouvrirEtLire(vue, "/utilisateurs", "/users");
    for (const u of recus) attendreChampsLecture(u);
    await vue.getByRole("searchbox", { name: "Rechercher un salarié" }).fill(MATRICULE);
    const ligne = vue.getByRole("row").filter({ hasText: NOM });
    await expect(ligne).toHaveCount(1);  // liste chargee : les absences ci-dessous sont significatives
    for (const titre of ["Service", "Poste", "Arrivée", "Dernière activité Kikan"]) {
      await expect(vue.getByRole("columnheader", { name: titre })).toHaveCount(0);  // colonne retiree, pas remplie de tirets
    }
    // Nuit, lot D2 : le role lecture ne recoit pas le filtre Service (champ absent de sa liste) ni la colonne d'activite.
    await expect(vue.getByLabel("Service")).toHaveCount(0);
    await expect(vue.getByRole("columnheader", { name: /Statut/ })).toHaveCount(1);
    await expect(vue.getByRole("button", { name: "Ajouter un salarié…" })).toHaveCount(0);
    await expect(vue.locator("#contenu .k-btn-principal")).toHaveCount(0);
    await expect(vue.getByRole("checkbox", { name: "Sélectionner les lignes de la page" })).toHaveCount(0);
    await expect(ligne.getByRole("checkbox")).toHaveCount(0);
    await ligne.click();
    const inspecteur = vue.getByRole("complementary", { name: NOM_COMPLET });
    await expect(inspecteur).toBeVisible();
    await expect(inspecteur).toContainText(MATRICULE);
    await expect(inspecteur).not.toContainText(EMAIL);
    await expect(inspecteur).not.toContainText("E-mail");
    for (const libelle of ["Service", "Poste", "Arrivée", "Sortie"]) await expect(inspecteur).not.toContainText(libelle);
    await expect(inspecteur.getByRole("button")).toHaveCount(1);  // seulement « Fermer le panneau »
    await expect(inspecteur.getByRole("link")).toHaveCount(0);
  } finally {
    await contexte.close();
  }
});

test("Utilisateurs : Echap dans « Demander un nouveau poste » ne ferme que cette fenetre, la fiche saisie reste", async ({ page }) => {
  await page.goto("/utilisateurs");
  await page.getByRole("button", { name: "Ajouter un salarié…" }).click();
  const feuille = page.getByRole("dialog", { name: "Ajouter un salarié" });
  await feuille.getByLabel("Nom", { exact: true }).fill("Brouillon");
  await feuille.getByRole("button", { name: "Demander un nouveau poste" }).click();
  const demande = page.getByRole("dialog", { name: "Demander un nouveau poste" });
  await expect(demande).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(demande).toBeHidden();
  await expect(feuille).toBeVisible();
  await expect(feuille.getByLabel("Nom", { exact: true })).toHaveValue("Brouillon");
});

test("Utilisateurs : la suppression en lot exige le mot SUPPRIMER", async ({ page }) => {
  await assurerSalarie(page.request);
  await page.goto("/utilisateurs");
  const ligne = await chercher(page, MATRICULE);
  await ligne.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Supprimer la sélection…" }).click();
  const fenetre = page.getByRole("alertdialog", { name: /Supprimer 1 salarié/ });
  const confirmer = fenetre.getByRole("button", { name: /Confirmer : supprimer/ });
  await expect(confirmer).toBeDisabled();
  await fenetre.getByRole("textbox").fill("SUPPRIMER");
  await expect(confirmer).toBeEnabled();
  await page.keyboard.press("Escape");  // rien n'est supprime
  await expect(fenetre).toBeHidden();
  await expect(page.getByRole("row").filter({ hasText: NOM })).toHaveCount(1);
});

test("Utilisateurs : a 320 px, la liste passe en cartes sans defilement horizontal", async ({ page }) => {
  await assurerSalarie(page.request);
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto("/utilisateurs");
  await chercher(page, MATRICULE);
  await expect(page.getByLabel("Trier par")).toBeVisible();
  await expect(page.getByRole("button", { name: "Matricule" })).toBeHidden();  // en-tetes retires
  const mesures = await page.evaluate(() => {
    const zone = document.querySelector(".k-defile");
    return { page: document.documentElement.scrollWidth > document.documentElement.clientWidth, liste: zone.scrollWidth > zone.clientWidth };
  });
  expect(mesures.page, "defilement horizontal de la page").toBe(false);
  expect(mesures.liste, "defilement horizontal de la liste").toBe(false);
});

test("Entites : ajout dans une feuille, suppression par le dialogue commun (focus sur Annuler)", async ({ page }) => {
  const code = `E2E-ENT-${PASSAGE}`;
  await page.goto("/entites");
  await expect(page.locator("#contenu .k-btn-principal")).toHaveCount(1);
  const ouvrir = page.getByRole("button", { name: "Ajouter une entité…" });
  await ouvrir.click();
  const feuille = page.getByRole("dialog", { name: "Ajouter une entité" });
  await page.keyboard.press("Escape");
  await expect(feuille).toBeHidden();
  await expect(ouvrir).toBeFocused();

  await ouvrir.click();
  await feuille.getByLabel("Code").fill(code);
  await feuille.getByLabel("Nom").fill(`Entité fictive ${PASSAGE}`);
  await feuille.getByRole("button", { name: "Ajouter", exact: true }).click();
  await expect(feuille).toBeHidden();
  const ligne = page.getByRole("row").filter({ hasText: code });
  await expect(ligne).toContainText("Active");

  await ligne.getByRole("button", { name: `Supprimer l'entité ${code}` }).click();
  const fenetre = page.getByRole("alertdialog", { name: "Supprimer cette entité ?" });
  await expect(fenetre.getByRole("button", { name: "Annuler" })).toBeFocused();
  await fenetre.getByRole("button", { name: "Supprimer", exact: true }).click();
  await expect(page.getByRole("row").filter({ hasText: code })).toHaveCount(0);
});

test("Acces applicatifs : acces d'un salarie dans un tableau nomme, enregistrement par application", async ({ page }) => {
  const appli = `Appli fictive ${PASSAGE}`;
  await assurerSalarie(page.request);
  await apiPost(page.request, "/applications", { nom: appli, actif: true });
  await page.goto("/acces");
  await expect(page.locator("#contenu .k-btn-principal")).toHaveCount(1);  // Ajouter une application...
  const salarie = page.getByRole("combobox", { name: "Salarié", exact: true });
  await salarie.selectOption({ label: NOM_COMPLET });
  const tableau = page.getByRole("table", { name: `Applications de ${NOM_COMPLET}` });
  await expect(tableau).toBeVisible();
  await tableau.getByRole("checkbox", { name: `Accès à ${appli}` }).check();
  await tableau.getByRole("button", { name: `Enregistrer l'accès à ${appli}` }).click();
  await expect(page.getByText(`Accès à ${appli} enregistré.`)).toBeVisible();
  await expect(tableau.getByRole("checkbox", { name: `Accès à ${appli}` })).toBeChecked();
});

test("Revue des acces : vues en controle segmente, etat ecrit en toutes lettres", async ({ page }) => {
  await page.goto("/revues");
  const vues = page.getByRole("group", { name: "Vue de la revue des accès" });
  await expect(vues.getByRole("button", { name: "Anomalies" })).toHaveAttribute("aria-pressed", "true");
  await vues.getByRole("button", { name: "Revues", exact: true }).click();
  await expect(vues.getByRole("button", { name: "Revues", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("heading", { name: "Revue périodique" })).toBeVisible();
  await expect(page.locator("#contenu .k-btn-principal")).toHaveCount(await page.locator("#lancer-revue").count());  // un au plus
});

test("Personnes : aucun style en ligne dans les ecrans du domaine", async ({ page }) => {
  for (const chemin of ["/utilisateurs", "/entites", "/acces", "/revues"]) {
    await page.goto(chemin);
    await expect(page.locator("h1")).toHaveCount(1);
    await page.waitForLoadState("networkidle");
    expect(await page.locator("#contenu [style]").count(), `attribut style dans ${chemin}`).toBe(0);
  }
});
