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

// Domaine Parc (charte Clarte, lot 5) : Materiel (feuille d'ajout et de modification, inspecteur, liste au clavier,
// recherche et filtres dans l'adresse), Renouvellements (horizon segmente, report dans une feuille), Previsions, et aucun
// style en ligne dans les ecrans du domaine (preparation du retrait de 'unsafe-inline'). Lot B2 : Matériel, Renouvellements
// et Prévisions sont les trois vues de la destination Matériel (/materiel?vue=...) ; les anciennes adresses redirigent.
import { expect, test } from "@playwright/test";
import { rendreLent } from "../lib/rendu.js";
import { PASSAGE, apiDelete, apiGet, apiPost } from "../lib/session.js";

const ID_INTERNE = `E2E-PC-${PASSAGE}`;
const SERIE = `SN-E2E-${PASSAGE}`;
const ID_RENOUV = `E2E-REN-${PASSAGE}`;

async function remplirSuggestion(zone, libelle, valeur) {
  const champ = zone.getByRole("combobox", { name: libelle });
  await champ.fill(valeur);
  await champ.press("Tab");  // quitte le champ (ferme la liste de suggestions) sans fermer la feuille
}

async function ouvrirAjout(page) {
  await page.getByRole("button", { name: "Ajouter du matériel…" }).click();
  const feuille = page.getByRole("dialog", { name: "Ajouter du matériel" });
  await expect(feuille).toBeVisible();
  return feuille;
}

async function chercher(page, texte) {
  await page.getByRole("searchbox", { name: "Rechercher" }).fill(texte);
  const ligne = page.getByRole("row").filter({ hasText: ID_INTERNE });
  await expect(ligne).toHaveCount(1);
  return ligne;
}

test("Materiel : ajouter un PC en stock dans la feuille puis le retrouver par la recherche", async ({ page }) => {
  await page.goto("/materiel");
  await expect(page.getByRole("heading", { name: "Matériel", exact: true })).toBeVisible();

  const feuille = await ouvrirAjout(page);
  await expect(feuille.getByRole("combobox", { name: "Type" })).toBeFocused();  // le type, premier champ, a le focus
  await remplirSuggestion(feuille, "Type", "PC portable");
  await feuille.getByLabel("Id interne").fill(ID_INTERNE);
  await feuille.getByLabel("N° de série").fill(SERIE);
  await remplirSuggestion(feuille, "Marque", "Dell");
  await remplirSuggestion(feuille, "Modèle", "Latitude 5550");
  await feuille.getByLabel("Statut").selectOption("stock");
  await feuille.getByRole("button", { name: "Ajouter", exact: true }).click();
  await expect(feuille).toBeHidden();

  const ligne = await chercher(page, SERIE);
  await expect(ligne).toContainText("Latitude 5550");
  await expect(ligne).toContainText("En stock");  // statut en libellé, jamais le code brut
  await expect(ligne.locator(".k-id").first()).toHaveText(ID_INTERNE);  // identifiant en chasse fixe
  await expect(page).toHaveURL(/q=/);  // la recherche est gardee dans l'adresse (lien partageable)

  const enStock = await apiGet(page.request, "/assets?statut=stock");
  const cree = enStock.find((a) => a.identifiant_interne === ID_INTERNE);
  expect(cree, "materiel cree visible par l'API").toBeTruthy();
  expect(cree.numero_serie).toBe(SERIE);
});

test("Materiel : titre d'onglet propre a l'ecran, un seul h1 et un seul bouton principal", async ({ page }) => {
  await page.goto("/materiel");
  await expect(page).toHaveTitle("Matériel - Kikan");
  await expect(page.locator("h1")).toHaveCount(1);
  await expect(page.locator("h1")).toHaveText("Matériel");
  await expect(page.locator("#contenu .k-btn-principal")).toHaveCount(1);
});

test("Materiel : un envoi sans identifiant est refuse par l'interface et par le serveur (regle validee)", async ({ page }) => {
  await page.goto("/materiel");
  const feuille = await ouvrirAjout(page);
  await remplirSuggestion(feuille, "Type", "PC portable");
  await feuille.getByRole("button", { name: "Ajouter", exact: true }).click();
  await expect(feuille.getByRole("alert")).toContainText("Champs obligatoires manquants : numéro de série ou identifiant interne");
  await expect(feuille.getByLabel("Id interne")).toBeFocused();  // premier champ manquant dans l'ordre du formulaire

  const vide = await page.request.post("/api/assets", { headers: { "X-Kikan-Request": "1" }, data: {} });
  expect(vide.status()).toBe(422);
  expect((await vide.json()).detail).toBe("Champs obligatoires manquants : type ; numéro de série ou identifiant interne");
});

test("Materiel : le type vient en premier ; sans type, le focus va sur le type", async ({ page }) => {
  await page.goto("/materiel");
  const feuille = await ouvrirAjout(page);
  const type = feuille.getByRole("combobox", { name: "Type" });
  await expect(feuille.locator("input, select").first()).toHaveAttribute("id", "materiel-type");
  await feuille.getByLabel("N° de série").fill(`SN-SANS-TYPE-${PASSAGE}`);
  // Type vide : le navigateur bloque l'envoi (champ requis) et place lui-meme le focus sur le type.
  await feuille.getByRole("button", { name: "Ajouter", exact: true }).click();
  await expect(type).toBeFocused();
  // Type fait d'espaces : accepte par le navigateur, refuse par le controle de l'interface, focus sur le type.
  await type.fill("   ");
  await feuille.getByLabel("N° de série").focus();
  await feuille.getByRole("button", { name: "Ajouter", exact: true }).click();
  await expect(feuille.getByRole("alert")).toContainText("Champs obligatoires manquants : type");
  await expect(type).toBeFocused();
});

test("Materiel : Echap ferme la feuille et rend le focus au bouton qui l'a ouverte", async ({ page }) => {
  await page.goto("/materiel");
  const feuille = await ouvrirAjout(page);
  await page.keyboard.press("Escape");  // ferme d'abord une liste de suggestions eventuelle
  if (await feuille.isVisible()) await page.keyboard.press("Escape");
  await expect(feuille).toBeHidden();
  await expect(page.getByRole("button", { name: "Ajouter du matériel…" })).toBeFocused();
});

test("Materiel : liste au clavier, inspecteur, modification dans la feuille", async ({ page }) => {
  await page.goto("/materiel");
  const ligne = await chercher(page, SERIE);
  // Entree sur la ligne ouvre l'inspecteur ; le focus va sur son titre.
  await ligne.focus();
  await page.keyboard.press("Enter");
  const inspecteur = page.getByRole("complementary", { name: "Dell Latitude 5550" });
  await expect(inspecteur).toBeVisible();
  await expect(inspecteur.getByRole("heading", { name: "Dell Latitude 5550" })).toBeFocused();
  await expect(inspecteur).toContainText(SERIE);
  await expect(ligne).toHaveAttribute("aria-current", "true");

  // Modifier... ouvre la feuille, focus sur le type ; Echap la ferme et rend le focus a Modifier...
  await inspecteur.getByRole("button", { name: "Modifier…" }).click();
  const feuille = page.getByRole("dialog", { name: new RegExp(`^Modifier PC portable ${ID_INTERNE}`) });
  await expect(feuille).toBeVisible();
  await expect(page.locator("#materiel-type")).toBeFocused();
  await feuille.getByLabel("Notes").fill(`Note ${PASSAGE}`);
  await feuille.getByRole("button", { name: "Enregistrer" }).click();
  await expect(feuille).toBeHidden();
  await expect(inspecteur).toContainText(`Note ${PASSAGE}`);

  // Echap dans l'inspecteur le ferme et rend le focus a la ligne.
  await inspecteur.getByRole("button", { name: "Modifier…" }).focus();
  await page.keyboard.press("Escape");
  await expect(inspecteur).toBeHidden();
  await expect(ligne).toBeFocused();
});

test("Materiel : lien profond ?asset=ID ouvre l'inspecteur du materiel", async ({ page }) => {
  const enStock = await apiGet(page.request, "/assets?statut=stock");
  const cree = enStock.find((a) => a.identifiant_interne === ID_INTERNE);
  await page.goto(`/materiel?asset=${cree.id}`);
  await expect(page.getByRole("complementary", { name: "Dell Latitude 5550" })).toBeVisible();
  await expect(page.locator(`#actif-${cree.id}`)).toHaveAttribute("aria-current", "true");
});

test("Materiel : le filtre des retours en stock est dans la barre de filtres, pas dans la feuille", async ({ page }) => {
  await page.goto("/materiel");
  const feuille = await ouvrirAjout(page);
  await expect(feuille.getByRole("checkbox", { name: /retours en stock/ })).toHaveCount(0);
  await feuille.getByRole("button", { name: "Annuler" }).click();
  const filtre = page.getByRole("region", { name: "Recherche et filtres" }).getByRole("checkbox", { name: /Seulement les retours en stock/ });
  await filtre.click();  // la case suit l'adresse, mise a jour apres la navigation
  await expect(filtre).toBeChecked();
  await expect(page).toHaveURL(/retour=1/);
  await expect(page.getByRole("button", { name: "Retirer le filtre Retours en stock" })).toBeVisible();
});

test("Materiel : la suppression passe par le dialogue commun, Annuler a le focus et Echap le rend", async ({ page }) => {
  await page.goto("/materiel");
  const ligne = await chercher(page, SERIE);
  await ligne.click();
  const inspecteur = page.getByRole("complementary", { name: "Dell Latitude 5550" });
  const supprimer = inspecteur.getByRole("button", { name: "Supprimer…" });
  await supprimer.click();
  const dialogue = page.getByRole("alertdialog", { name: "Supprimer ce matériel ?" });
  await expect(dialogue).toBeVisible();
  await expect(dialogue).toContainText(ID_INTERNE);
  await expect(dialogue.getByRole("button", { name: "Annuler" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(dialogue).toBeHidden();
  await expect(supprimer).toBeFocused();
});

test("Materiel : a 320 px, la liste passe en cartes sans defilement horizontal, en-tetes retires", async ({ page }) => {
  const longue = `SN-${"0123456789ABCDEF".repeat(3)}-${PASSAGE}`;  // n° de serie long, en chasse fixe
  await apiPost(page.request, "/assets", { identifiant_interne: `E2E-LONG-${PASSAGE}`, type: "Écran", marque: "Iiyama", modele: "ProLite XU2493", numero_serie: longue, statut: "stock" });
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto("/materiel");
  await page.getByRole("searchbox", { name: "Rechercher" }).fill(longue);
  await expect(page.getByRole("row").filter({ hasText: longue })).toHaveCount(1);
  await expect(page.getByLabel("Trier par")).toBeVisible();  // les en-tetes de colonnes sont retires : tri par liste
  await expect(page.locator("table thead").first()).toHaveCSS("position", "absolute");  // en-tetes masques visuellement (1 px), toujours dans l'arbre d'accessibilite (20-tableaux-empiles)
  const mesures = await page.evaluate(() => {
    const zone = document.querySelector(".k-defile");
    return { page: document.documentElement.scrollWidth > document.documentElement.clientWidth, liste: zone.scrollWidth > zone.clientWidth };
  });
  expect(mesures.page, "defilement horizontal de la page").toBe(false);
  expect(mesures.liste, "defilement horizontal de la liste").toBe(false);
});

test("Materiel : la suppression en lot exige le mot SUPPRIMER", async ({ page }) => {
  await page.goto("/materiel");
  const ligne = await chercher(page, SERIE);
  await ligne.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Supprimer la sélection…" }).click();
  const fenetre = page.getByRole("alertdialog", { name: /Supprimer 1 matériel/ });
  const confirmer = fenetre.getByRole("button", { name: /Confirmer : supprimer/ });
  await expect(confirmer).toBeDisabled();
  await fenetre.getByRole("textbox").fill("SUPPRIMER");
  await expect(confirmer).toBeEnabled();
  await page.keyboard.press("Escape");  // rien n'est supprime
  await expect(fenetre).toBeHidden();
  await expect(page.getByRole("row").filter({ hasText: ID_INTERNE })).toHaveCount(1);
});

test("Renouvellements : horizon segmente et report d'echeance dans une feuille", async ({ page }) => {
  const dans = new Date();
  dans.setDate(dans.getDate() + 20);
  await apiPost(page.request, "/assets", {
    identifiant_interne: ID_RENOUV, type: "PC portable", marque: "Lenovo", modele: "ThinkPad T14", numero_serie: `SN-REN-${PASSAGE}`,
    statut: "stock", echeance_renouvellement: dans.toISOString().slice(0, 10),
  });
  await page.goto("/renouvellements");
  // Ancienne adresse : redirection vers la vue « À renouveler » de la page Matériel (lot B2).
  await expect(page).toHaveURL(/\/materiel\?vue=renouvellements$/);
  await expect(page.getByRole("heading", { name: "Renouvellements", level: 1 })).toBeVisible();
  const vues = page.getByRole("group", { name: "Vue du parc" });
  await expect(vues.getByRole("button", { name: "À renouveler" })).toHaveAttribute("aria-pressed", "true");
  const horizon = page.getByRole("group", { name: "Horizon" });
  await horizon.getByRole("button", { name: "1 mois" }).click();
  await expect(horizon.getByRole("button", { name: "1 mois" })).toHaveAttribute("aria-pressed", "true");
  const ligne = page.getByRole("row").filter({ hasText: ID_RENOUV });
  await expect(ligne).toContainText(/Dans \d+ j/);

  const reporter = ligne.getByRole("button", { name: "Reporter…" });
  await reporter.click();
  const feuille = page.getByRole("dialog", { name: `Reporter l'échéance de ${ID_RENOUV}` });
  await expect(feuille).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(feuille).toBeHidden();
  await expect(reporter).toBeFocused();

  await reporter.click();
  await feuille.getByLabel("Motif (facultatif)").fill("Matériel encore en bon état");
  await feuille.getByRole("button", { name: "Enregistrer" }).click();
  await expect(feuille).toBeHidden();
  await expect(page.getByText(/Échéance reportée au \d{2}\/\d{2}\/\d{4}/)).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: ID_RENOUV })).toHaveCount(0);  // reportee a 3 mois : hors horizon 1 mois
});

test("Materiel : le titre reprend le focus apres suppression d'une fiche, meme rendu retarde", async ({ page }) => {
  await rendreLent(page);
  const ident = `ZZ-FOCUS-DEL-${PASSAGE}`;
  const cree = await apiPost(page.request, "/assets", {
    identifiant_interne: ident, type: "PC portable", marque: "Dell", modele: `Focus${PASSAGE}`, statut: "stock",
  });
  try {
    await page.goto("/materiel");
    await page.getByRole("searchbox", { name: "Rechercher" }).fill(ident);
    await page.getByRole("row").filter({ hasText: ident }).click();
    const inspecteur = page.getByRole("complementary").filter({ hasText: ident });
    await inspecteur.getByRole("button", { name: "Supprimer…" }).click();
    const dialogue = page.getByRole("alertdialog", { name: "Supprimer ce matériel ?" });
    await dialogue.getByRole("button", { name: "Supprimer", exact: true }).click();
    await expect(page.getByRole("row").filter({ hasText: ident })).toHaveCount(0);
    await expect(page.locator("#titre-liste-materiel")).toBeFocused();
  } finally {
    expect([200, 204, 404]).toContain((await apiDelete(page.request, `/assets/${cree.id}`)).status());
    const restants = await apiGet(page.request, "/assets");
    expect(restants.some((a) => a.identifiant_interne === ident), `materiel ${ident} laisse en base`).toBe(false);
  }
});

test("Materiel : le titre reprend le focus apres suppression en lot, meme rendu retarde", async ({ page }) => {
  await rendreLent(page);
  const ident = `ZZ-FOCUS-LOT-${PASSAGE}`;
  const cree = await apiPost(page.request, "/assets", {
    identifiant_interne: ident, type: "PC portable", marque: "Dell", modele: `FocusLot${PASSAGE}`, statut: "stock",
  });
  try {
    await page.goto("/materiel");
    await page.getByRole("searchbox", { name: "Rechercher" }).fill(ident);
    const ligne = page.getByRole("row").filter({ hasText: ident });
    await ligne.getByRole("checkbox").check();
    await page.getByRole("button", { name: "Supprimer la sélection…" }).click();
    const fenetre = page.getByRole("alertdialog", { name: /Supprimer 1 matériel/ });
    await fenetre.getByRole("textbox").fill("SUPPRIMER");
    await fenetre.getByRole("button", { name: /Confirmer : supprimer/ }).click();
    await expect(page.getByRole("row").filter({ hasText: ident })).toHaveCount(0);
    await expect(page.locator("#titre-liste-materiel")).toBeFocused();
  } finally {
    expect([200, 204, 404]).toContain((await apiDelete(page.request, `/assets/${cree.id}`)).status());
    const restants = await apiGet(page.request, "/assets");
    expect(restants.some((a) => a.identifiant_interne === ident), `materiel ${ident} laisse en base`).toBe(false);
  }
});

test("Renouvellements : le titre reprend le focus apres report, meme rendu retarde", async ({ page }) => {
  await rendreLent(page);
  const ident = `ZZ-FOCUS-REN-${PASSAGE}`;
  const dans = new Date();
  dans.setDate(dans.getDate() + 20);
  const cree = await apiPost(page.request, "/assets", {
    identifiant_interne: ident, type: "PC portable", marque: "Lenovo", modele: "ThinkPad", numero_serie: `ZZ-SN-REN-${PASSAGE}`,
    statut: "stock", echeance_renouvellement: dans.toISOString().slice(0, 10),
  });
  try {
    await page.goto("/renouvellements");
    await expect(page).toHaveURL(/\/materiel\?vue=renouvellements$/);
    await page.getByRole("group", { name: "Horizon" }).getByRole("button", { name: "1 mois" }).click();
    const ligne = page.getByRole("row").filter({ hasText: ident });
    await ligne.getByRole("button", { name: "Reporter…" }).click();
    const feuille = page.getByRole("dialog", { name: `Reporter l'échéance de ${ident}` });
    await feuille.getByRole("button", { name: "Enregistrer" }).click();
    await expect(feuille).toBeHidden();
    await expect(page.getByRole("row").filter({ hasText: ident })).toHaveCount(0);
    await expect(page.locator("#titre-liste-renouvellements")).toBeFocused();
  } finally {
    expect([200, 204, 404]).toContain((await apiDelete(page.request, `/assets/${cree.id}`)).status());
    const restants = await apiGet(page.request, "/assets");
    expect(restants.some((a) => a.identifiant_interne === ident), `materiel ${ident} laisse en base`).toBe(false);
  }
});

test("Parc : aucun style en ligne dans les ecrans du domaine", async ({ page }) => {
  for (const chemin of ["/materiel", "/materiel?vue=renouvellements", "/materiel?vue=previsions", "/besoins", "/renouvellements", "/renouveler", "/previsions"]) {
    await page.goto(chemin);
    await expect(page.locator("h1")).toHaveCount(1);
    await page.waitForLoadState("networkidle");
    expect(await page.locator("#contenu [style]").count(), `attribut style dans ${chemin}`).toBe(0);
  }
});
