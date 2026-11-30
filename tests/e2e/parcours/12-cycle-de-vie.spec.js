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

// Domaine Cycle de vie (charte Clarte, lot 5) : Remises (feuille de creation, ouverte d'office par ?user=), Sorties (feuille
// de declaration), parcours de depart en frise (cloture et constat de non-restitution dans des feuilles), parcours
// d'arrivee, Chartes (feuille de depot) et aucun style en ligne dans les ecrans du domaine. Donnees fictives, suffixe
// propre au passage ; chaque test cree ses salaries pour pouvoir etre rejoue seul.
import { expect, test } from "@playwright/test";
import { PASSAGE, apiPost } from "../lib/session.js";

let compteur = 0;

async function salarie(request, prenom, complement = {}) {
  compteur += 1;
  const n = `${PASSAGE}${compteur}`;
  return apiPost(request, "/users", {
    nom: `Cycle${n}`, prenom, matricule: `E2E-CV-${n}`, email: `${prenom.toLowerCase()}.cycle${n.toLowerCase()}@exemple.test`, ...complement,
  });
}

async function materielRemis(request, u) {
  compteur += 1;
  const serie = `SN-CV-${PASSAGE}${compteur}`;
  const a = await apiPost(request, "/assets", {
    identifiant_interne: `E2E-CV-${PASSAGE}${compteur}`, type: "PC portable", marque: "Marque fictive", modele: "Modèle 14", numero_serie: serie, statut: "stock",
  });
  const remise = await apiPost(request, "/assignments", { user_id: u.id, asset_ids: [a.id], cree_par: "informatique", sans_charte: true });
  return { asset: a, remise, serie };
}

test("Remises : un seul h1, une seule action principale, feuille ouverte d'office par ?user=", async ({ page }) => {
  const u = await salarie(page.request, "Ines");
  await page.goto("/remises");
  await expect(page).toHaveTitle("Remises - Kikan");
  await expect(page.locator("h1")).toHaveText("Remises de matériel");
  await expect(page.locator("#contenu .k-btn-principal")).toHaveCount(1);

  await page.goto(`/remises?user=${u.id}`);
  const feuille = page.getByRole("dialog", { name: "Nouvelle remise" });
  await expect(feuille).toBeVisible();
  await expect(feuille.getByRole("combobox", { name: /^Salarié/ })).toHaveValue(String(u.id));
  // Sans materiel coche : message dans la feuille, rien n'est cree.
  await feuille.getByRole("button", { name: "Créer l'affectation" }).click();
  await expect(feuille.getByRole("alert")).toContainText("au moins un matériel");
  await page.keyboard.press("Escape");
  await expect(feuille).toBeHidden();

  // Identifiant mal forme ou inconnu : parametre ignore sans message, la feuille reste fermee une fois la liste chargee.
  for (const p of ["abc", `${u.id}.0`, "999999999"]) {
    const listeChargee = page.waitForResponse((r) => r.request().method() === "GET" && /\/assignments$/.test(new URL(r.url()).pathname));
    await page.goto(`/remises?user=${p}`);
    await listeChargee;
    await expect(page.getByRole("status", { name: "Chargement des remises" })).toHaveCount(0);
    await expect(page.getByRole("dialog", { name: "Nouvelle remise" })).toHaveCount(0);
    await expect(page.getByRole("alert").filter({ hasText: /[^\s]/ })).toHaveCount(0);
  }
});

test("Sorties : déclarer un départ dans la feuille, puis clôturer le parcours sans matériel", async ({ page }) => {
  const u = await salarie(page.request, "Theo");
  const nom = `${u.prenom} ${u.nom}`;
  await page.goto("/sorties");
  await expect(page.locator("h1")).toHaveText("Sorties et restitutions");
  await page.getByRole("button", { name: "Déclarer un départ…" }).click();
  const feuille = page.getByRole("dialog", { name: "Déclarer un départ" });
  await feuille.getByRole("combobox", { name: "Salarié" }).selectOption({ label: nom });
  await feuille.getByLabel("Date de sortie").fill("2099-12-31");
  await feuille.getByRole("button", { name: "Enregistrer le départ" }).click();
  await expect(feuille).toBeHidden();

  const ligne = page.getByRole("row").filter({ hasText: nom });
  await expect(ligne).toContainText("31/12/2099");
  await expect(ligne).toContainText("Tout est rendu");
  await ligne.getByRole("link", { name: "Suivre le parcours" }).click();

  await expect(page).toHaveURL(new RegExp(`/depart/${u.id}$`));
  await expect(page.locator("h1")).toHaveText(`Départ de ${nom}`);
  await expect(page.getByText("Sortie prévue le 31/12/2099")).toBeVisible();
  await expect(page.getByRole("list", { name: "Avancement du parcours" })).toBeVisible();
  await expect(page.getByText(/étapes? sur \d+ (est|sont) faites?\./)).toBeVisible();
  const prochaine = page.getByRole("region", { name: "Prochaine action" });
  await prochaine.getByRole("button", { name: "Clôturer le départ…" }).click();

  const cloture = page.getByRole("dialog", { name: `Clôturer le départ de ${nom} ?` });
  await expect(cloture).toBeVisible();
  await cloture.getByRole("button", { name: "Annuler" }).click();
  await expect(cloture).toBeHidden();
  await expect(prochaine.getByRole("button", { name: "Clôturer le départ…" })).toBeFocused();  // focus rendu
  await prochaine.getByRole("button", { name: "Clôturer le départ…" }).click();
  await cloture.getByRole("button", { name: "Clôturer le départ" }).click();
  await expect(cloture).toBeHidden();
  await expect(page.locator(".k-entete-parcours .k-badge").first()).toHaveText("Sorti");
  await expect(page.getByText("Le parcours est terminé")).toBeVisible();
});

test("Parcours de départ : constat de non-restitution dans une feuille (informatique)", async ({ page }) => {
  const u = await salarie(page.request, "Lina");
  const { serie } = await materielRemis(page.request, u);
  await apiPost(page.request, `/lifecycle/depart/${u.id}`, { date_sortie: "2099-12-31" });

  await page.goto(`/depart/${u.id}`);
  await expect(page.locator(".k-entete-parcours .k-badge").first()).toHaveText("En départ");
  const aRecuperer = page.getByRole("table", { name: "Matériel à récupérer" });
  await expect(aRecuperer.locator(".k-id").first()).toHaveText(serie);  // identifiant en chasse fixe

  const ouvrir = page.getByRole("button", { name: "Constater une non-restitution…" });
  await ouvrir.click();
  const feuille = page.getByRole("dialog", { name: "Constater une non-restitution" });
  const valider = feuille.getByRole("button", { name: "Valider le constat" });
  await expect(valider).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(feuille).toBeHidden();
  await expect(ouvrir).toBeFocused();

  await ouvrir.click();
  await feuille.getByRole("checkbox", { name: new RegExp(serie) }).check();
  await feuille.getByRole("combobox", { name: "Motif de non-restitution" }).selectOption("perte");
  await expect(feuille.getByText(/statut Sorti avec réserve/)).toBeVisible();
  await expect(valider).toBeDisabled();  // confirmation explicite encore manquante
  await feuille.getByRole("checkbox", { name: /Je confirme le constat/ }).check();
  await valider.click();
  await expect(feuille).toBeHidden();
  const nonRestitues = page.getByRole("table", { name: "Matériel non restitué" });
  await expect(nonRestitues).toContainText("Perte signalée");
  await expect(nonRestitues).toContainText("Non restitué");
});

test("Parcours d'arrivée : en-tête, frise et matériel demandé", async ({ page }) => {
  const u = await salarie(page.request, "Noe", { statut: "prevu", date_arrivee: "2099-01-04" });
  await page.goto(`/arrivee/${u.id}`);
  await expect(page.locator("h1")).toHaveText(`Arrivée de ${u.prenom} ${u.nom}`);
  await expect(page.getByText("Arrivée le 04/01/2099")).toBeVisible();
  await expect(page.locator(".k-surtitre .k-id")).toHaveText(u.matricule);
  const frise = page.getByRole("list", { name: "Avancement du parcours" });
  await expect(frise.locator("li[aria-current=step]")).toHaveCount(1);
  // Detail de l'etape « Fiche créée » : le libelle du statut, pas son code.
  await expect(frise.locator("li").first()).toContainText("Prévu");
  await expect(frise).not.toContainText("prevu");
  await expect(page.getByText("Aucun besoin saisi pour ce salarié.")).toBeVisible();
});

test("Chartes : feuille de dépôt, fichier exigé avant tout envoi", async ({ page }) => {
  await page.goto("/chartes");
  await expect(page.locator("h1")).toHaveText("Chartes informatiques");
  await page.getByRole("button", { name: "Déposer une charte…" }).click();
  const feuille = page.getByRole("dialog", { name: "Déposer une charte" });
  await expect(feuille.getByRole("textbox", { name: "Titre" })).toHaveValue("Charte informatique");
  await feuille.getByRole("button", { name: "Déposer" }).click();
  await expect(feuille.getByRole("alert")).toContainText("Choisissez un fichier");
  await page.keyboard.press("Escape");
  await expect(feuille).toBeHidden();
});

test("Cycle de vie : aucun style en ligne dans les écrans du domaine", async ({ page }) => {
  const u = await salarie(page.request, "Sam");
  const { remise } = await materielRemis(page.request, u);
  const partant = await salarie(page.request, "Eva");
  await apiPost(page.request, `/lifecycle/depart/${partant.id}`, { date_sortie: "2099-12-31" });
  for (const chemin of ["/remises", "/sorties", "/chartes", `/depart/${partant.id}`, `/arrivee/${u.id}`, `/signer/remise/${remise.id}`]) {
    await page.goto(chemin);
    await expect(page.locator("h1")).toHaveCount(1);
    await page.waitForLoadState("networkidle");
    expect(await page.locator("#contenu [style]").count(), `attribut style dans ${chemin}`).toBe(0);
  }
});

test("Cycle de vie : à 320 px, ni la page ni les listes ne défilent horizontalement", async ({ page }) => {
  const u = await salarie(page.request, "Jade");
  const { remise } = await materielRemis(page.request, u);
  await apiPost(page.request, `/lifecycle/depart/${u.id}`, { date_sortie: "2099-12-31" });
  await page.setViewportSize({ width: 320, height: 800 });
  for (const chemin of ["/remises", "/sorties", "/chartes", `/depart/${u.id}`, `/arrivee/${u.id}`, `/signer/remise/${remise.id}`]) {
    await page.goto(chemin);
    await expect(page.locator("h1")).toHaveCount(1);
    await page.waitForLoadState("networkidle");
    const mesures = await page.evaluate(() => ({
      page: document.documentElement.scrollWidth > document.documentElement.clientWidth,
      listes: [...document.querySelectorAll("#contenu .k-defile")].filter((z) => z.scrollWidth > z.clientWidth).length,
    }));
    expect(mesures.page, `défilement horizontal de la page ${chemin}`).toBe(false);
    expect(mesures.listes, `liste qui défile horizontalement dans ${chemin}`).toBe(0);
  }
});
