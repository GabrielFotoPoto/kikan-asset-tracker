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

// Texte de la charte lisible en plus des images (lot P5-1, RGAA 1.1 et 1.8). Test de non-regression du constat D1
// (docs/AUDIT-RGAA-CONSTAT-D1.md) : avant le lot, l'arbre d'accessibilite de /signer/remise/:id et de /renouveler ne
// contenait que « img "Charte, page N sur M" », sans les phrases de la charte (alpha=false beta=false). Le texte est
// ouvert au clavier (Entree) sur le bloc natif <details>, puis on lit l'arbre d'accessibilite de la page entiere.
// Chartes fictives DEMO-*, une entite par test (aucune charte globale : les autres parcours ne sont pas touches).
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { PASSAGE, apiPost } from "../lib/session.js";
import { TYPES, deposerCharte, docxFictif, pdfFictif } from "../lib/chartesFictives.js";

const ALPHA = "DEMO-ALPHA Verrouiller le poste.";
const BETA = "DEMO-BETA Ranger le materiel.";
const TITRE_BLOC = "Texte de la charte (aide à la lecture)";
let compteur = 0;

const FORMATS = {
  pdf: { nom: "charte-demo.pdf", type: TYPES.pdf, contenu: () => pdfFictif([[ALPHA], [BETA]]), pages: 2 },
  docx: {
    nom: "charte-demo.docx", type: TYPES.docx, pages: 1,
    contenu: () => docxFictif({ alpha: ALPHA, beta: BETA, item: "DEMO-ITEM-LISTE", cellule: "DEMO-CELLULE" }),
  },
};

// Entite, salarie et materiel fictifs ; la charte est deposee pour cette entite seulement.
async function contexte(request, format, { titre = "DEMO charte", contenu } = {}) {
  compteur += 1;
  const n = `${PASSAGE}${compteur}`;
  const entite = await apiPost(request, "/entites", { code: `E2E-TX-${n}`, nom: `DEMO Texte ${n}` });
  const fmt = FORMATS[format];
  const depot = await deposerCharte(request, {
    entiteId: entite.id, nom: fmt.nom, type: fmt.type, contenu: contenu || fmt.contenu(), titre: `${titre} ${n}`,
  });
  const salarie = await apiPost(request, "/users", {
    nom: `Texte${n}`, prenom: "Lea", matricule: `E2E-TX-${n}`, email: `lea.texte${n.toLowerCase()}@exemple.test`, entite_id: entite.id,
  });
  const serie = (suffixe) => `SN-TX-${n}${suffixe}`;
  const materiel = async (suffixe) => apiPost(request, "/assets", {
    identifiant_interne: `E2E-TX-${n}${suffixe}`, type: "PC portable", marque: "Marque fictive", modele: "Modèle 14",
    numero_serie: serie(suffixe), statut: "stock",
  });
  return { n, entite, depot, salarie, materiel, serie };
}

async function signerALaSouris(page) {
  const cadre = await page.getByLabel("Zone de signature").boundingBox();
  const x0 = cadre.x + cadre.width * 0.15;
  const y0 = cadre.y + cadre.height * 0.6;
  await page.mouse.move(x0, y0);
  await page.mouse.down();
  for (let i = 1; i <= 24; i += 1) await page.mouse.move(x0 + i * cadre.width * 0.028, y0 - Math.sin(i / 3) * cadre.height * 0.25);
  await page.mouse.up();
}

// Atteint le resume du bloc par la touche Tab depuis la zone des pages (comme au clavier : focus visible attendu).
async function atteindreResume(page) {
  const resume = page.locator("details.k-charte-texte-bloc > summary");
  await page.getByRole("region", { name: "Pages de la charte, défilable" }).focus();
  await page.keyboard.press("Tab");
  await expect(resume).toBeFocused();
  return resume;
}

// Ouvre le bloc au clavier (Entree sur le resume), attend le texte et rend l'arbre d'accessibilite de la page entiere.
async function ouvrirTexteAuClavier(page) {
  const resume = await atteindreResume(page);
  expect(await resume.evaluate((el) => el.matches(":focus-visible")), "focus visible sur le resume").toBe(true);
  await page.keyboard.press("Enter");
  await expect(page.locator("details.k-charte-texte-bloc")).toHaveAttribute("open", "");
  await expect(page.getByRole("region", { name: /^Texte de la charte, page 1$/ })).toBeVisible();
  return page.locator("body").ariaSnapshot();
}

async function attendreImages(page, nb) {
  const images = page.locator(".k-visionneuse img");
  await expect(images).toHaveCount(nb);
  await expect.poll(() => images.evaluateAll((l) => l.every((i) => i.complete && i.naturalWidth > 0))).toBe(true);
}

async function sansDefilementHorizontal(page) {
  await page.setViewportSize({ width: 320, height: 800 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
}

// Un salarie qui detient un materiel : remise sans charte creee par l'API, signee a la souris.
async function salarieAvecMateriel(page, ctx) {
  const ancien = await ctx.materiel("A");
  const remise = await apiPost(page.request, "/assignments", { user_id: ctx.salarie.id, asset_ids: [ancien.id], cree_par: "informatique", sans_charte: true });
  await page.goto(`/signer/remise/${remise.id}`);
  await page.getByRole("checkbox", { name: /Je reconnais avoir reçu le matériel/ }).check();
  await signerALaSouris(page);
  await page.getByRole("button", { name: "Valider et signer" }).click();
  await expect(page.getByRole("heading", { name: "Document signé et scellé" })).toBeVisible({ timeout: 30_000 });
}

for (const [format, fmt] of Object.entries(FORMATS)) {
  test(`D1 (${format}) : /signer/remise/:id, le texte de la charte est dans l'arbre d'accessibilité`, async ({ page }) => {
    const ctx = await contexte(page.request, format);
    const nouveau = await ctx.materiel("N");
    const remise = await apiPost(page.request, "/assignments", { user_id: ctx.salarie.id, asset_ids: [nouveau.id], cree_par: "informatique" });
    await page.goto(`/signer/remise/${remise.id}`);
    await attendreImages(page, fmt.pages);

    // Avant ouverture : rien d'affiche, les images gardent leur nom court.
    await expect(page.getByRole("region", { name: /^Texte de la charte, page/ })).toHaveCount(0);
    const avant = await page.locator("body").ariaSnapshot();
    expect(avant).toContain('img "Charte, page 1 sur ' + fmt.pages + '"');
    expect(avant.includes("DEMO-ALPHA"), "texte absent tant que le bloc est ferme").toBe(false);

    const arbre = await ouvrirTexteAuClavier(page);
    expect(`alpha=${arbre.includes("DEMO-ALPHA")} beta=${arbre.includes("DEMO-BETA")}`).toBe("alpha=true beta=true");
    expect(arbre).toContain("Le document signé est le PDF de la charte");
    expect(arbre).toMatch(/img "Charte, page 1 sur \d+\. Texte de cette page : voir la zone « Texte de la charte » sous les pages\."/);
    if (format === "docx") {
      expect(arbre).toContain("DEMO-ITEM-LISTE");
      expect(arbre).toContain("DEMO-CELLULE");
    }
    await expect(page.locator("details.k-charte-texte-bloc[open]")).toHaveCount(1);
    await sansDefilementHorizontal(page);
  });

  test(`D1 (${format}) : /renouveler, le texte de la charte est dans l'arbre d'accessibilité`, async ({ page }) => {
    const ctx = await contexte(page.request, format);
    await salarieAvecMateriel(page, ctx);
    const remplacant = await ctx.materiel("N");

    await page.goto("/renouveler");
    await page.getByRole("combobox", { name: "Salarié en poste" }).selectOption({ label: `Lea Texte${ctx.n} (E2E-TX-${ctx.n})` });
    await page.locator("section", { has: page.locator("#titre-a-recuperer") }).getByRole("checkbox").first().check();
    await page.getByLabel("Rechercher dans le matériel en stock").fill(remplacant.numero_serie);
    await page.getByRole("checkbox", { name: new RegExp(remplacant.numero_serie) }).check();
    await page.getByRole("checkbox", { name: /Joindre la charte informatique/ }).check();
    await page.getByRole("button", { name: "Continuer vers la signature" }).click();
    await attendreImages(page, fmt.pages);

    const arbre = await ouvrirTexteAuClavier(page);
    expect(`alpha=${arbre.includes("DEMO-ALPHA")} beta=${arbre.includes("DEMO-BETA")}`).toBe("alpha=true beta=true");
    await sansDefilementHorizontal(page);
  });
}

test("D1 : apercu de /chartes (Paramétrage), le texte est lisible et le bloc se rouvre sans nouvel appel inutile", async ({ page }) => {
  const ctx = await contexte(page.request, "pdf");
  await page.goto("/chartes");
  await page.getByRole("button", { name: new RegExp(`^Aperçu de la charte .*${ctx.entite.nom}`) }).click();
  await attendreImages(page, 2);
  let appels = 0;
  page.on("request", (r) => { if (r.url().includes(`/policies/${ctx.depot.id}/texte`)) appels += 1; });
  const arbre = await ouvrirTexteAuClavier(page);
  expect(`alpha=${arbre.includes("DEMO-ALPHA")} beta=${arbre.includes("DEMO-BETA")}`).toBe("alpha=true beta=true");
  expect(arbre).toContain("Empreinte du document : " + ctx.depot.sha256.slice(0, 12));
  const resume = page.locator("details.k-charte-texte-bloc > summary");
  await resume.press("Enter");  // fermer
  await resume.press("Enter");  // rouvrir
  expect(appels, "le texte n'est demande qu'a la premiere ouverture").toBe(1);
});

test("Texte : une charte dont le texte contient du HTML s'affiche littéralement, sans nœud créé", async ({ page }) => {
  const hostile = ["<img src=x onerror=alert(1)>", "<script>alert(1)</script>", "DEMO-HTML fin de page."];
  const ctx = await contexte(page.request, "pdf", { contenu: pdfFictif([hostile]) });
  const alertes = [];
  page.on("dialog", (d) => { alertes.push(d.message()); d.dismiss(); });
  const nouveau = await ctx.materiel("N");
  const remise = await apiPost(page.request, "/assignments", { user_id: ctx.salarie.id, asset_ids: [nouveau.id], cree_par: "informatique" });
  await page.goto(`/signer/remise/${remise.id}`);
  await attendreImages(page, 1);
  await ouvrirTexteAuClavier(page);
  const zone = page.getByRole("region", { name: "Texte de la charte, page 1" });
  await expect(zone).toContainText("<img src=x onerror=alert(1)>");
  await expect(zone).toContainText("<script>alert(1)</script>");
  expect(await zone.evaluate((el) => el.children.length), "aucun element enfant : texte seulement").toBe(0);
  expect(await page.locator("#contenu script, #contenu img[onerror]").count()).toBe(0);
  expect(alertes).toEqual([]);
});

test("Texte : un PDF sans couche texte avertit au dépôt et affiche « texte non disponible »", async ({ page }) => {
  const ctx = await contexte(page.request, "pdf", { contenu: pdfFictif([null]) });
  expect(ctx.depot.avertissement).toContain("ne contient pas de texte sélectionnable");
  const nouveau = await ctx.materiel("N");
  const remise = await apiPost(page.request, "/assignments", { user_id: ctx.salarie.id, asset_ids: [nouveau.id], cree_par: "informatique" });
  await page.goto(`/signer/remise/${remise.id}`);
  await attendreImages(page, 1);
  await atteindreResume(page);
  await page.keyboard.press("Enter");
  await expect(page.getByText("Le texte n'est pas disponible")).toBeVisible();
  await expect(page.getByRole("region", { name: /^Texte de la charte, page/ })).toHaveCount(0);
  // Le nom des images reste le nom court : aucun renvoi vers un texte qui n'existe pas.
  expect(await page.locator("body").ariaSnapshot()).toContain('img "Charte, page 1 sur 1"');
});

test("Texte : l'avertissement de dépôt s'affiche dans l'écran Chartes, sans bloquer", async ({ page }) => {
  compteur += 1;
  const entite = await apiPost(page.request, "/entites", { code: `E2E-TXD-${PASSAGE}${compteur}`, nom: `DEMO Depot ${PASSAGE}${compteur}` });
  await page.goto("/chartes");
  await page.getByRole("button", { name: "Déposer une charte…" }).click();
  const feuille = page.getByRole("dialog", { name: "Déposer une charte" });
  await feuille.getByRole("combobox", { name: "Portée" }).selectOption({ label: `Entité : ${entite.nom}` });
  await feuille.getByLabel(/^Fichier/).setInputFiles({ name: "scan-demo.pdf", mimeType: TYPES.pdf, buffer: pdfFictif([null]) });
  await feuille.getByRole("button", { name: "Déposer" }).click();
  await expect(page.getByText(/Charte déposée/)).toContainText("Ce PDF ne contient pas de texte sélectionnable");
});

for (const theme of ["light", "dark"]) {
  test(`Texte : aucune violation axe dans la visionneuse et le bloc de texte (thème ${theme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: theme });
    const ctx = await contexte(page.request, "pdf");
    const nouveau = await ctx.materiel("N");
    const remise = await apiPost(page.request, "/assignments", { user_id: ctx.salarie.id, asset_ids: [nouveau.id], cree_par: "informatique" });
    await page.goto(`/signer/remise/${remise.id}`);
    await attendreImages(page, 2);
    await ouvrirTexteAuClavier(page);
    const resultat = await new AxeBuilder({ page }).include(".k-visionneuse").include(".k-charte-texte-bloc")
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    expect(resultat.violations.map((v) => `${v.id} (${v.nodes.length})`)).toEqual([]);
  });
}

test("Texte : le bloc a le titre prévu et reste fermé par défaut", async ({ page }) => {
  const ctx = await contexte(page.request, "pdf");
  await page.goto("/chartes");
  await page.getByRole("button", { name: new RegExp(`^Aperçu de la charte .*${ctx.entite.nom}`) }).click();
  await expect(page.getByText(TITRE_BLOC)).toBeVisible();
  await expect(page.locator("details.k-charte-texte-bloc")).not.toHaveAttribute("open", "");
});
