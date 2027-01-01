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

// Issue #745 : echange prepare par l'assistant puis signe sur tablette depuis /remises ("A signer"),
// et blocage propre (sans signature ni consentement) lorsque la situation a change.
// Donnees fictives ZZ-TEST-* et @exemple.test uniquement.
import { mkdirSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { PASSAGE, apiGet, apiPost } from "../lib/session.js";

test.describe.configure({ mode: "serial" });

const DOSSIER_CAPTURES = `${process.env.KIKAN_E2E_SORTIE || "sortie"}/captures-745`;
const SOURCE_E2E = `e2e-prep-${PASSAGE.toLowerCase()}`;

async function signerALaSouris(page) {
  const zone = page.getByLabel("Zone de signature");
  await zone.scrollIntoViewIfNeeded();
  const cadre = await zone.boundingBox();
  const x0 = cadre.x + cadre.width * 0.15;
  const y0 = cadre.y + cadre.height * 0.6;
  await page.mouse.move(x0, y0);
  await page.mouse.down();
  for (let i = 1; i <= 24; i += 1) {
    await page.mouse.move(x0 + i * cadre.width * 0.028, y0 - Math.sin(i / 3) * cadre.height * 0.25);
  }
  await page.mouse.up();
}

async function creerJeton(request, { nom, droits, usage, roles_delegants }) {
  return apiPost(request, "/integrations/tokens", {
    nom,
    source: SOURCE_E2E,
    droits,
    portee_globale: true,
    mode_strict: true,
    jours: 1,
    usage,
    ...(roles_delegants ? { roles_delegants } : {}),
  });
}

async function preparerAssistant(page) {
  const jeton = await creerJeton(page.request, {
    nom: `DEMO-Assistant-Prep-${PASSAGE}-${Math.random().toString(36).slice(2, 6)}`,
    droits: ["users_ecriture", "remises_ecriture"],
    usage: "assistant",
    roles_delegants: ["informatique"],
  });
  const delegation = await apiPost(page.request, "/delegations", { token_id: jeton.id });
  return { jeton: jeton.jeton, delegation: delegation.delegation };
}

async function preparerEchangeAssistant(page, playwright, { assistant, salarieExt, ancien, nouveau, suffixe }) {
  const externe = await playwright.request.newContext({ baseURL: test.info().project.use.baseURL, ignoreHTTPSErrors: true });
  let conf;
  try {
    const r = await externe.post("/api/v1/echanges/preparations?dry_run=true", {
      headers: { Authorization: `Bearer ${assistant.jeton}`, "X-Kikan-Delegation": assistant.delegation },
      data: {
        id_externe: `zz-test-prep-${PASSAGE.toLowerCase()}-${suffixe}`,
        salarie_id_externe: salarieExt,
        nouveaux_ids: [nouveau.id],
        anciens: [{ asset_id: ancien.id, destination: "stock" }],
        note: `ZZ-TEST echange ${suffixe}`,
      },
    });
    expect(r.status(), `simulation POST /v1/echanges/preparations: ${await r.text()}`).toBe(200);
    const corps = await r.json();
    expect(corps.resultat).toBe("cree");
    conf = corps.confirmation;
    expect(conf).toBeTruthy();
  } finally {
    await externe.dispose();
  }

  const val = await apiPost(page.request, `/confirmations/${conf.id}/valider`, { empreinte: conf.empreinte });
  expect(val?.statut).toBe("validee");
  const preps = await apiGet(page.request, "/assignments/preparations");
  const prep = preps.find((p) => p.nouveaux?.some((a) => a.id === nouveau.id));
  expect(prep?.id).toBeTruthy();
  return prep.id;
}

async function creerSalarieLie(page, playwright, { assistant, nom, prenom, matricule, ext }) {
  const salarie = await apiPost(page.request, "/users", {
    nom,
    prenom,
    matricule,
    email: `${prenom.toLowerCase()}.${ext}@exemple.test`,
  });

  const externe = await playwright.request.newContext({ baseURL: test.info().project.use.baseURL, ignoreHTTPSErrors: true });
  let conf;
  try {
    const r = await externe.put(`/api/v1/users/${ext}?dry_run=true`, {
      headers: { Authorization: `Bearer ${assistant.jeton}`, "X-Kikan-Delegation": assistant.delegation },
      data: {
        nom,
        prenom,
        matricule,
        email: `${prenom.toLowerCase()}.${ext}@exemple.test`,
      },
    });
    expect(r.ok(), `PUT /v1/users/${ext}: ${r.status()} ${await r.text()}`).toBeTruthy();
    const corps = await r.json();
    conf = corps.confirmation;
    expect(conf, `PUT /v1/users/${ext}: ${JSON.stringify(corps)}`).toBeTruthy();
  } finally {
    await externe.dispose();
  }

  const val = await apiPost(page.request, `/confirmations/${conf.id}/valider`, { empreinte: conf.empreinte });
  expect(val?.statut).toBe("validee");
  return salarie;
}

test("Preparation echange assistant : ouverture depuis /remises, captures et signature", async ({ page, playwright }) => {
  const suffixe = "1";
  const ext = `zz-test-u1-${PASSAGE.toLowerCase()}`;
  const assistant = await preparerAssistant(page);
  const salarie = await creerSalarieLie(page, playwright, {
    assistant,
    nom: "FICTIF",
    prenom: "Alice",
    matricule: `ZZ-TEST-MAT-${PASSAGE}-1`,
    ext,
  });

  const ancien = await apiPost(page.request, "/assets", {
    identifiant_interne: `ZZ-TEST-ANC-${PASSAGE}-1`,
    type: "PC portable",
    marque: "Marque fictive",
    modele: "Modele A",
    numero_serie: `ZZ-TEST-SN-ANC-${PASSAGE}-1`,
    statut: "stock",
  });
  await apiPost(page.request, "/assignments", {
    user_id: salarie.id,
    asset_ids: [ancien.id],
    cree_par: "informatique",
    sans_charte: true,
  });

  const nouveau = await apiPost(page.request, "/assets", {
    identifiant_interne: `ZZ-TEST-NV-${PASSAGE}-1`,
    type: "PC portable",
    marque: "Marque fictive",
    modele: "Modele B",
    numero_serie: `ZZ-TEST-SN-NV-${PASSAGE}-1`,
    statut: "stock",
  });

  const prepId = await preparerEchangeAssistant(page, playwright, {
    assistant,
    salarieExt: ext,
    ancien,
    nouveau,
    suffixe,
  });

  await page.goto("/remises");
  const sectionPrep = page.locator("section").filter({ has: page.getByRole("heading", { name: /Préparations en attente de signature/ }) });
  await expect(sectionPrep).toBeVisible();
  const ligne = sectionPrep.getByRole("row").filter({ hasText: `ZZ-TEST-NV-${PASSAGE}-1` });
  await expect(ligne).toBeVisible();
  await ligne.getByRole("button", { name: "Signer" }).click();

  await expect(page).toHaveURL(new RegExp(`/renouveler\\?preparation=${prepId}$`));
  await expect(page.getByRole("heading", { name: `Alice FICTIF` })).toBeVisible();
  await expect(page.getByLabel("Zone de signature")).toBeVisible();

  mkdirSync(DOSSIER_CAPTURES, { recursive: true });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.screenshot({ path: `${DOSSIER_CAPTURES}/01-preparation-signature-pc.png`, fullPage: true, animations: "disabled" });

  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: `${DOSSIER_CAPTURES}/02-preparation-signature-mobile.png`, fullPage: true, animations: "disabled" });
  await page.setViewportSize({ width: 1280, height: 900 });

  await page.getByRole("checkbox").check();
  await signerALaSouris(page);
  await page.getByRole("button", { name: "Valider l'échange" }).click();

  await expect(page.getByRole("heading", { name: "Échange signé et scellé" })).toBeVisible();

  const prepsApres = await apiGet(page.request, "/assignments/preparations");
  expect(prepsApres.some((p) => p.id === prepId)).toBe(false);

  const nouveauApres = await apiGet(page.request, `/assets/${nouveau.id}`);
  expect(nouveauApres.statut).toBe("affecte");
  const ancienApres = await apiGet(page.request, `/assets/${ancien.id}`);
  expect(ancienApres.statut).toBe("stock");
});

test("Preparation dont la situation a change : ni signature ni consentement proposes", async ({ page, playwright }) => {
  const suffixe = "2";
  const ext = `zz-test-u2-${PASSAGE.toLowerCase()}`;
  const assistant = await preparerAssistant(page);
  const salarie = await creerSalarieLie(page, playwright, {
    assistant,
    nom: "FICTIF",
    prenom: "Bruno",
    matricule: `ZZ-TEST-MAT-${PASSAGE}-2`,
    ext,
  });
  const tiers = await apiPost(page.request, "/users", {
    nom: "FICTIF",
    prenom: "Claire",
    matricule: `ZZ-TEST-MAT-${PASSAGE}-3`,
    email: `claire.${PASSAGE.toLowerCase()}@exemple.test`,
  });

  const ancien = await apiPost(page.request, "/assets", {
    identifiant_interne: `ZZ-TEST-ANC-${PASSAGE}-2`,
    type: "PC portable",
    marque: "Marque fictive",
    modele: "Modele C",
    numero_serie: `ZZ-TEST-SN-ANC-${PASSAGE}-2`,
    statut: "stock",
  });
  await apiPost(page.request, "/assignments", {
    user_id: salarie.id,
    asset_ids: [ancien.id],
    cree_par: "informatique",
    sans_charte: true,
  });

  const nouveau = await apiPost(page.request, "/assets", {
    identifiant_interne: `ZZ-TEST-NV-${PASSAGE}-2`,
    type: "PC portable",
    marque: "Marque fictive",
    modele: "Modele D",
    numero_serie: `ZZ-TEST-SN-NV-${PASSAGE}-2`,
    statut: "stock",
  });

  const prepId = await preparerEchangeAssistant(page, playwright, {
    assistant,
    salarieExt: ext,
    ancien,
    nouveau,
    suffixe,
  });

  // La situation change avant signature : le nouveau materiel est remis a un tiers.
  await apiPost(page.request, "/assignments", {
    user_id: tiers.id,
    asset_ids: [nouveau.id],
    cree_par: "informatique",
    sans_charte: true,
  });

  await page.goto(`/renouveler?preparation=${prepId}`);
  const bandeau = page.getByRole("region", { name: `Préparation #${prepId}` });
  await expect(bandeau).toBeVisible();
  await expect(bandeau.getByRole("alert")).toContainText("situation");

  await expect(page.getByLabel("Zone de signature")).toHaveCount(0);
  await expect(page.getByRole("checkbox")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Valider l'échange" })).toHaveCount(0);

  const prepsApres = await apiGet(page.request, "/assignments/preparations");
  expect(prepsApres.some((p) => p.id === prepId)).toBe(true);
});
