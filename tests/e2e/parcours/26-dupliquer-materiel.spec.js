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
import { PASSAGE, apiGet, apiPost } from "../lib/session.js";

// Dupliquer un materiel (issue #554, maquette validee) : saisie des numeros a la douchette, tout ou rien, retour a la liste filtree.
const MODELE = `E2E-DUP-${PASSAGE}`;
const SERIE_MODELE = `SN-E2E-DUP-${PASSAGE}`;
const serie = (n) => `SN-E2E-DUP${n}-${PASSAGE}`;

test("Dupliquer : douchette, refus par ligne (rien n'est cree), puis retour a la liste filtree", async ({ page }) => {
  const modele = await apiPost(page.request, "/assets", {
    type: "PC portable", marque: "ExempleCo", modele: "X1", identifiant_interne: MODELE, numero_serie: SERIE_MODELE,
    date_achat: "2026-03-02", fin_garantie: "2029-03-02", statut: "stock", notes: `Note ${PASSAGE}`,
  });
  await page.goto(`/materiel?asset=${modele.id}`);
  const inspecteur = page.getByRole("complementary", { name: "ExempleCo X1" });
  await inspecteur.getByRole("button", { name: "Dupliquer…" }).click();
  const feuille = page.getByRole("dialog", { name: `Dupliquer ${MODELE}` });
  await expect(feuille).toBeVisible();
  await expect(feuille.getByLabel("Nombre d'exemplaires")).toBeFocused();
  await expect(feuille.getByRole("checkbox", { name: "Copier aussi les notes" })).not.toBeChecked();   // RGPD : decoche par defaut

  await feuille.getByLabel("Nombre d'exemplaires").fill("3");
  await expect(feuille.getByRole("row")).toHaveCount(4);   // en-tete + 3 lignes
  const bouton = feuille.getByRole("button", { name: "Créer les 3 matériels" });
  await expect(bouton).toBeVisible();

  // Douchette : un code puis Entree, le curseur passe a la ligne suivante ; sur la derniere, Entree ne cree rien.
  const serieLigne = (n) => feuille.getByLabel(`N° de série, ligne ${n}`);
  await serieLigne(1).fill(serie(1));
  await serieLigne(1).press("Enter");
  await expect(serieLigne(2)).toBeFocused();
  await serieLigne(2).fill(SERIE_MODELE);   // deja utilise par le modele
  await serieLigne(2).press("Enter");
  await expect(serieLigne(3)).toBeFocused();
  await serieLigne(3).press("Enter");   // derniere ligne, vide : rien ne part
  await expect(feuille).toBeVisible();
  await expect(feuille.getByRole("alert")).toHaveCount(0);

  // Tout ou rien : la ligne 2 (doublon) et la ligne 3 (vide) sont refusees, aucun materiel n'est cree.
  await bouton.click();
  await expect(feuille.getByRole("alert")).toContainText("2 lignes à corriger");
  await expect(feuille).toContainText(`Déjà utilisé par ${MODELE}.`);
  await expect(feuille).toContainText("Saisissez un n° de série ou un id interne.");
  await expect(serieLigne(2)).toHaveAttribute("aria-invalid", "true");
  await expect(serieLigne(2)).toBeFocused();   // focus sur la premiere ligne a corriger
  const apres = await apiGet(page.request, "/assets");
  expect(apres.filter((a) => (a.numero_serie || "").includes(`DUP1-${PASSAGE}`))).toHaveLength(0);

  // Corrections : succes, retour a la liste filtree sur les 3 nouveaux materiels.
  await serieLigne(2).fill(serie(2));
  await expect(serieLigne(2)).not.toHaveAttribute("aria-invalid", "true");
  await serieLigne(3).fill(serie(3));
  await feuille.getByRole("checkbox", { name: "Copier aussi les notes" }).check();
  await bouton.click();
  await expect(feuille).toBeHidden();
  await expect(page).toHaveURL(/nouveaux=\d+%2C\d+%2C\d+/);
  await expect(page.getByRole("button", { name: "Retirer le filtre Nouveaux matériels (3)" })).toBeVisible();
  const tableau = page.getByRole("table", { name: /Matériel, page affichée/ });
  await expect(tableau.locator("tbody tr")).toHaveCount(3);
  await expect(tableau).toContainText(serie(1));

  const crees = (await apiGet(page.request, "/assets")).filter((a) => [serie(1), serie(2), serie(3)].includes(a.numero_serie));
  expect(crees).toHaveLength(3);
  for (const c of crees) {
    expect([c.type, c.marque, c.modele, c.statut, c.date_achat, c.fin_garantie]).toEqual(["PC portable", "ExempleCo", "X1", "stock", "2026-03-02", "2029-03-02"]);
    expect(c.notes).toBe(`Note ${PASSAGE}`);
    expect(c.id_externe ?? null).toBeNull();
  }
});

test("Dupliquer : le nombre d'exemplaires reste entre 1 et 50, Annuler ferme sans rien creer", async ({ page }) => {
  const modele = await apiPost(page.request, "/assets", {
    type: "PC portable", marque: "ExempleCo", modele: "X1", identifiant_interne: `${MODELE}-B`, numero_serie: `${SERIE_MODELE}-B`, statut: "stock",
  });
  await page.goto(`/materiel?asset=${modele.id}`);
  await page.getByRole("complementary").getByRole("button", { name: "Dupliquer…" }).click();
  const feuille = page.getByRole("dialog", { name: `Dupliquer ${MODELE}-B` });
  await feuille.getByLabel("Nombre d'exemplaires").fill("99");
  await expect(feuille.getByRole("row")).toHaveCount(51);   // plafonne a 50 lignes
  await feuille.getByLabel("Nombre d'exemplaires").fill("0");
  await expect(feuille.getByRole("row")).toHaveCount(2);    // au moins une ligne
  await feuille.getByRole("button", { name: "Annuler" }).click();
  await expect(feuille).toBeHidden();
});

test("Dupliquer par un assistant sous carte : case dediee, simulation, validation et notes non copiees", async ({ page, playwright }) => {
  const modele = await apiPost(page.request, "/assets", {
    type: "PC portable", marque: "ExempleCo", modele: "X1",
    identifiant_interne: `ZZ-TEST-MOD-${PASSAGE}`, numero_serie: `ZZ-TEST-SN-MOD-${PASSAGE}`,
    date_achat: "2026-03-02", fin_garantie: "2029-03-02", statut: "stock", notes: `Note confidentielle ${PASSAGE}`,
  });

  // 1. La nouvelle case materiel_duplication est presente dans Parametrage > Jetons, decochee par defaut dans Assistant parc.
  await page.goto("/parametres");
  await page.getByRole("tab", { name: "Jetons et assistant" }).click();
  await page.getByRole("navigation", { name: "Sections du paramétrage" }).getByRole("link", { name: "Intégrations", exact: true }).click();
  await page.getByRole("button", { name: "Nouveau jeton…" }).click();
  const feuilleJeton = page.getByRole("dialog", { name: "Nouveau jeton" });
  await feuilleJeton.getByLabel("Nom du jeton").fill(`Assistant parc ${PASSAGE}`);
  await feuilleJeton.getByRole("button", { name: "Suivant" }).click();
  await feuilleJeton.getByLabel("Toute l'organisation").check();
  await feuilleJeton.getByRole("button", { name: "Suivant" }).click();
  await feuilleJeton.locator("details.k-acc-droits > summary").click();
  await feuilleJeton.locator("details.k-droits-dom > summary", { hasText: "Matériel" }).click();
  const caseDup = feuilleJeton.getByRole("checkbox", { name: /Dupliquer du matériel/i });
  await expect(caseDup).toBeVisible();
  await expect(caseDup).not.toBeChecked();

  // 2. Jeton assistant avec materiel_duplication + delegation + simulation ?dry_run=true -> 202 + carte unique.
  const jeton = await apiPost(page.request, "/integrations/tokens", {
    nom: `Assistant dup ${PASSAGE}`, source: "e2e-dup-assistant", droits: ["materiel_duplication"],
    portee_globale: true, mode_strict: true, jours: 1, usage: "assistant", roles_delegants: ["informatique"],
  });
  const delegation = await apiPost(page.request, "/delegations", { token_id: jeton.id });
  const externe = await playwright.request.newContext({ baseURL: test.info().project.use.baseURL, ignoreHTTPSErrors: true });
  let conf;
  try {
    const r = await externe.post(`/api/v1/materiel/${modele.id}/duplication?dry_run=true`, {
      headers: { Authorization: `Bearer ${jeton.jeton}`, "X-Kikan-Delegation": delegation.delegation },
      data: {
        exemplaires: [
          { numero_serie: `ZZ-TEST-A1-${PASSAGE}`, identifiant_interne: `ZZ-TEST-PC1-${PASSAGE}` },
          { numero_serie: `ZZ-TEST-A2-${PASSAGE}`, identifiant_interne: `ZZ-TEST-PC2-${PASSAGE}` },
        ],
        copier_notes: false,
      },
    });
    expect(r.status()).toBe(202);
    const corps = await r.json();
    expect(corps.nb_exemplaires).toBe(2);
    conf = corps.confirmation;
  } finally {
    await externe.dispose();
  }

  // 3. Carte de confirmation rendue par Kikan : modele, Notes copiees : non, statut stock, exemplaires, validation.
  await page.goto(`/confirmations/${conf.id}`);
  const carte = page.locator("section.carte-kikan");
  await expect(carte).toContainText("Récapitulatif Kikan - Duplication d'un matériel");
  await expect(carte).toContainText(`ZZ-TEST-MOD-${PASSAGE}`);
  await expect(carte).toContainText("Notes copiées");
  await expect(carte).toContainText(`ZZ-TEST-A1-${PASSAGE} / ZZ-TEST-PC1-${PASSAGE}`);
  await expect(carte).toContainText(`ZZ-TEST-A2-${PASSAGE} / ZZ-TEST-PC2-${PASSAGE}`);

  await carte.getByRole("button", { name: "Valider et dupliquer le matériel" }).click();
  await expect(carte).toHaveAttribute("data-statut", "validee");
  await expect(carte).toContainText(/Matériel dupliqué : référence Kikan \d+/);

  const crees = (await apiGet(page.request, "/assets")).filter((a) =>
    [`ZZ-TEST-A1-${PASSAGE}`, `ZZ-TEST-A2-${PASSAGE}`].includes(a.numero_serie)
  );
  expect(crees).toHaveLength(2);
  for (const c of crees) {
    expect(c.statut).toBe("stock");
    expect(c.notes ?? null).toBeNull();
  }
});

test("Dupliquer par un assistant : carte complete jusqu'a 50 exemplaires sans troncature ni fuite 202", async ({ page, playwright }) => {
  const modele = await apiPost(page.request, "/assets", {
    type: "PC portable", marque: "ZZ-TEST-MARQUE", modele: "ZZ-TEST-X50",
    identifiant_interne: `ZZ-TEST-MOD50-${PASSAGE}`, numero_serie: `ZZ-TEST-SN-MOD50-${PASSAGE}`,
    date_achat: "2026-03-02", fin_garantie: "2029-03-02", statut: "stock",
  });
  const jeton = await apiPost(page.request, "/integrations/tokens", {
    nom: `Assistant dup 50 ${PASSAGE}`, source: "e2e-dup-50", droits: ["materiel_duplication"],
    portee_globale: true, mode_strict: true, jours: 1, usage: "assistant", roles_delegants: ["informatique"],
  });
  const delegation = await apiPost(page.request, "/delegations", { token_id: jeton.id });
  const exemplaires = Array.from({ length: 50 }, (_, idx) => {
    const n = String(idx + 1).padStart(2, "0");
    return { numero_serie: `ZZ-TEST-50-${n}-${PASSAGE}`, identifiant_interne: `ZZ-TEST-PC50-${n}-${PASSAGE}` };
  });
  const externe = await playwright.request.newContext({ baseURL: test.info().project.use.baseURL, ignoreHTTPSErrors: true });
  let conf;
  try {
    const r = await externe.post(`/api/v1/materiel/${modele.id}/duplication?dry_run=true`, {
      headers: { Authorization: `Bearer ${jeton.jeton}`, "X-Kikan-Delegation": delegation.delegation },
      data: { exemplaires, copier_notes: false },
    });
    expect(r.status()).toBe(202);
    const corps = await r.json();
    const brut = JSON.stringify(corps);
    expect(brut).not.toContain("ZZ-TEST-MARQUE");
    expect(brut).not.toContain("ZZ-TEST-X50");
    expect(brut).not.toContain(`ZZ-TEST-MOD50-${PASSAGE}`);
    expect(brut).not.toContain("2026-03-02");
    expect(brut).not.toContain("2029-03-02");
    conf = corps.confirmation;
  } finally {
    await externe.dispose();
  }

  await page.goto(`/confirmations/${conf.id}`);
  const carte = page.locator("section.carte-kikan");
  await expect(carte).toContainText(`ZZ-TEST-MOD50-${PASSAGE}`);
  await expect(carte).toContainText("ZZ-TEST-MARQUE");
  await expect(carte).toContainText("ZZ-TEST-X50");
  await expect(carte).toContainText("Exemplaire #1");
  await expect(carte).toContainText("Exemplaire #25");
  await expect(carte).toContainText("Exemplaire #26");
  await expect(carte).toContainText("Exemplaire #50");
  await expect(carte).toContainText(`ZZ-TEST-50-50-${PASSAGE} / ZZ-TEST-PC50-50-${PASSAGE}`);
  await expect(carte).not.toContainText("autres");
});
