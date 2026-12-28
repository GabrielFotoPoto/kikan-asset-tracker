/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

// Issue #758 ligne 4 : droit materiel_correction dans l'ecran des jetons (decoche par defaut sur Assistant parc,
// absent pour les jetons outil) et carte de confirmation avant/apres (correction + remise en stock rendu -> stock).
import { mkdirSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { PASSAGE, apiGet, apiPost } from "../lib/session.js";

const DOSSIER_CAPTURES = `${process.env.KIKAN_E2E_SORTIE || "sortie"}/captures-758-4`;
const carte = (page) => page.locator("section.carte-kikan");

test("Droit materiel_correction dans les jetons (decoche par defaut sur Assistant parc) et capture", async ({ page }) => {
  await page.goto("/parametres");
  await page.getByRole("tab", { name: "Jetons et assistant" }).click();
  await page.getByRole("navigation", { name: "Sections du paramétrage" }).getByRole("link", { name: "Intégrations", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Jetons d'accès à l'API" })).toBeVisible();

  await page.getByRole("button", { name: "Nouveau jeton…" }).click();
  const feuille = page.getByRole("dialog", { name: "Nouveau jeton" });
  await expect(feuille).toBeVisible();

  // Profil Assistant parc : materiel_correction reste decoche par defaut.
  await feuille.getByLabel("Nom du jeton").fill(`DEMO-Assistant-Parc-${PASSAGE}`);
  await feuille.getByRole("radio", { name: /^Assistant parc/ }).check();
  await feuille.getByRole("button", { name: "Suivant" }).click();

  await feuille.getByLabel("Toute l'organisation").check();
  await feuille.getByRole("button", { name: "Suivant" }).click();

  await expect(feuille.getByRole("heading", { name: "3. Que peut-il faire ?" })).toBeVisible();
  await feuille.locator("details.k-acc-droits > summary").click();
  await feuille.locator("details.k-droits-dom > summary", { hasText: "Matériel" }).click();
  const caseDroit = feuille.getByRole("checkbox", { name: /Corriger le matériel/ });
  await expect(caseDroit).toBeVisible();
  await expect(caseDroit).not.toBeChecked();
  await caseDroit.scrollIntoViewIfNeeded();

  mkdirSync(DOSSIER_CAPTURES, { recursive: true });
  await feuille.screenshot({ path: `${DOSSIER_CAPTURES}/01-case-materiel-correction.png` });
});

test("Carte avant/apres de correction materiel + remise en stock (rendu -> stock) et validation", async ({ page, playwright }) => {
  const sn = `ZZ-TEST-SN-${PASSAGE}`;
  const ident = `ZZ-TEST-042-${PASSAGE}`;

  // 1. Creer un materiel saisi manuellement puis le passer en rendu via une remise + restitution.
  const actif = await apiPost(page.request, "/assets", {
    type: "PC portable",
    marque: "Dell",
    modele: "Latitude 5440",
    numero_serie: sn,
    identifiant_interne: ident,
    statut: "stock",
    notes: "Note interne non exposee",
  });
  const salarie = await apiPost(page.request, "/users", {
    nom: "FICTIF",
    prenom: "Camille",
    matricule: `ZZ-TEST-MAT-${PASSAGE}`,
    email: `camille.fictif.${PASSAGE.toLowerCase()}@exemple.test`,
  });
  const remise = await apiPost(page.request, "/assignments", {
    user_id: salarie.id,
    asset_ids: [actif.id],
  });
  const signaturePng = await page.evaluate(() => {
    const c = document.createElement("canvas");
    c.width = 240;
    c.height = 80;
    const ctx = c.getContext("2d");
    ctx.strokeStyle = "#111";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(20, 50);
    ctx.lineTo(120, 25);
    ctx.lineTo(210, 55);
    ctx.stroke();
    return c.toDataURL("image/png");
  });
  const resRestit = await page.request.post("/api/lifecycle/restituer", {
    headers: { "X-Kikan-Request": "1" },
    data: { user_id: salarie.id, asset_ids: [actif.id], consent: true, signature_image: signaturePng },
  });
  expect(resRestit.status(), `restitution: ${await resRestit.text()}`).toBe(201);

  // 2. Creer un jeton assistant avec materiel_correction et ouvrir une delegation.
  const jeton = await apiPost(page.request, "/integrations/tokens", {
    nom: `DEMO-Assistant-Correction-${PASSAGE}`,
    source: "e2e-assistant",
    droits: ["materiel_correction"],
    portee_globale: true,
    mode_strict: true,
    jours: 1,
    usage: "assistant",
    roles_delegants: ["informatique"],
  });
  const delegation = await apiPost(page.request, "/delegations", { token_id: jeton.id });

  // 3. Simuler PATCH /api/v1/materiel/{id}?dry_run=true (correction modele + remise en stock).
  const externe = await playwright.request.newContext({ baseURL: test.info().project.use.baseURL, ignoreHTTPSErrors: true });
  let conf;
  try {
    const r = await externe.patch(`/api/v1/materiel/${actif.id}?dry_run=true`, {
      headers: { Authorization: `Bearer ${jeton.jeton}`, "X-Kikan-Delegation": delegation.delegation },
      data: { modele: "Latitude 5450", statut: "stock" },
    });
    expect(r.status(), "simulation PATCH /v1/materiel/{id}").toBe(200);
    const corps = await r.json();
    expect(corps.resultat).toBe("modifie");
    expect(corps.champs).toEqual(["modele", "statut"]);
    conf = corps.confirmation;
    expect(conf).toBeTruthy();
  } finally {
    await externe.dispose();
  }

  // 4. Ouvrir la carte avant/apres dans Kikan : identite materiel toujours visible sans deplier, notes jamais affiche.
  await page.goto(`/confirmations/${conf.id}`);
  await expect(carte(page)).toContainText("Correction d'une fiche matériel");
  const enteteMateriel = carte(page).locator("dl.carte-kikan-contexte");
  await expect(enteteMateriel).toBeVisible();
  await expect(enteteMateriel).toContainText("Matériel");
  await expect(enteteMateriel).toContainText(`#${actif.id}`);
  await expect(enteteMateriel).toContainText(ident);
  await expect(enteteMateriel).toContainText(sn);
  await expect(carte(page).locator("details.carte-kikan-details")).not.toHaveAttribute("open", "");
  await expect(carte(page)).toContainText("Latitude 5440");
  await expect(carte(page)).toContainText("Latitude 5450");
  await expect(carte(page)).toContainText("rendu");
  await expect(carte(page)).toContainText("stock");
  await expect(carte(page)).not.toContainText("Note interne non exposee");

  mkdirSync(DOSSIER_CAPTURES, { recursive: true });
  await carte(page).screenshot({ path: `${DOSSIER_CAPTURES}/02-carte-correction-materiel.png`, animations: "disabled" });

  // Capture largeur telephone (390x844), puis retour a la largeur ordinateur.
  const tailleInitiale = page.viewportSize();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(enteteMateriel).toBeVisible();
  await carte(page).screenshot({ path: `${DOSSIER_CAPTURES}/02-carte-correction-materiel-mobile.png`, animations: "disabled" });
  if (tailleInitiale) await page.setViewportSize(tailleInitiale);

  // 5. Valider sur la carte et verifier le recu + l'etat reel du materiel.
  await carte(page).getByRole("button", { name: "Valider et corriger le matériel" }).click();
  await expect(carte(page)).toHaveAttribute("data-statut", "validee");
  await expect(carte(page)).toContainText(`Matériel modifié : référence Kikan ${actif.id}.`);
  await expect(carte(page).getByRole("link", { name: "Ouvrir la fiche du matériel" })).toHaveAttribute(
    "href", `/materiel?asset=${actif.id}`,
  );

  const actifApres = await apiGet(page.request, `/assets/${actif.id}`);
  expect(actifApres.modele).toBe("Latitude 5450");
  expect(actifApres.statut).toBe("stock");
  expect(actifApres.notes).toBe("Note interne non exposee");
});
