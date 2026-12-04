/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

// Non-regression du constat D1 (lot P5-1, #166) : le texte extrait de la charte est servi en plus des images
// et figure dans l'arbre d'accessibilite de /signer/remise/:id, /renouveler et l'aperçu de /chartes.
// Chartes fictives DEMO-* uniquement (PDF avec couche texte, PDF sans couche texte, DOCX).
import { expect, test } from "@playwright/test";

import { PASSAGE, apiPost } from "../lib/session.js";

import { fabriqueDocx, fabriquePdf } from "../lib/fichiersFictifs.js";


const ENTETES = { "X-Kikan-Request": "1" };

async function deposerCharte(request, nom, contenu, mime) {
  const r = await request.post("/api/policies", {
    headers: ENTETES,
    multipart: { titre: `Charte DEMO-${PASSAGE}`, file: { name: nom, mimeType: mime, buffer: contenu } },
  });
  expect(r.ok(), `depot de ${nom} -> HTTP ${r.status()}`).toBeTruthy();
  return r.json();
}

async function salarieAvecMateriel(request, tag) {
  const u = await apiPost(request, "/users", {
    nom: `Demo${tag}`, prenom: "Alice", matricule: `DEMO-${PASSAGE}-${tag}`,
    email: `demo.${tag}.${PASSAGE.toLowerCase()}@exemple.test`, statut: "actif",
  });
  const a = await apiPost(request, "/assets", {
    identifiant_interne: `DEMO-${PASSAGE}-${tag}`, type: "PC portable", marque: "ZZDEMO",
    modele: "M", numero_serie: `SN-DEMO-${PASSAGE}-${tag}`, statut: "stock",
  });
  return { u, a };
}

async function ouvrirBlocTexte(page) {
  const resume = page.locator("details.k-bloc-texte-charte summary", { hasText: "Texte de la charte" });
  await resume.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("details.k-bloc-texte-charte[open]")).toHaveCount(1);
  return page.locator("details.k-bloc-texte-charte");
}

async function verifierMarqueurs(page, marqueurs) {
  const bloc = await ouvrirBlocTexte(page);
  await expect(bloc).toContainText("Le document signé est le PDF de la charte");
  const arbre = await page.locator("body").ariaSnapshot();
  for (const m of marqueurs) expect(arbre).toContain(m);
  // Le nom accessible des images renvoie vers la zone texte.
  await expect(page.locator(".k-visionneuse img").first()).toHaveAttribute("alt", /Texte de cette page/);
}

test("D1 non-regression : charte PDF de deux pages, le texte extrait est lisible sur /signer/remise/:id", async ({ page }) => {
  const charte = await deposerCharte(page.request, "charte-demo.pdf", fabriquePdf([
    "DEMO-ALPHA Verrouiller le poste.", "DEMO-BETA Ranger le materiel.",
  ]), "application/pdf");
  const { u, a } = await salarieAvecMateriel(page.request, "R1");
  const remise = await apiPost(page.request, "/assignments", { user_id: u.id, asset_ids: [a.id] });
  expect(remise.policy_id).toBe(charte.id);
  await page.goto(`/signer/remise/${remise.id}`);
  const images = page.locator(".k-visionneuse img");
  await expect(images).toHaveCount(2);
  await page.evaluate(() => Promise.all([...document.querySelectorAll(".k-visionneuse img")].map((i) => i.decode())));
  await verifierMarqueurs(page, ["DEMO-ALPHA", "DEMO-BETA"]);
  // Un seul bloc repliable, focus visible, aucun defilement horizontal a 320 px.
  await expect(page.locator("details.k-bloc-texte-charte")).toHaveCount(1);
  await page.setViewportSize({ width: 320, height: 800 });
  const depasse = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(depasse, "defilement horizontal a 320 px").toBe(false);
});

test("D1 non-regression : charte PDF sur /renouveler (etape signature) et apercu de /chartes", async ({ page }) => {
  const charte = await deposerCharte(page.request, "charte-demo.pdf", fabriquePdf([
    "DEMO-ALPHA Verrouiller le poste.", "DEMO-BETA Ranger le materiel.",
  ]), "application/pdf");
  const { u, a } = await salarieAvecMateriel(page.request, "R2");
  await apiPost(page.request, "/assignments", { user_id: u.id, asset_ids: [a.id] });
  const neuf = await apiPost(page.request, "/assets", {
    identifiant_interne: `DEMO-${PASSAGE}-N2`, type: "PC portable", marque: "ZZDEMO",
    modele: "M2", numero_serie: `SN-DEMO-${PASSAGE}-N2`, statut: "stock",
  });
  await page.goto("/renouveler");
  await page.getByLabel("Salarié en poste").selectOption(String(u.id));
  await page.getByRole("checkbox", { name: /PC portable/ }).first().check();
  await page.getByRole("checkbox", { name: new RegExp(neuf.identifiant_interne) }).check();
  await page.getByRole("checkbox", { name: /Joindre la charte informatique/ }).check();
  await page.getByRole("button", { name: "Continuer vers la signature" }).click();
  await verifierMarqueurs(page, ["DEMO-ALPHA", "DEMO-BETA"]);

  await page.goto("/chartes");
  await page.getByRole("button", { name: new RegExp(`Aperçu.*${charte.version}`) }).click();
  await verifierMarqueurs(page, ["DEMO-ALPHA", "DEMO-BETA"]);
});

test("D1 non-regression : charte DOCX fictive convertie, texte lisible sur /signer/remise/:id", async ({ page }) => {
  await deposerCharte(page.request, "charte-demo.docx", fabriqueDocx([
    "DEMO-DOCX Charte fictive.", "Article 1 : verrouiller le poste en partant.",
  ]), "application/vnd.openxmlformats-officedocument.wordprocessingml.document");
  const { u, a } = await salarieAvecMateriel(page.request, "R3");
  const remise = await apiPost(page.request, "/assignments", { user_id: u.id, asset_ids: [a.id] });
  await page.goto(`/signer/remise/${remise.id}`);
  await expect(page.locator(".k-visionneuse img")).toHaveCount(1);
  await verifierMarqueurs(page, ["DEMO-DOCX", "verrouiller le poste"]);
});

test("charte sans couche texte : message explicite, pas de bloc vide, depot non bloque", async ({ page }) => {
  await deposerCharte(page.request, "scan-demo.pdf", fabriquePdf([null, null]), "application/pdf");
  const { u, a } = await salarieAvecMateriel(page.request, "R4");
  const remise = await apiPost(page.request, "/assignments", { user_id: u.id, asset_ids: [a.id] });
  await page.goto(`/signer/remise/${remise.id}`);
  await expect(page.locator(".k-visionneuse img")).toHaveCount(2);
  const bloc = await ouvrirBlocTexte(page);
  await expect(bloc).toContainText("Ce document ne contient pas de texte lisible");
  await expect(bloc.locator(".k-texte-charte")).toHaveCount(0);
  // L'image garde son nom accessible court (pas de renvoi vers un texte inexistant).
  await expect(page.locator(".k-visionneuse img").first()).toHaveAttribute("alt", "Charte, page 1 sur 2");
});
