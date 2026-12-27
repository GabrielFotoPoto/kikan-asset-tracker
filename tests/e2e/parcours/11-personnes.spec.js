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

// Domaine Personnes (charte Clarte, lot 5) : Utilisateurs (feuille d'ajout et de modification, inspecteur, recherche hors
// adresse, minimisation pour le role lecture, suppression en lot), Entites (feuille, dialogue de suppression), Acces
// applicatifs, Revue des acces (vues en controle segmente), et aucun style en ligne dans les ecrans du domaine.
// Donnees fictives, suffixe propre au passage.
import { randomBytes } from "node:crypto";
import { expect, test } from "@playwright/test";
import { simulerPremiereConnexion } from "../accessibilite/simulations.js";
import { rendreLent } from "../lib/rendu.js";
import { PASSAGE, apiDelete, apiGet, apiPost, ouvrirEtLire, seConnecter } from "../lib/session.js";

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
  await expect(page).toHaveTitle("Salariés - Kikan");
  await expect(page.locator("h1")).toHaveCount(1);
  await expect(page.locator("h1")).toHaveText("Utilisateurs");
  await expect(page.locator("#contenu .k-btn-principal")).toHaveCount(1);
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

  // Fiche 360° (lot D3, PR 2) : onglets bornés au rôle ; informatique a Résumé, Matériel, Accès, Parcours et Tickets.
  const onglets = inspecteur.getByRole("tablist", { name: "Sections de la fiche" });
  await expect(onglets.getByRole("tab", { name: "Résumé" })).toHaveAttribute("aria-selected", "true");
  await expect(onglets.getByRole("tab", { name: "Matériel" })).toHaveAttribute("aria-selected", "false");
  for (const present of ["Accès", "Parcours", "Tickets"]) await expect(onglets.getByRole("tab", { name: present })).toBeVisible();
  // Onglet Matériel : chargé à la demande, état vide pour ce salarié fictif.
  await inspecteur.getByRole("tab", { name: "Matériel" }).click();
  await expect(inspecteur.getByRole("tabpanel")).toContainText("Aucun matériel remis");
  // Onglets Accès, Parcours et Tickets : chargés à la demande via les routes existantes, états vides ici.
  await inspecteur.getByRole("tab", { name: "Accès" }).click();
  await expect(inspecteur.getByRole("tabpanel")).toContainText("Aucun accès");
  await inspecteur.getByRole("tab", { name: "Parcours" }).click();
  await expect(inspecteur.getByRole("tabpanel")).toContainText("Départ déclaré");  // salarié actif : parcours de départ
  await inspecteur.getByRole("tab", { name: "Tickets" }).click();
  await expect(inspecteur.getByRole("tabpanel")).toContainText("Aucun ticket");
  await inspecteur.getByRole("tab", { name: "Matériel" }).click();  // re-sélectionner Matériel avant le parcours clavier
  // Clavier : Flèche droite déplace la sélection et le focus sur l'onglet suivant.
  await inspecteur.getByRole("tab", { name: "Matériel" }).focus();
  await page.keyboard.press("ArrowLeft");
  await expect(onglets.getByRole("tab", { name: "Résumé" })).toBeFocused();
  await expect(onglets.getByRole("tab", { name: "Résumé" })).toHaveAttribute("aria-selected", "true");
  // Action principale selon l'état (actif, informatique) dans le pied.
  await expect(inspecteur.getByRole("link", { name: "Remettre du matériel" })).toBeVisible();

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

test("Utilisateurs : fiche illisible, le panneau garde la liste et signale l'erreur sans e-mail ni acronyme vides", async ({ page }) => {
  await assurerSalarie(page.request);
  const fiche = /\/api\/users\/\d+$/;
  await page.route(fiche, (route) => route.fulfill({ status: 404, json: { detail: "Utilisateur introuvable" } }));
  await page.goto("/utilisateurs");
  await (await chercher(page, MATRICULE)).click();
  const inspecteur = page.getByRole("complementary", { name: NOM_COMPLET });
  await expect(inspecteur.getByRole("alert")).toContainText("E-mail et acronyme non chargés");
  await expect(inspecteur).toContainText(MATRICULE);
  await expect(inspecteur.locator("dt").filter({ hasText: /^(E-mail|Acronyme)$/ })).toHaveCount(0);

  await page.unroute(fiche);
  await inspecteur.getByRole("button", { name: "Réessayer" }).click();
  await expect(inspecteur).toContainText(EMAIL);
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
    await expect(vue.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();  // session ouverte avant de naviguer
    // Le serveur ne renvoie au role lecture que de quoi reconnaitre le salarie et son statut.
    const recus = await ouvrirEtLire(vue, "/utilisateurs", "/users");
    for (const u of recus) attendreChampsLecture(u);
    await vue.getByRole("searchbox", { name: "Rechercher un salarié" }).fill(MATRICULE);
    const ligne = vue.getByRole("row").filter({ hasText: NOM });
    await expect(ligne).toHaveCount(1);  // liste chargee : les absences ci-dessous sont significatives
    for (const titre of ["Service", "Poste", "Arrivée", "Dernière activité Kikan"]) {
      await expect(vue.getByRole("columnheader", { name: titre })).toHaveCount(0);  // colonne retiree, pas remplie de tirets
    }
    await expect(vue.getByText("Pas encore")).toHaveCount(0);
    await expect(vue.getByLabel("Trier par").locator('option[value="derniere_activite"]')).toHaveCount(0);
    for (const tuile of await vue.locator(".k-chiffres-salaries button").allTextContents()) {
      expect(tuile).not.toMatch(/prochain[e]? le \d/);
    }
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
    // Fiche 360° du rôle lecture : onglets Résumé et Matériel seulement, aucune action, aucune suppression.
    const onglets = inspecteur.getByRole("tablist", { name: "Sections de la fiche" });
    await expect(onglets.getByRole("tab", { name: "Résumé" })).toHaveAttribute("aria-selected", "true");
    await expect(onglets.getByRole("tab", { name: "Matériel" })).toBeVisible();
    for (const absent of ["Accès", "Parcours", "Tickets"]) await expect(onglets.getByRole("tab", { name: absent })).toHaveCount(0);
    await expect(inspecteur.getByText("Supprimer")).toHaveCount(0);
    await inspecteur.getByRole("tab", { name: "Matériel" }).click();
    await expect(inspecteur.getByRole("tabpanel")).toContainText("Aucun matériel remis");
  } finally {
    await contexte.close();
  }
});

test("Utilisateurs : 3 tuiles cliquables avec denominateur, repli 3 colonnes a 390 px sans debordement", async ({ page }) => {
  await assurerSalarie(page.request);
  const matPrevu = `E2E-D2-PREV-${PASSAGE}`;
  const tous = await apiGet(page.request, "/users");
  if (!tous.some((u) => u.matricule === matPrevu)) {
    await apiPost(page.request, "/users", {
      matricule: matPrevu, nom: `Prevu${PASSAGE}`, prenom: "Noe",
      email: `noe.${PASSAGE.toLowerCase()}@exemple.test`, statut: "prevu", date_arrivee: "2027-03-15",
    });
  }
  await page.goto("/utilisateurs");
  const grille = page.locator(".k-chiffres-salaries");
  const tuiles = grille.getByRole("button");
  await expect(tuiles).toHaveCount(3);
  const tuileActifs = grille.getByRole("button", { name: /Actifs/ });
  const tuilePrevus = grille.getByRole("button", { name: /Arrivées prévues/ });
  const tuileDeparts = grille.getByRole("button", { name: /Départs à suivre/ });
  await expect(tuileActifs).toContainText(/\/\s*\d+/);
  await expect(tuilePrevus).toContainText(/\/\s*\d+/);
  await expect(tuileDeparts).toContainText(/\/\s*\d+/);

  await tuilePrevus.click();
  await expect(tuilePrevus).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("row").filter({ hasText: matPrevu })).toHaveCount(1);
  await expect(page.getByRole("row").filter({ hasText: MATRICULE })).toHaveCount(0);
  await tuilePrevus.click();
  await expect(tuilePrevus).toHaveAttribute("aria-pressed", "false");
  await expect(page.getByRole("row").filter({ hasText: MATRICULE })).toHaveCount(1);

  await page.setViewportSize({ width: 390, height: 844 });
  const renduMobile = await page.evaluate(() => {
    const g = document.querySelector(".k-chiffres-salaries");
    const boutons = [...g.querySelectorAll("button")];
    const sommets = boutons.map((b) => Math.round(b.getBoundingClientRect().top));
    const anneau = g.querySelector(".k-anneau");
    const aide = g.querySelector(".k-chiffre-aide");
    return {
      colonnes: getComputedStyle(g).gridTemplateColumns.split(" ").length,
      memeLigne: new Set(sommets).size === 1,
      anneauCache: anneau ? getComputedStyle(anneau).display === "none" : false,
      aideCachee: aide ? getComputedStyle(aide).display === "none" : false,
      deborde: document.documentElement.scrollWidth > document.documentElement.clientWidth,
    };
  });
  expect(renduMobile.colonnes).toBe(3);
  expect(renduMobile.memeLigne).toBe(true);
  expect(renduMobile.anneauCache).toBe(true);
  expect(renduMobile.aideCachee).toBe(true);
  expect(renduMobile.deborde).toBe(false);
});

test("Utilisateurs : sortis exclus par defaut, feuille mobile de filtres, pastille et puces supprimables", async ({ page }) => {
  const matSorti = `E2E-D2-SORTI-${PASSAGE}`;
  const nomSorti = `Sorti${PASSAGE}`;
  const serviceD2 = `ServiceD2-${PASSAGE}`;
  const entite = await apiPost(page.request, "/entites", { code: `E2E-D2-${PASSAGE}`, nom: `Entite D2 ${PASSAGE}` });
  const tous = await apiGet(page.request, "/users");
  if (!tous.some((u) => u.matricule === matSorti)) {
    await apiPost(page.request, "/users", {
      matricule: matSorti, nom: nomSorti, prenom: "Iris",
      email: `iris.${PASSAGE.toLowerCase()}@exemple.test`, statut: "sorti",
      entite_id: entite.id, service: serviceD2, date_sortie: "2026-01-10",
    });
  }
  await page.goto("/utilisateurs");
  await expect(page.getByRole("row").filter({ hasText: nomSorti })).toHaveCount(0);

  // Bureau : panneau de filtres, pastille de compteur et puces supprimables.
  const btnFiltres = page.getByRole("button", { name: /^Filtres/ });
  await btnFiltres.click();
  const panneau = page.locator("#panneau-filtres-salaries");
  await expect(panneau).toBeVisible();
  await panneau.getByLabel("Afficher les salariés sortis").check();
  await panneau.getByLabel("Service").selectOption(serviceD2);
  await expect(btnFiltres.locator(".k-compteur-filtre")).toHaveText("2");
  await expect(page.getByRole("row").filter({ hasText: nomSorti })).toHaveCount(1);

  await page.getByRole("button", { name: `Retirer le filtre : Service : ${serviceD2}` }).click();
  await expect(btnFiltres.locator(".k-compteur-filtre")).toHaveText("1");
  await page.getByRole("button", { name: "Retirer le filtre : Sortis inclus" }).click();
  await expect(btnFiltres.locator(".k-compteur-filtre")).toHaveCount(0);
  await expect(page.getByRole("row").filter({ hasText: nomSorti })).toHaveCount(0);

  // Mobile (390 px) : bouton Filtres ouvre la Feuille modale avec apercu dynamique du nombre de resultats.
  await page.setViewportSize({ width: 390, height: 844 });
  await btnFiltres.click();
  const feuille = page.getByRole("dialog", { name: "Filtres" });
  await expect(feuille).toBeVisible();
  await feuille.getByRole("button", { name: entite.nom }).click();
  await feuille.getByLabel("Service").selectOption(serviceD2);
  await feuille.getByLabel("Afficher les salariés sortis").check();
  const soumettre = feuille.getByRole("button", { name: /^Afficher 1 résultat$/ });
  await expect(soumettre).toBeVisible();
  await soumettre.click();
  await expect(feuille).toBeHidden();
  await expect(btnFiltres.locator(".k-compteur-filtre")).toHaveText("3");
  await expect(page.getByRole("button", { name: `Retirer le filtre : Entité : ${entite.nom}` })).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: nomSorti })).toHaveCount(1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth)).toBe(false);
});

test("Utilisateurs : colonne Derniere activite Kikan pour informatique, Pas encore puis date apres evenement", async ({ page }) => {
  const matAct = `E2E-D2-ACT-${PASSAGE}`;
  const nomAct = `Activite${PASSAGE}`;
  const cree = await apiPost(page.request, "/users", {
    matricule: matAct, nom: nomAct, prenom: "Lina",
    email: `lina.${PASSAGE.toLowerCase()}@exemple.test`, statut: "actif",
  });
  await page.goto("/utilisateurs");
  const entete = page.getByRole("columnheader", { name: "Dernière activité Kikan" });
  await expect(entete).toBeVisible();
  await expect(entete).toHaveAttribute("title", "Date du dernier événement Kikan, sans contenu");
  const ligne = await (async () => {
    await page.getByRole("searchbox", { name: "Rechercher un salarié" }).fill(matAct);
    const r = page.getByRole("row").filter({ hasText: nomAct });
    await expect(r).toHaveCount(1);
    return r;
  })();
  await expect(ligne).toContainText("Pas encore");

  // Creation d'une categorie et d'un besoin -> met a jour la derniere activite au jour courant.
  const catAct = `Portable D2 ${PASSAGE}`;
  await apiPost(page.request, "/parametres/categories-besoin", { nom: catAct });
  await apiPost(page.request, "/besoins", { user_id: cree.id, type: catAct });
  await page.reload();
  await page.getByRole("searchbox", { name: "Rechercher un salarié" }).fill(matAct);
  const ligneApres = page.getByRole("row").filter({ hasText: nomAct });
  await expect(ligneApres).toHaveCount(1);
  await expect(ligneApres).not.toContainText("Pas encore");
  await expect(ligneApres).toContainText(/\d{2}\/\d{2}\/\d{4}/);
  await page.getByRole("button", { name: "Dernière activité Kikan" }).click();
  await expect(page).toHaveURL(/tri=derniere_activite/);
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
  await expect(page.locator("table thead").first()).toHaveCSS("position", "absolute");  // en-tetes masques visuellement (1 px), toujours dans l'arbre d'accessibilite (20-tableaux-empiles)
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

test("Entites : le titre reprend le focus apres suppression, meme rendu retarde", async ({ page }) => {
  await rendreLent(page);
  const code = `ZZ-FOCUS-ENT-${PASSAGE}`;
  const entite = await apiPost(page.request, "/entites", { code, nom: `Entite focus ${PASSAGE}` });
  try {
    await page.goto("/entites");
    const ligne = page.getByRole("row").filter({ hasText: code });
    await ligne.getByRole("button", { name: `Supprimer l'entité ${code}` }).click();
    const fenetre = page.getByRole("alertdialog", { name: "Supprimer cette entité ?" });
    await fenetre.getByRole("button", { name: "Supprimer", exact: true }).click();
    await expect(page.getByRole("row").filter({ hasText: code })).toHaveCount(0);
    await expect(page.locator("#titre-liste-entites")).toBeFocused();
  } finally {
    expect([200, 204, 404]).toContain((await apiDelete(page.request, `/entites/${entite.id}`)).status());
    const restants = await apiGet(page.request, "/entites");
    expect(restants.some((e) => e.code === code), `entite ${code} laissee en base`).toBe(false);
  }
});

test("Acces applicatifs : acces d'un salarie dans un tableau nomme, enregistrement par application", async ({ page }) => {
  const appli = `Appli fictive ${PASSAGE}`;
  await assurerSalarie(page.request);
  await apiPost(page.request, "/applications", { nom: appli, actif: true });
  await page.goto("/acces");
  // Destination « Acces et revues » (lot B4) : la vue Acces applicatifs est celle qui s'ouvre par defaut.
  const destination = page.getByRole("group", { name: "Vue des accès et des revues" });
  await expect(destination.getByRole("button", { name: "Accès applicatifs" })).toHaveAttribute("aria-pressed", "true");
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
  await page.goto("/acces?vue=revues");
  const vues = page.getByRole("group", { name: "Vue de la revue des accès" });
  await expect(vues.getByRole("button", { name: "Anomalies" })).toHaveAttribute("aria-pressed", "true");
  await vues.getByRole("button", { name: "Revues", exact: true }).click();
  await expect(vues.getByRole("button", { name: "Revues", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("heading", { name: "Revue périodique" })).toBeVisible();
  await expect(page.locator("#contenu .k-btn-principal")).toHaveCount(await page.locator("#lancer-revue").count());  // un au plus
});

test("Acces et revues : deux vues d'une meme destination, /revues redirige vers la vue Revue des acces", async ({ page }) => {
  // Ancienne adresse : elle ouvre la vue Revue des acces de la destination (aucune URL perdue).
  await page.goto("/revues");
  await expect(page).toHaveURL(/\/acces\?vue=revues$/);
  const vues = page.getByRole("group", { name: "Vue des accès et des revues" });
  await expect(vues.getByRole("button", { name: "Revue des accès" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("heading", { name: "Revue des accès", level: 1 })).toBeVisible();
  // Une seule destination dans le menu Personnes : plus de lien separe vers la revue.
  await expect(page.getByRole("link", { name: /^Accès et revues/ })).toHaveCount(1);
  await expect(page.getByRole("link", { name: /^Revue des accès/ })).toHaveCount(0);

  // Bascule vers la vue Acces applicatifs : l'adresse revient a la destination seule.
  await vues.getByRole("button", { name: "Accès applicatifs" }).click();
  await expect(page).toHaveURL(/\/acces$/);
  await expect(vues.getByRole("button", { name: "Accès applicatifs" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("heading", { name: "Accès applicatifs", level: 1 })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Revue des accès", level: 1 })).toHaveCount(0);
});

const CASE_PREMIERE = "Première connexion à valider";
const BOUTON_PREMIERE = "Autoriser la première connexion…";

test("Premiere connexion : rien a l'ecran sans annuaire actif", async ({ page }) => {
  await assurerSalarie(page.request);
  await page.goto("/utilisateurs");
  await page.getByRole("button", { name: /^Filtres/ }).click();
  await expect(page.getByLabel("Afficher les salariés sortis")).toBeVisible();
  await expect(page.getByLabel(CASE_PREMIERE)).toHaveCount(0);
  await (await chercher(page, MATRICULE)).click();
  await expect(page.getByRole("button", { name: "Fermer le panneau" })).toBeVisible();
  await expect(page.getByText("Première connexion")).toHaveCount(0);
  await page.getByRole("button", { name: /^Tout cocher/ }).click();
  await expect(page.getByRole("button", { name: BOUTON_PREMIERE })).toHaveCount(0);
});

test("Premiere connexion : filtrer, autoriser depuis la fiche, puis en lot", async ({ page }) => {
  await apiPost(page.request, "/users", { matricule: `${MATRICULE}-2`, nom: `${NOM}bis`, prenom: PRENOM, statut: "actif" });
  await assurerSalarie(page.request);
  await simulerPremiereConnexion(page);
  await page.goto("/utilisateurs");
  await page.getByRole("button", { name: /^Filtres/ }).click();
  await page.getByLabel(CASE_PREMIERE).check();
  const lignes = page.getByRole("table", { name: /Salariés, page affichée/ }).locator("tbody tr");
  await expect(lignes).toHaveCount(2);
  await expect(page.getByRole("button", { name: `Retirer le filtre : ${CASE_PREMIERE}` })).toBeVisible();

  await lignes.first().click();
  await expect(page.getByText("À valider par l'informatique")).toBeVisible();
  expect(await page.locator(".k-panneau").evaluate((e) => e.scrollWidth <= e.clientWidth), "bouton dans le panneau").toBe(true);
  await page.getByRole("button", { name: BOUTON_PREMIERE }).click();
  const fenetre = page.getByRole("dialog", { name: "Autoriser la première connexion ?" });
  await expect(fenetre.getByRole("button", { name: "Annuler" })).toBeFocused();
  await expect(fenetre.getByRole("button")).toHaveText(["Annuler", "Autoriser"]);
  await fenetre.getByRole("button", { name: "Autoriser" }).click();
  await expect(page.getByText("Première connexion autorisée jusqu'au 23/03/2027.")).toBeVisible();
  await expect(page.getByText("Permise jusqu'au 23/03/2027")).toBeFocused();
  await expect(lignes).toHaveCount(1);

  await page.getByRole("button", { name: /^Tout cocher/ }).click();
  await page.getByRole("button", { name: BOUTON_PREMIERE }).click();
  await page.getByRole("dialog", { name: "Autoriser la première connexion de 1 salarié ?" }).getByRole("button", { name: "Autoriser" }).click();
  await expect(page.getByText("1 salarié autorisé.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Aucune première connexion à valider." })).toBeVisible();
  await page.locator(".k-vide").getByRole("button", { name: "Effacer les filtres" }).click();
  await expect(lignes.first()).toBeVisible();
});

test("Premiere connexion : filtre dans la feuille du telephone", async ({ page }) => {
  await assurerSalarie(page.request);
  await simulerPremiereConnexion(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/utilisateurs");
  await page.getByRole("button", { name: /^Filtres/ }).click();
  const feuille = page.getByRole("dialog", { name: "Filtres" });
  await feuille.getByLabel(CASE_PREMIERE).check();
  await feuille.getByRole("button", { name: /^Afficher \d résultats?$/ }).click();
  await expect(page.getByRole("button", { name: `Retirer le filtre : ${CASE_PREMIERE}` })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});

async function ouvrirFichePremiereConnexion(page) {
  await page.goto("/utilisateurs");
  await page.getByRole("button", { name: /^Filtres/ }).click();
  await page.getByLabel(CASE_PREMIERE).check();
  const lignes = page.getByRole("table", { name: /Salariés, page affichée/ }).locator("tbody tr");
  await expect(lignes).not.toHaveCount(0);
  await lignes.first().click();
  await expect(page.getByText("À valider par l'informatique")).toBeVisible();
  await page.getByRole("button", { name: BOUTON_PREMIERE }).click();
  const fenetre = page.getByRole("dialog", { name: "Autoriser la première connexion ?" });
  await expect(fenetre.getByRole("button", { name: "Annuler" })).toBeFocused();
  return fenetre;
}

test("Premiere connexion : la ligne autorisee reprend le focus meme si le rendu est retarde", async ({ page }) => {
  await rendreLent(page);
  await assurerSalarie(page.request);
  await simulerPremiereConnexion(page);
  const fenetre = await ouvrirFichePremiereConnexion(page);
  await fenetre.getByRole("button", { name: "Autoriser" }).click();
  await expect(page.getByText("Permise jusqu'au 23/03/2027")).toBeVisible();
  await expect(page.getByText("Permise jusqu'au 23/03/2027")).toBeFocused();
});

test("Premiere connexion : un focus deja place ailleurs n'est pas vole", async ({ page }) => {
  await assurerSalarie(page.request);
  await simulerPremiereConnexion(page);
  await page.route(/\/api\/users\/premiere-liaison$/, async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 600));
    await route.fallback();
  });
  const fenetre = await ouvrirFichePremiereConnexion(page);
  await fenetre.getByRole("button", { name: "Autoriser" }).click();
  await expect(fenetre).toHaveCount(0);
  const recherche = page.getByRole("searchbox", { name: "Rechercher un salarié" });
  await recherche.focus();
  await expect(page.getByText("Permise jusqu'au 23/03/2027")).toBeVisible();
  await expect(recherche).toBeFocused();
});

test("Premiere connexion : un echec garde le focus sur le bouton et affiche l'erreur", async ({ page }) => {
  await assurerSalarie(page.request);
  await simulerPremiereConnexion(page);
  await page.route(/\/api\/users\/premiere-liaison$/, (route) => route.fulfill({
    status: 503,
    contentType: "application/json",
    body: JSON.stringify({ detail: "Journal d'audit indisponible pour l'essai", code: "journal_occupe" }),
  }));
  const fenetre = await ouvrirFichePremiereConnexion(page);
  await fenetre.getByRole("button", { name: "Autoriser" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Journal d'audit indisponible pour l'essai" })).toBeVisible();
  await expect(page.getByRole("button", { name: BOUTON_PREMIERE })).toBeFocused();
});

async function supprimerFiche(page, mat, nom) {
  await page.goto("/utilisateurs");
  await page.getByRole("searchbox", { name: "Rechercher un salarié" }).fill(mat);
  await page.getByRole("row").filter({ hasText: nom }).click();
  await page.getByRole("button", { name: "Supprimer le salarié…" }).click();
  const fenetre = page.getByRole("alertdialog");
  await fenetre.getByRole("textbox").fill(mat);
  await fenetre.getByRole("button", { name: "Supprimer", exact: true }).click();
}

test("Utilisateurs : le titre reprend le focus apres suppression d'une fiche, meme rendu retarde", async ({ page }) => {
  await rendreLent(page);
  const mat = `ZZ-LT-DEL-${PASSAGE}`;
  const nom = `LtDel${PASSAGE}`;
  const cree = await apiPost(page.request, "/users", { matricule: mat, nom, prenom: "Test", statut: "actif" });
  try {
    await supprimerFiche(page, mat, nom);
    await expect(page.getByText(`Fiche de Test ${nom} supprimée.`)).toBeVisible();
    await expect(page.locator("#titre-liste-salaries")).toBeFocused();
  } finally {
    expect([200, 204, 404]).toContain((await apiDelete(page.request, `/users/${cree.id}`)).status());
    const restants = await apiGet(page.request, "/users");
    expect(restants.some((u) => u.matricule === mat), `salarie ${mat} laisse en base`).toBe(false);
  }
});

test("Utilisateurs : le titre reprend le focus apres suppression en lot, meme rendu retarde", async ({ page }) => {
  await rendreLent(page);
  const mat = `ZZ-LT-LOT-${PASSAGE}`;
  const nom = `LtLot${PASSAGE}`;
  const cree = await apiPost(page.request, "/users", { matricule: mat, nom, prenom: "Test", statut: "actif" });
  try {
    await page.goto("/utilisateurs");
    await page.getByRole("searchbox", { name: "Rechercher un salarié" }).fill(mat);
    const ligne = page.getByRole("row").filter({ hasText: nom });
    await ligne.getByRole("checkbox").check();
    await page.getByRole("button", { name: "Supprimer la sélection…" }).click();
    const fenetre = page.getByRole("alertdialog", { name: /Supprimer 1 salarié/ });
    await fenetre.getByRole("textbox").fill("SUPPRIMER");
    await fenetre.getByRole("button", { name: /Confirmer : supprimer/ }).click();
    await expect(page.getByText("1 salarié supprimé.")).toBeVisible();
    await expect(page.locator("#titre-liste-salaries")).toBeFocused();
  } finally {
    expect([200, 204, 404]).toContain((await apiDelete(page.request, `/users/${cree.id}`)).status());
    const restants = await apiGet(page.request, "/users");
    expect(restants.some((u) => u.matricule === mat), `salarie ${mat} laisse en base`).toBe(false);
  }
});

test("Utilisateurs : le titre reprend le focus si le rechargement echoue apres une suppression en lot reussie", async ({ page }) => {
  const mat = `ZZ-LT-REL-${PASSAGE}`;
  const nom = `LtRel${PASSAGE}`;
  let echecRechargement = false;
  const cree = await apiPost(page.request, "/users", { matricule: mat, nom, prenom: "Test", statut: "actif" });
  await page.route(/\/api\/users$/, (route) => {
    if (route.request().method() === "GET" && echecRechargement) {
      return route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Rechargement impossible pour l'essai" }),
      });
    }
    return route.fallback();
  });
  try {
    await page.goto("/utilisateurs");
    await page.getByRole("searchbox", { name: "Rechercher un salarié" }).fill(mat);
    const ligne = page.getByRole("row").filter({ hasText: nom });
    await ligne.getByRole("checkbox").check();
    await page.getByRole("button", { name: "Supprimer la sélection…" }).click();
    const fenetre = page.getByRole("alertdialog", { name: /Supprimer 1 salarié/ });
    await fenetre.getByRole("textbox").fill("SUPPRIMER");
    echecRechargement = true;
    await fenetre.getByRole("button", { name: /Confirmer : supprimer/ }).click();
    await expect(page.getByText("1 salarié supprimé.")).toBeVisible();
    await expect(page.getByRole("alert").filter({ hasText: "Rechargement impossible pour l'essai" })).toBeVisible();
    await expect(page.locator("#titre-liste-salaries")).toBeFocused();
  } finally {
    expect([200, 204, 404]).toContain((await apiDelete(page.request, `/users/${cree.id}`)).status());
    const restants = await apiGet(page.request, "/users");
    expect(restants.some((u) => u.matricule === mat), `salarie ${mat} laisse en base`).toBe(false);
  }
});

test("Premiere connexion : le titre reprend le focus apres autorisation en lot, meme rendu retarde", async ({ page }) => {
  await rendreLent(page);
  await assurerSalarie(page.request);
  await simulerPremiereConnexion(page);
  await page.goto("/utilisateurs");
  await page.getByRole("button", { name: /^Filtres/ }).click();
  await page.getByLabel(CASE_PREMIERE).check();
  const lignes = page.getByRole("table", { name: /Salariés, page affichée/ }).locator("tbody tr");
  await expect(lignes).not.toHaveCount(0);
  await page.getByRole("button", { name: /^Tout cocher/ }).click();
  await page.getByRole("button", { name: BOUTON_PREMIERE }).click();
  const fenetre = page.getByRole("dialog", { name: /Autoriser la première connexion de/ });
  await fenetre.getByRole("button", { name: "Autoriser" }).click();
  await expect(page.getByText(/salariés? autorisés?\./)).toBeVisible();
  await expect(page.locator("#titre-liste-salaries")).toBeFocused();
});

test("Utilisateurs : le titre ne prend pas un focus deja place ailleurs", async ({ page }) => {
  const mat = `ZZ-LT-AIL-${PASSAGE}`;
  const nom = `LtAil${PASSAGE}`;
  const cree = await apiPost(page.request, "/users", { matricule: mat, nom, prenom: "Test", statut: "actif" });
  await page.route(/\/api\/users\/\d+$/, async (route) => {
    if (route.request().method() !== "DELETE") return route.fallback();
    await new Promise((resolve) => setTimeout(resolve, 600));
    await route.fallback();
  });
  try {
    await supprimerFiche(page, mat, nom);
    await expect(page.getByRole("alertdialog")).toHaveCount(0);
    const recherche = page.getByRole("searchbox", { name: "Rechercher un salarié" });
    await recherche.focus();
    await expect(page.getByText(`Fiche de Test ${nom} supprimée.`)).toBeVisible();
    await expect(page.getByRole("row").filter({ hasText: nom })).toHaveCount(0);
    await expect(recherche).toBeFocused();
  } finally {
    expect([200, 204, 404]).toContain((await apiDelete(page.request, `/users/${cree.id}`)).status());
    const restants = await apiGet(page.request, "/users");
    expect(restants.some((u) => u.matricule === mat), `salarie ${mat} laisse en base`).toBe(false);
  }
});

test("Utilisateurs : un echec de suppression garde le focus sur le bouton et affiche l'erreur", async ({ page }) => {
  const mat = `ZZ-LT-ERR-${PASSAGE}`;
  const nom = `LtErr${PASSAGE}`;
  const cree = await apiPost(page.request, "/users", { matricule: mat, nom, prenom: "Test", statut: "actif" });
  await page.route(/\/api\/users\/\d+$/, (route) => (route.request().method() === "DELETE"
    ? route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Suppression impossible pour l'essai" }),
    })
    : route.fallback()));
  try {
    await supprimerFiche(page, mat, nom);
    await expect(page.getByRole("alert").filter({ hasText: "Suppression impossible pour l'essai" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Supprimer le salarié…" })).toBeFocused();
    await expect(page.getByRole("row").filter({ hasText: nom })).toHaveCount(1);
  } finally {
    expect([200, 204, 404]).toContain((await apiDelete(page.request, `/users/${cree.id}`)).status());
    const restants = await apiGet(page.request, "/users");
    expect(restants.some((u) => u.matricule === mat), `salarie ${mat} laisse en base`).toBe(false);
  }
});

test("Personnes : aucun style en ligne dans les ecrans du domaine", async ({ page }) => {
  for (const chemin of ["/utilisateurs", "/entites", "/acces", "/acces?vue=revues", "/revues"]) {
    await page.goto(chemin);
    await expect(page.locator("h1")).toHaveCount(1);
    await page.waitForLoadState("networkidle");
    expect(await page.locator("#contenu [style]").count(), `attribut style dans ${chemin}`).toBe(0);
  }
});
