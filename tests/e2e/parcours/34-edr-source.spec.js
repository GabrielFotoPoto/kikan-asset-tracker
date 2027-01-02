/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

// Source d'inventaire et de vulnerabilites EDR (lot E2b) : parcours complet (criteres 1 a 8),
// droits (rh, lecture, demandeur -> 404), FR/EN et captures 1280 px / 390 px. Donnees fictives ZZ-TEST uniquement.
import AxeBuilder from "@axe-core/playwright";
import { randomBytes } from "node:crypto";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { PASSAGE, apiGet, apiPost, seConnecter } from "../lib/session.js";

test.describe.configure({ mode: "serial" });

const SORTIE_CAPTURES = process.env.KIKAN_E2E_SORTIE
  ? join(process.env.KIKAN_E2E_SORTIE, "captures-edr-ecran")
  : null;

async function capturer(page, nom, largeur, element = null, hauteur = null) {
  if (!SORTIE_CAPTURES) return;
  mkdirSync(SORTIE_CAPTURES, { recursive: true });
  await page.setViewportSize({ width: largeur, height: hauteur || (largeur <= 400 ? 844 : 900) });
  const cible = element || page.locator("#source-edr");
  await cible.evaluate((el) => el.scrollIntoView({ block: "start", behavior: "instant" }));
  await page.screenshot({ path: join(SORTIE_CAPTURES, `${nom}-${largeur}.png`), animations: "disabled" });
}

const carteReglages = (page) => page.getByRole("region", { name: "Source d'inventaire et de vulnérabilités (EDR)" });
const carteConnexionApi = (page) => page.getByRole("region", { name: "Connexion à l'API EDR" });
const carteSourcesParam = (page) => page.locator("section.k-groupe", { has: page.getByRole("heading", { name: "Sources EDR enregistrées" }) });
const carteSynchroApi = (page) => page.getByRole("region", { name: "Synchronisation par l'API" });
const carteImport = (page) => page.getByRole("region", { name: "Import CSV (EDR)" });
const carteEtat = (page) => page.getByRole("region", { name: "État du dernier import et sources EDR" });

test("lien depuis Correctifs (Parametrage > Support) et mentions obligatoires", async ({ page }) => {
  await page.goto("/parametres?theme=support&onglet=tickets");
  const lien = page.getByRole("link", { name: /Configurer la source d'inventaire et de vulnérabilités \(EDR\)/ });
  await expect(lien).toBeVisible();
  await lien.click();
  await expect(page).toHaveURL(/\/parametres\?theme=jetons&onglet=integrations#source-edr/);

  await expect(page.getByText("L'absence de correspondance ne veut pas dire que la machine est à l'abri.")).toBeVisible();
  await expect(carteReglages(page).getByLabel("Activer la source EDR")).toBeVisible();
  await expect(carteReglages(page).getByLabel("Seuil machine ancienne / hors couverture (jours)")).toBeVisible();
  await expect(carteReglages(page).getByText("Types de matériel suivis par l'EDR")).toBeVisible();
  await expect(carteReglages(page).getByLabel("Mode d'alimentation")).toBeVisible();
  await expect(carteReglages(page).getByRole("link", { name: "Administration > Import, onglet EDR" })).toBeVisible();
  await expect(carteImport(page)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Synchroniser maintenant" })).toHaveCount(0);

  await carteReglages(page).getByRole("link", { name: "Administration > Import, onglet EDR" }).click();
  await expect(page).toHaveURL(/\/import\?source=edr/);
  await expect(page.getByText("Aucun import réussi pour le moment.")).toBeVisible();
  await expect(carteImport(page).getByText(/adresse IP, utilisateur connecté/)).toBeVisible();
});

test("critere 1 et 7 : modele CSV Excel FR passe l'apercu sans ecrire puis l'import, et alerte reduction", async ({ page }) => {
  await page.goto("/import?source=edr");
  await expect(carteImport(page)).toBeVisible();

  // Telechargement du modele CSV Excel FR (BOM UTF-8 + ;)
  const repModele = await page.request.get("/modele-source-edr.csv");
  expect(repModele.status()).toBe(200);
  const bufModele = await repModele.body();
  expect(bufModele[0]).toBe(0xef);
  expect(bufModele[1]).toBe(0xbb);
  expect(bufModele[2]).toBe(0xbf);
  expect(bufModele.subarray(3).toString("utf-8")).toContain("ZZ-TEST-PC-01");

  const nomSource = `ZZ-TEST-SRC-${PASSAGE}`;
  await carteImport(page).getByLabel("Nom de la nouvelle source").fill(nomSource);
  await carteImport(page).locator('input[type="file"]').setInputFiles({
    name: "modele-source-edr.csv",
    mimeType: "text/csv",
    buffer: bufModele,
  });

  await carteImport(page).getByRole("button", { name: "Aperçu sans écrire" }).click();
  const apercu = carteImport(page).getByRole("region", { name: "Aperçu de l'import (aucune écriture)" });
  await expect(apercu).toBeVisible();
  await expect(apercu).toContainText("2 machines lues");
  await expect(apercu).toContainText("2 nouvelles");
  await expect(apercu).toContainText("1 CVE");
  await expect(apercu).toContainText("2 logiciels");

  // Rien n'est ecrit tant que l'on n'a pas clique sur Valider l'import.
  const avant = await apiGet(page.request, "/edr/sources");
  expect(avant.filter((s) => s.nom === nomSource)).toHaveLength(0);

  await capturer(page, "apercu", 1280, carteImport(page));
  await capturer(page, "apercu", 390, carteImport(page));
  await page.setViewportSize({ width: 1280, height: 900 });

  await carteImport(page).getByRole("button", { name: "Valider l'import" }).click();
  await expect(carteEtat(page).getByText(nomSource)).toBeVisible();
  await expect(carteEtat(page).locator(".k-edr-tuile")).toHaveCount(5);

  const apres = await apiGet(page.request, "/edr/sources");
  const cree = apres.find((s) => s.nom === nomSource);
  expect(cree).toBeTruthy();
  expect(cree.nb_machines).toBe(2);

  await page.locator(".toasts button").first().click().catch(() => {});
  await capturer(page, "reglages", 1280, carteEtat(page), 1350);
  await capturer(page, "reglages", 390, carteEtat(page));
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(carteEtat(page).getByRole("button", { name: "Supprimer…" })).toHaveCount(0);

  // Second CSV : 1 machine en moins (chute de 50 % -> alerte reduction + confirmation) + colonnes non prevues ignorees.
  const csvChute = Buffer.from(
    "\ufeffid_edr;nom_hote;adresse_ip;utilisateur;cves\r\n"
    + "zz-test-edr-001;ZZ-TEST-PC-01;10.0.0.1;compte.fictif;CVE-2026-90001\r\n",
    "utf-8",
  );
  await carteImport(page).getByLabel("Source", { exact: true }).selectOption(String(cree.id));
  await carteImport(page).locator('input[type="file"]').setInputFiles({
    name: "chute.csv",
    mimeType: "text/csv",
    buffer: csvChute,
  });
  await carteImport(page).getByRole("button", { name: "Aperçu sans écrire" }).click();
  await expect(apercu).toContainText("1 machine lue");
  await expect(apercu).toContainText("1 disparue");
  await expect(apercu).toContainText("2 colonnes ignorées");
  await expect(apercu).toContainText("ce fichier ferait disparaître 1 machine sur 2.");
  await expect(apercu).toContainText("Je confirme la disparition de 1 machine");

  const btnValider = carteImport(page).getByRole("button", { name: "Valider l'import" });
  await expect(btnValider).toBeDisabled();
  await apercu.getByRole("checkbox").check();
  await expect(btnValider).toBeEnabled();
  await btnValider.click();
  await expect(carteEtat(page).getByText("1 / 2")).toBeVisible();
});

test("critere 2 : fichier refuse en FR et en EN avec numero de ligne, ancien import conserve", async ({ page }) => {
  const nomSource = `ZZ-TEST-SRC-${PASSAGE}`;
  await page.goto("/import?source=edr");
  await expect(carteEtat(page).getByText(nomSource)).toBeVisible();

  const csvInvalide = Buffer.from(
    "id_edr;nom_hote\n"
    + "zz-test-ok;ZZ-TEST-PC-OK\n"
    + "zz-test-ko;=CMD|'/C calc'!A0\n",
    "utf-8",
  );
  await carteImport(page).locator('input[type="file"]').setInputFiles({
    name: "invalide.csv",
    mimeType: "text/csv",
    buffer: csvInvalide,
  });
  await carteImport(page).getByRole("button", { name: "Aperçu sans écrire" }).click();
  const alerteFr = carteImport(page).getByRole("alert");
  await expect(alerteFr).toContainText("ligne 3");
  await expect(carteEtat(page).getByText(nomSource)).toBeVisible();

  await capturer(page, "erreur", 1280, carteImport(page));
  await capturer(page, "erreur", 390, carteImport(page));
  await page.setViewportSize({ width: 1280, height: 900 });

  // Bascule en anglais : motif traduit avec numero de ligne + mention obligatoire en EN.
  await page.route("**/api/branding", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify({ langue: "en", icone: null }),
  }));
  try {
    await page.reload();
    await expect(page.getByText("No match does not mean the machine is safe.")).toBeVisible();
    const carteEn = page.getByRole("region", { name: "CSV import (EDR)" });
    await carteEn.locator('input[type="file"]').setInputFiles({
      name: "invalide.csv",
      mimeType: "text/csv",
      buffer: csvInvalide,
    });
    await carteEn.getByRole("button", { name: "Preview without writing" }).click();
    await expect(carteEn.getByRole("alert")).toContainText("line 3");
    await expect(page.getByRole("region", { name: "Last import status and EDR sources" }).getByText(nomSource)).toBeVisible();
  } finally {
    await page.unroute("**/api/branding");
  }
});

test("critere 3 et 6 : reglage hors bornes, garde de saisie, echec de chargement et bandeau import ancien", async ({ page }) => {
  await page.goto("/parametres?theme=jetons&onglet=integrations#source-edr");
  await expect(carteReglages(page)).toBeVisible();

  const champSeuil = carteReglages(page).getByLabel("Alerte si source sans import réussi (heures)");
  const avant = await apiGet(page.request, "/edr/reglages");

  // Hors bornes -> erreur sous le champ, rien n'est enregistre.
  await champSeuil.fill("0");
  await carteReglages(page).getByRole("button", { name: "Enregistrer" }).click();
  await expect(champSeuil).toHaveAttribute("aria-invalid", "true");
  await expect(carteReglages(page).getByRole("alert")).toContainText("6");
  await expect(carteReglages(page).getByRole("alert")).toContainText("168");
  const apresInvalide = await apiGet(page.request, "/edr/reglages");
  expect(apresInvalide.seuil_alerte_heures).toBe(avant.seuil_alerte_heures);

  // Saisie valide en cours : un rechargement refuse ne l'efface pas.
  await champSeuil.fill("72");
  await expect(carteReglages(page).getByText("Modifications non enregistrées")).toBeVisible();
  const demande = page.waitForEvent("dialog");
  page.evaluate(() => window.location.reload()).catch(() => null);
  const dlg = await demande;
  expect(dlg.type()).toBe("beforeunload");
  await dlg.dismiss();
  await expect(champSeuil).toHaveValue("72");

  // Annuler revient a la valeur serveur.
  await carteReglages(page).getByRole("button", { name: "Annuler" }).click();
  await expect(champSeuil).toHaveValue(String(avant.seuil_alerte_heures));
  await expect(carteReglages(page).getByText("Enregistré", { exact: true })).toBeVisible();

  // Hausse de conservation : enregistrement direct sans confirmation.
  const champConservation = carteReglages(page).getByLabel("Conservation d'une machine absente avant purge (jours)");
  const valeurHausse = Math.max(avant.conservation_jours + 15, 60);
  await champConservation.fill(String(valeurHausse));
  await carteReglages(page).getByRole("button", { name: "Enregistrer" }).click();
  await expect(page.getByRole("alertdialog")).toHaveCount(0);
  await expect(carteReglages(page).getByText("Enregistré", { exact: true })).toBeVisible();
  expect((await apiGet(page.request, "/edr/reglages")).conservation_jours).toBe(valeurHausse);
  await page.locator(".toasts button").first().click({ timeout: 2000 }).catch(() => {});

  // Baisse de conservation par rapport au serveur (meme si > defaut 30) :
  // annuler n'envoie aucun PUT et conserve la saisie en cours.
  const valeurBaisse = valeurHausse - 15;
  let nbPutReglages = 0;
  const compterPut = (req) => {
    if (req.method() === "PUT" && req.url().includes("/api/edr/reglages")) nbPutReglages += 1;
  };
  page.on("request", compterPut);
  try {
    await champConservation.fill(String(valeurBaisse));
    await carteReglages(page).getByRole("button", { name: "Enregistrer" }).click();
    const dlgBaisse = page.getByRole("alertdialog");
    await expect(dlgBaisse).toBeVisible();
    await expect(dlgBaisse).toContainText(
      `Les machines absentes depuis plus de ${valeurBaisse} jours seront supprimées définitivement à la prochaine purge.`,
    );

    await capturer(page, "baisse", 1280, dlgBaisse);
    await dlgBaisse.getByRole("button", { name: "Annuler" }).click();
    await expect(dlgBaisse).toHaveCount(0);
    expect(nbPutReglages, "aucun PUT si baisse annulee").toBe(0);
    await expect(champConservation).toHaveValue(String(valeurBaisse));
    await expect(carteReglages(page).getByText("Modifications non enregistrées")).toBeVisible();
    expect((await apiGet(page.request, "/edr/reglages")).conservation_jours).toBe(valeurHausse);
  await page.locator(".toasts button").first().click({ timeout: 2000 }).catch(() => {});

    // Baisse confirmee : envoie le PUT et enregistre la nouvelle valeur.
    await carteReglages(page).getByRole("button", { name: "Enregistrer" }).click();
    await expect(dlgBaisse).toBeVisible();
    await dlgBaisse.getByRole("button", { name: "Réduire la conservation" }).click();
    await expect(dlgBaisse).toHaveCount(0);
    await expect(carteReglages(page).getByText("Enregistré", { exact: true })).toBeVisible();
    expect(nbPutReglages, "un seul PUT apres confirmation").toBe(1);
    expect((await apiGet(page.request, "/edr/reglages")).conservation_jours).toBe(valeurBaisse);
  } finally {
    page.off("request", compterPut);
  }

  // Restauration de la valeur initiale de conservation.
  await champConservation.fill(String(avant.conservation_jours));
  await carteReglages(page).getByRole("button", { name: "Enregistrer" }).click();
  if (avant.conservation_jours < valeurBaisse) {
    const dlgRestaure = page.getByRole("alertdialog");
    await expect(dlgRestaure).toBeVisible();
    await dlgRestaure.getByRole("button", { name: "Réduire la conservation" }).click();
  }
  await expect(carteReglages(page).getByText("Enregistré", { exact: true })).toBeVisible();

  // Echec de chargement sur Parametrage et sur Import > EDR : valeurs par defaut jamais affichees + bouton Reessayer.
  await page.route("**/api/edr/reglages", (route) => route.fulfill({
    status: 500,
    contentType: "application/json",
    body: JSON.stringify({ detail: "Erreur serveur simulee" }),
  }));
  await page.reload();
  await expect(page.getByText("Erreur serveur simulee")).toBeVisible();
  await expect(page.getByLabel("Alerte si source sans import réussi (heures)")).toHaveCount(0);
  await page.goto("/import?source=edr");
  await expect(page.getByText("Erreur serveur simulee")).toBeVisible();
  await expect(page.getByRole("button", { name: "Réessayer" })).toBeVisible();
  await expect(carteImport(page)).toHaveCount(0);
  await page.unroute("**/api/edr/reglages");

  // Bandeau d'alerte si une source parmi plusieurs est ancienne (desormais sur Import > EDR).
  const ancienneDate = new Date(Date.now() - 72 * 3600 * 1000).toISOString();
  const recenteDate = new Date(Date.now() - 2 * 3600 * 1000).toISOString();
  await page.route("**/api/edr/sources", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify([
      {
        id: 998,
        nom: "ZZ-TEST-RECENTE",
        mode: "csv",
        cree_le: recenteDate,
        derniere_lecture_le: recenteDate,
        dernier_statut: "ok",
        dernier_motif: null,
        nb_machines: 2,
        nb_disparues: 0,
        nb_cves: 1,
        nb_logiciels: 2,
      },
      {
        id: 999,
        nom: "ZZ-TEST-ANCIENNE",
        mode: "csv",
        cree_le: ancienneDate,
        derniere_lecture_le: ancienneDate,
        dernier_statut: "ok",
        dernier_motif: null,
        nb_machines: 3,
        nb_disparues: 0,
        nb_cves: 2,
        nb_logiciels: 4,
      },
      {
        id: 1000,
        nom: "ZZ-TEST-VIDE",
        mode: "csv",
        cree_le: recenteDate,
        derniere_lecture_le: null,
        dernier_statut: null,
        dernier_motif: null,
        nb_machines: 0,
        nb_disparues: 0,
        nb_cves: 0,
        nb_logiciels: 0,
      },
    ]),
  }));
  await page.reload();
  await expect(page.getByText(/Import ancien pour « ZZ-TEST-ANCIENNE »/)).toBeVisible();
  await page.unroute("**/api/edr/sources");
});

test("critere 4 et 8 : suppression avec confirmation explicite et non-debordement 1280 / 390 / 320 px", async ({ page }) => {
  const nomSource = `ZZ-TEST-SRC-${PASSAGE}`;
  await page.goto("/parametres?theme=jetons&onglet=integrations#source-edr");
  await expect(carteSourcesParam(page).getByText(nomSource)).toBeVisible();

  // Controle 1280 px : aucun debordement horizontal de la page ni du tableau des sources, bouton entier.
  await page.setViewportSize({ width: 1280, height: 900 });
  const etat1280 = await carteSourcesParam(page).evaluate((el) => {
    const defile = el.querySelector(".k-defile");
    const btn = el.querySelector(".k-edr-btn-supprimer");
    const nom = el.querySelector(".k-edr-col-nom");
    const dRect = defile?.getBoundingClientRect();
    const bRect = btn?.getBoundingClientRect();
    const nRect = nom?.getBoundingClientRect();
    return {
      pageDeborde: document.documentElement.scrollWidth > window.innerWidth + 1,
      tableauDeborde: defile ? defile.scrollWidth > defile.clientWidth + 1 : true,
      boutonCoupe: !(dRect && bRect && bRect.right <= dRect.right + 1),
      hauteurNom: nRect ? nRect.height : 999,
    };
  });
  expect(etat1280.pageDeborde, "aucun debordement horizontal page a 1280 px").toBe(false);
  expect(etat1280.tableauDeborde, "aucun debordement horizontal tableau sources a 1280 px").toBe(false);
  expect(etat1280.boutonCoupe, "bouton Supprimer non coupe a 1280 px").toBe(false);
  expect(etat1280.hauteurNom, "nom de source non casse sur 4 lignes a 1280 px").toBeLessThanOrEqual(52);

  // Controles 390 px et 320 px sans debordement horizontal.
  for (const largeur of [390, 320]) {
    await page.setViewportSize({ width: largeur, height: 844 });
    const deborde = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    expect(deborde, `aucun debordement horizontal a ${largeur} px`).toBe(false);
  }
  await page.setViewportSize({ width: 390, height: 844 });

  const ligne = carteSourcesParam(page).getByRole("row", { name: new RegExp(nomSource) });
  await ligne.getByRole("button", { name: "Supprimer…" }).click();
  const dialog = page.getByRole("alertdialog", { name: new RegExp(nomSource) });
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText("2 machines");

  await capturer(page, "suppression", 390, dialog);
  await page.setViewportSize({ width: 1280, height: 900 });
  await capturer(page, "suppression", 1280, dialog);

  // Annuler ne supprime rien.
  await dialog.getByRole("button", { name: "Annuler" }).click();
  await expect(carteSourcesParam(page).getByText(nomSource)).toBeVisible();

  // Confirmer supprime la source.
  await ligne.getByRole("button", { name: "Supprimer…" }).click();
  await dialog.getByRole("button", { name: "Supprimer définitivement" }).click();
  await expect(carteSourcesParam(page).getByText(nomSource)).toHaveCount(0);
});

test("import bloque tant que l'actualisation de la liste des sources est en echec", async ({ page }) => {
  await page.goto("/import?source=edr");
  await expect(carteImport(page)).toBeVisible();

  const nomTemp = `ZZ-TEST-SYNC-${PASSAGE}`;
  const csvMini = Buffer.from(
    "\ufeffid_edr;nom_hote\r\nzz-test-sync-1;ZZ-TEST-SYNC-PC\r\n",
    "utf-8",
  );
  await carteImport(page).getByLabel("Nom de la nouvelle source").fill(nomTemp);
  await carteImport(page).locator('input[type="file"]').setInputFiles({
    name: "sync.csv",
    mimeType: "text/csv",
    buffer: csvMini,
  });
  await carteImport(page).getByRole("button", { name: "Aperçu sans écrire" }).click();
  await expect(carteImport(page).getByRole("region", { name: "Aperçu de l'import (aucune écriture)" })).toBeVisible();

  // Simuler un echec de rechargerSources() juste apres la validation de l'import.
  let echecSources = true;
  await page.route("**/api/edr/sources", (route) => {
    if (route.request().method() === "GET" && echecSources) {
      return route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Liste temporairement indisponible" }),
      });
    }
    return route.continue();
  });

  try {
    await carteImport(page).getByRole("button", { name: "Valider l'import" }).click();
    const bandeau = carteEtat(page).getByRole("alert");
    await expect(bandeau).toContainText("La liste des sources n'a pas pu être actualisée");

    // Meme avec un fichier choisi, Apercu et Valider l'import restent bloques.
    await carteImport(page).locator('input[type="file"]').setInputFiles({
      name: "sync.csv",
      mimeType: "text/csv",
      buffer: csvMini,
    });
    const btnApercu = carteImport(page).getByRole("button", { name: "Aperçu sans écrire" });
    const btnValider = carteImport(page).getByRole("button", { name: "Valider l'import" });
    await expect(btnApercu).toBeDisabled();
    await expect(btnValider).toBeDisabled();

    // Apres clic sur Reessayer (succes), le bandeau disparait et Apercu est de nouveau actif.
    echecSources = false;
    await bandeau.getByRole("button", { name: "Réessayer" }).click();
    await expect(bandeau).toHaveCount(0);
    await expect(carteEtat(page).getByText(nomTemp)).toBeVisible();
    await expect(btnApercu).toBeEnabled();
  } finally {
    await page.unroute("**/api/edr/sources");
  }

  // Nettoyage de la source temporaire depuis Parametrage > Integrations.
  await page.goto("/parametres?theme=jetons&onglet=integrations#source-edr");
  const ligne = carteSourcesParam(page).getByRole("row", { name: new RegExp(nomTemp) });
  await ligne.getByRole("button", { name: "Supprimer…" }).click();
  await page.getByRole("alertdialog", { name: new RegExp(nomTemp) }).getByRole("button", { name: "Supprimer définitivement" }).click();
  await expect(carteSourcesParam(page).getByText(nomTemp)).toHaveCount(0);
});

test("baisse concurrente de conservation, PUT minimal et echec de relecture GET /edr/reglages", async ({ page }) => {
  await page.goto("/parametres?theme=jetons&onglet=integrations#source-edr");
  await expect(carteReglages(page)).toBeVisible();

  const champSeuil = carteReglages(page).getByLabel("Alerte si source sans import réussi (heures)");
  const champConservation = carteReglages(page).getByLabel("Conservation d'une machine absente avant purge (jours)");
  const avant = await apiGet(page.request, "/edr/reglages");

  // b) Seul le seuil d'alerte modifie -> conservation_jours absent du corps du PUT.
  const corpsPuts = [];
  const capterPut = (req) => {
    if (req.method() === "PUT" && req.url().includes("/api/edr/reglages")) {
      corpsPuts.push(req.postDataJSON());
    }
  };
  page.on("request", capterPut);
  try {
    const nouveauSeuil = avant.seuil_alerte_heures === 72 ? 60 : 72;
    await champSeuil.fill(String(nouveauSeuil));
    await carteReglages(page).getByRole("button", { name: "Enregistrer" }).click();
    await expect(carteReglages(page).getByText("Enregistré", { exact: true })).toBeVisible();
    expect(corpsPuts).toHaveLength(1);
    expect(corpsPuts[0]).toEqual({ seuil_alerte_heures: nouveauSeuil });
    expect("conservation_jours" in corpsPuts[0]).toBe(false);

    // Restauration du seuil initial.
    await champSeuil.fill(String(avant.seuil_alerte_heures));
    await carteReglages(page).getByRole("button", { name: "Enregistrer" }).click();
    await expect(carteReglages(page).getByText("Enregistré", { exact: true })).toBeVisible();
    corpsPuts.length = 0;

    // a) 30 au chargement (ou valeur initiale), 90 sur le serveur a la relecture, saisie 45 ->
    // question posee avec "La duree actuelle est de 90 jours.".
    let modeRelecture = "concurrent_90";
    await page.route("**/api/edr/reglages", (route) => {
      if (route.request().method() === "GET") {
        if (modeRelecture === "concurrent_90") {
          return route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({ ...avant, conservation_jours: 90 }),
          });
        }
        if (modeRelecture === "echec") {
          return route.fulfill({
            status: 503,
            contentType: "application/json",
            body: JSON.stringify({ detail: "Relecture reglages indisponible" }),
          });
        }
      }
      return route.continue();
    });

    try {
      await champConservation.fill("45");
      await carteReglages(page).getByRole("button", { name: "Enregistrer" }).click();
      const dlg = page.getByRole("alertdialog");
      await expect(dlg).toBeVisible();
      await expect(dlg).toContainText("La durée actuelle est de 90 jours.");
      await dlg.getByRole("button", { name: "Annuler" }).click();
      await expect(dlg).toHaveCount(0);
      expect(corpsPuts).toHaveLength(0);
      await expect(champConservation).toHaveValue("45");

      // c) Relecture GET /edr/reglages en echec -> aucun PUT, erreur affichee, saisie gardee.
      modeRelecture = "echec";
      await carteReglages(page).getByRole("button", { name: "Enregistrer" }).click();
      await expect(page.getByText("Relecture reglages indisponible")).toBeVisible();
      expect(corpsPuts).toHaveLength(0);
      await expect(champConservation).toHaveValue("45");
    } finally {
      await page.unroute("**/api/edr/reglages");
    }
  } finally {
    page.off("request", capterPut);
  }
});

test("critere 5 : autres roles (rh, lecture, demandeur) -> ni menu, ni page, et 404 cote serveur", async ({ page, browser }) => {
  const { baseURL } = test.info().project.use;
  const suffixe = PASSAGE.toLowerCase();
  const comptes = [
    { role: "rh", username: `rh.edr.${suffixe}`, password: `Rh-${randomBytes(10).toString("hex")}-Aa1` },
    { role: "lecture", username: `lec.edr.${suffixe}`, password: `Lec-${randomBytes(10).toString("hex")}-Aa1` },
  ];
  for (const c of comptes) {
    await apiPost(page.request, "/auth/accounts", {
      username: c.username,
      password: c.password,
      role: c.role,
      portee_globale: true,
      nom_affiche: `ZZ-TEST ${c.role}`,
    });
  }

  // Compte salarie (portail demandeur) cree sur un salarie fictif.
  const salarie = await apiPost(page.request, "/users", {
    prenom: "Test",
    nom: `Edr${PASSAGE}`,
    email: `zz-test-edr-${suffixe}@exemple.test`,
    matricule: `ZZ-TEST-EDR-${PASSAGE}`,
  });
  const demCompte = await apiPost(page.request, `/users/${salarie.id}/compte-demandeur`, { mode: "mot_de_passe" });
  const demMdp = `Dem-${randomBytes(10).toString("hex")}-Aa1`;
  comptes.push({ role: "demandeur", username: demCompte.username, password: demMdp, provisoire: demCompte.mot_de_passe_provisoire });

  for (const c of comptes) {
    const contexte = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
    try {
      const vue = await contexte.newPage();
      if (c.provisoire) {
        const login = await contexte.request.post("/api/auth/login", {
          headers: { "X-Kikan-Request": "1" },
          data: { username: c.username, password: c.provisoire },
        });
        expect(login.status(), "connexion demandeur").toBe(200);
        const chg = await contexte.request.post("/api/auth/change-password", {
          headers: { "X-Kikan-Request": "1" },
          data: { old_password: c.provisoire, new_password: c.password },
        });
        expect(chg.status(), "changement mdp demandeur").toBe(200);
        await vue.goto("/");
        await vue.evaluate(() => localStorage.setItem("kikan_session", "1"));
        await vue.reload();
        await expect(vue.getByRole("heading", { name: "Mes tickets" })).toBeVisible();
      } else {
        await seConnecter(vue, c);
        await expect(vue.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
      }
      await expect(vue.getByRole("link", { name: "Paramétrage" })).toHaveCount(0);
      await vue.goto("/parametres?theme=jetons&onglet=integrations#source-edr");
      await expect(vue.getByRole("heading", { name: "Page introuvable" })).toBeVisible();
      await expect(vue.locator("#source-edr")).toHaveCount(0);

      await vue.goto("/import?source=edr");
      await expect(vue.getByRole("heading", { name: "Page introuvable" })).toBeVisible();

      for (const chemin of ["/api/edr/reglages", "/api/edr/sources", "/api/edr/api/etat"]) {
        const r = await vue.request.get(chemin, { headers: { "X-Kikan-Request": "1" } });
        expect(r.status(), `${c.role} GET ${chemin}`).toBe(404);
      }
      const rPut = await vue.request.put("/api/edr/reglages", {
        headers: { "X-Kikan-Request": "1" },
        data: { actif: true },
      });
      expect(rPut.status(), `${c.role} PUT /api/edr/reglages`).toBe(404);
      const rDel = await vue.request.delete("/api/edr/sources/1", { headers: { "X-Kikan-Request": "1" } });
      expect(rDel.status(), `${c.role} DELETE /api/edr/sources/1`).toBe(404);
    } finally {
      await contexte.close();
    }
  }
});

test("E4b : mode API (sans secrets, sondage 202->ok, a confirmer + annulation, non lue, a11y et 3 captures)", async ({ page }) => {
  await page.goto("/parametres?theme=jetons&onglet=integrations#source-edr");
  await expect(carteReglages(page)).toBeVisible();

  // Critere 1 : bascule sur mode API sans secrets serveur -> variables nommees, import CSV masque, actions impossibles.
  await carteReglages(page).getByLabel("Mode d'alimentation").selectOption("api");
  await expect(carteImport(page)).toHaveCount(0);
  await expect(carteReglages(page).getByLabel("Adresse HTTPS de l'API d'EDR")).toBeVisible();
  await expect(carteReglages(page).getByLabel("Fréquence de lecture API (heures)")).toBeVisible();
  await expect(carteReglages(page).getByLabel("Délai de nouvel essai après échec (minutes)")).toBeVisible();
  await expect(carteReglages(page).getByLabel("Durée maximale de lecture (minutes)")).toBeVisible();
  await expect(carteReglages(page).getByLabel("Lire les CVE par machine")).toBeVisible();
  await expect(carteReglages(page).getByLabel("Lire l'inventaire des logiciels")).toBeVisible();
  await expect(page.locator('input[type="password"]')).toHaveCount(0);

  const carteConn = carteConnexionApi(page);
  await expect(carteConn).toBeVisible();
  await expect(carteConn).toContainText("KIKAN_EDR_HOTE_AUTORISE");
  await expect(carteConn).toContainText("KIKAN_EDR_CLIENT_ID");
  await expect(carteConn).toContainText("KIKAN_EDR_CLIENT_SECRET");
  await expect(carteConn).toContainText("KIKAN_EDR_ACCOUNT_ID");
  await expect(carteConn.getByRole("button", { name: "Tester la connexion" })).toBeDisabled();
  await expect(carteConn.getByRole("button", { name: "Synchroniser maintenant" })).toHaveCount(0);

  // Criteres 2, 3, 4 + 3 captures avec donnees fictives ZZ-TEST-*.
  const reglagesApi = {
    actif: true,
    mode: "api",
    url_api: "https://api-edr.exemple.test",
    lire_cves: true,
    lire_logiciels: true,
    frequence_heures: 6,
    delai_nouvel_essai_minutes: 60,
    duree_max_minutes: 5,
    seuil_obsolescence_jours: 7,
    seuil_alerte_heures: 48,
    conservation_jours: 30,
    conservation_sans_lecture_jours: 30,
    types_materiel_suivis_ids: [],
  };
  const maintenant = Date.now();
  const creationCsvAncien = new Date(maintenant - 15 * 86400_000).toISOString();
  const lectureCsvAncien = new Date(maintenant - 10 * 86400_000).toISOString();
  const creationApi = new Date(maintenant - 4 * 3600_000).toISOString();
  const lectureApi = new Date(maintenant - 2 * 3600_000).toISOString();
  const essaiApresSync = new Date(maintenant - 115 * 60_000).toISOString();
  const prochainEssai = new Date(maintenant + 4 * 3600_000).toISOString();
  let etatCourant = {
    en_cours: false,
    mode_actif: "api",
    source_active: true,
    url_configuree: true,
    hote_autorise_configure: true,
    secrets_configures: true,
    dernier_statut: "ok",
    dernier_motif: null,
    derniere_lecture_le: lectureApi,
    dernier_essai_le: lectureApi,
    prochain_essai_le: prochainEssai,
    etat_cves: "lue",
    etat_logiciels: "lue",
    alerte_reduction: null,
    compte: {
      lues: 14,
      nouvelles: 2,
      mises_a_jour: 12,
      disparues: 0,
      reapparues: 0,
      cves: 19,
      cves_ignorees: 0,
      logiciels: 42,
      colonnes_ignorees: 0,
      sans_date: 0,
    },
    cves_machine_inconnue: 1,
    logiciels_machine_inconnue: 2,
  };
  let appelsSync = 0;
  let appelsEtatApresSync = 0;

  await page.route("**/api/edr/reglages", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify(reglagesApi),
  }));
  await page.route("**/api/edr/sources", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify([
      {
        id: 900,
        nom: "ZZ-TEST-CSV-ANCIEN",
        mode: "csv",
        cree_le: creationCsvAncien,
        derniere_lecture_le: lectureCsvAncien,
        dernier_statut: "ok",
        dernier_motif: null,
        nb_machines: 10,
        nb_disparues: 0,
        nb_cves: 5,
        nb_logiciels: 8,
      },
      {
        id: 901,
        nom: "ZZ-TEST-API-EDR",
        mode: "api",
        cree_le: creationApi,
        derniere_lecture_le: lectureApi,
        dernier_statut: "ok",
        dernier_motif: null,
        nb_machines: 14,
        nb_disparues: 0,
        nb_cves: etatCourant.etat_cves === "non_lue" ? 0 : 19,
        nb_logiciels: etatCourant.etat_logiciels === "non_lue" ? 0 : 42,
      },
    ]),
  }));
  await page.route("**/api/edr/api/etat", (route) => {
    if (appelsSync > 0 && etatCourant.en_cours) {
      appelsEtatApresSync += 1;
      if (appelsEtatApresSync >= 2) {
        etatCourant = {
          ...etatCourant,
          en_cours: false,
          dernier_statut: "ok",
          dernier_essai_le: essaiApresSync,
          compte: { ...etatCourant.compte, lues: 15, nouvelles: 1 },
        };
      }
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(etatCourant),
    });
  });
  let dernierCorpsSync = null;
  let simuler409AlerteChangee = false;
  await page.route("**/api/edr/api/synchroniser", (route) => {
    appelsSync += 1;
    dernierCorpsSync = route.request().postDataJSON();
    if (simuler409AlerteChangee) {
      simuler409AlerteChangee = false;
      etatCourant = {
        ...etatCourant,
        en_cours: false,
        dernier_statut: "a_confirmer",
        alerte_reduction: { code: "chute_importante", disparues: 5, actives: 6, parties_vides: ["cves"] },
      };
      return route.fulfill({
        status: 409,
        contentType: "application/json",
        body: JSON.stringify({
          detail: "L'alerte a changé. Relisez-la avant de confirmer.",
          code: "edr_api_alerte_changee",
        }),
      });
    }
    etatCourant = { ...etatCourant, en_cours: true };
    return route.fulfill({
      status: 202,
      contentType: "application/json",
      body: JSON.stringify({ lance: true, en_cours: true, statut: "lancee" }),
    });
  });

  try {
    // Point 3 & 6 : sur Parametrage en mode API configure, "Tester la connexion" est actif
    // et les badges "Oui" (hote / identifiants) restent alignes a droite du libelle a 1280 px.
    await page.setViewportSize({ width: 1280, height: 900 });
    await carteReglages(page).getByRole("button", { name: "Annuler" }).click();
    await expect(carteReglages(page).getByRole("button", { name: "Annuler" })).toHaveCount(0);
    await page.reload();
    const carteConnCfg = carteConnexionApi(page);
    await expect(carteConnCfg).toBeVisible();
    await expect(carteConnCfg.getByRole("button", { name: "Tester la connexion" })).toBeEnabled();
    const badgesADroite = await carteConnCfg.evaluate((el) => {
      const lignes = Array.from(el.querySelectorAll(".k-edr-api-config-ligne"));
      if (lignes.length < 2) return false;
      return lignes.every((l) => {
        const span = l.querySelector("span:first-child");
        const badge = l.querySelector(".k-badge");
        if (!span || !badge) return false;
        const sr = span.getBoundingClientRect();
        const br = badge.getBoundingClientRect();
        return br.left >= sr.right - 2;
      });
    });
    expect(badgesADroite, "badges Oui alignes a droite du libelle a 1280 px sur Parametrage").toBe(true);

    await page.goto("/import?source=edr");
    const carteApi = carteSynchroApi(page);
    await expect(carteApi).toBeVisible();
    await expect(carteApi.locator(".k-edr-tuile")).toHaveCount(0);
    await expect(carteApi.locator(".k-edr-api-config-ligne")).toHaveCount(0);
    await expect(carteApi.getByRole("button", { name: "Tester la connexion" })).toHaveCount(0);
    await expect(carteApi.getByRole("button", { name: "Synchroniser maintenant" })).toBeEnabled();
    await expect(page.getByText("L'absence de correspondance ne veut pas dire que la machine est à l'abri.")).toHaveCount(1);

    // Point 2 : mode API enregistre -> pas d'addition avec CSV, pas d'alerte import ancien sur le CSV,
    // mais les deux sources restent listees dans le tableau.
    await expect(page.getByText(/Import ancien/)).toHaveCount(0);
    const tuilesEtat = carteEtat(page).locator(".k-edr-tuile-valeur");
    await expect(tuilesEtat.nth(1)).toHaveText("14");
    await expect(tuilesEtat.nth(3)).toHaveText("19");
    await expect(tuilesEtat.nth(4)).toHaveText("42");
    await expect(carteEtat(page).getByText("ZZ-TEST-CSV-ANCIEN")).toBeVisible();
    await expect(carteEtat(page).getByText("ZZ-TEST-API-EDR")).toBeVisible();

    // Points 4 & 5 : carte synchro en pleine largeur a 1280 px + espace entre les onglets et Rappel.
    const geometrieImport = await page.evaluate(() => {
      const onglets = document.querySelector(".k-onglets")?.getBoundingClientRect();
      const rappel = document.querySelector(".k-edr-rappel")?.getBoundingClientRect();
      const panneau = document.querySelector("#import-source-panneau")?.getBoundingClientRect();
      const carteSynchro = document.querySelector("#import-source-panneau .k-groupe > .card")?.getBoundingClientRect();
      const wSynchro = carteSynchro?.width || 0;
      const wPanneau = panneau?.width || 0;
      return {
        espaceOngletsRappel: onglets && rappel ? Math.round(rappel.top - onglets.bottom) : 0,
        ratioLargeur: wPanneau > 0 ? wSynchro / wPanneau : 0,
      };
    });
    expect(geometrieImport.espaceOngletsRappel, "espace positif entre onglets et Rappel").toBeGreaterThanOrEqual(8);
    expect(geometrieImport.ratioLargeur, "carte synchro en pleine largeur a 1280 px").toBeGreaterThanOrEqual(0.95);

    // Capture 1 : mode API configure
    await capturer(page, "edr-api-configure", 1280, carteApi, 1350);

    // Audit accessibilite axe-core clair et sombre sur l'ecran mode API
    for (const theme of ["light", "dark"]) {
      await page.emulateMedia({ colorScheme: theme });
      const res = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
      expect(res.violations, `axe-core mode API (${theme})`).toEqual([]);
    }
    await page.emulateMedia({ colorScheme: "light" });

    // Critere 2 : Synchroniser maintenant -> 202 -> sondage -> mise a jour sans recharger
    await carteApi.getByRole("button", { name: "Synchroniser maintenant" }).click();
    await expect(carteApi).toContainText("15 machines lues", { timeout: 10000 });
    await expect(carteApi).toContainText("Synchronisation API EDR terminée.");

    // Critere 3 et point 1 : Etat "a confirmer" (double chute CVE+logiciels : 0/0 dans compte, 19/42 dans la source)
    const syncAvant = appelsSync;
    etatCourant = {
      ...etatCourant,
      en_cours: false,
      dernier_statut: "a_confirmer",
      alerte_reduction: { code: "cves_et_logiciels_vides", disparues: 61, actives: 61 },
      compte: { ...etatCourant.compte, cves: 0, logiciels: 0 },
    };
    await page.reload();
    await expect(carteApi).toContainText("Lecture reçue, non enregistrée");
    await expect(carteApi).toContainText("0 CVE");
    await expect(carteApi).toContainText("0 logiciel");
    await expect(carteApi).toContainText("Chute détectée : confirmation requise");
    await expect(carteApi).toContainText("CVE et les logiciels");
    await expect(carteEtat(page).locator(".k-edr-tuile-valeur").nth(3)).toHaveText("19");
    await expect(carteEtat(page).locator(".k-edr-tuile-valeur").nth(4)).toHaveText("42");
    await capturer(page, "edr-api-a-confirmer", 1280, carteApi, 1200);

    await carteApi.getByRole("button", { name: "Confirmer et remplacer la copie…" }).click();
    const dlg = page.getByRole("alertdialog");
    await expect(dlg).toBeVisible();
    await dlg.getByRole("button", { name: "Annuler" }).click();
    await expect(dlg).toHaveCount(0);
    expect(appelsSync, "aucune requete de remplacement apres annulation").toBe(syncAvant);

    // Lot A point 1 : confirmer envoie code et disparues de l'alerte vue
    await carteApi.getByRole("button", { name: "Confirmer et remplacer la copie…" }).click();
    await expect(dlg).toBeVisible();
    await dlg.getByRole("button", { name: "Confirmer et remplacer" }).click();
    await expect.poll(() => appelsSync).toBe(syncAvant + 1);
    expect(dernierCorpsSync).toEqual({
      confirmer_disparitions: true,
      alerte_confirmee: { code: "cves_et_logiciels_vides", disparues: 61, actives: 61 },
    });

    // Lot A point 1b : chute_importante avec parties_vides=["cves"] -> message nomme les CVE et confirmation renvoie actives + parties_vides
    const syncAvantChute = appelsSync;
    etatCourant = {
      ...etatCourant,
      en_cours: false,
      dernier_statut: "a_confirmer",
      alerte_reduction: { code: "chute_importante", disparues: 4, actives: 6, parties_vides: ["cves"] },
    };
    await page.reload();
    await expect(carteApi).toContainText("4 sur 6");
    await expect(carteApi).toContainText("CVE tombent aussi à zéro");
    await carteApi.getByRole("button", { name: "Confirmer et remplacer la copie…" }).click();
    await expect(dlg).toBeVisible();
    await expect(dlg).toContainText("CVE tombent aussi à zéro");
    await dlg.getByRole("button", { name: "Confirmer et remplacer" }).click();
    await expect.poll(() => appelsSync).toBe(syncAvantChute + 1);
    expect(dernierCorpsSync).toEqual({
      confirmer_disparitions: true,
      alerte_confirmee: { code: "chute_importante", disparues: 4, actives: 6, parties_vides: ["cves"] },
    });

    // Lot A point 3 : 409 alerte changee -> message dedie et rechargement de la nouvelle alerte (5 sur 6)
    etatCourant = {
      ...etatCourant,
      en_cours: false,
      dernier_statut: "a_confirmer",
      alerte_reduction: { code: "chute_importante", disparues: 4, actives: 6, parties_vides: ["cves"] },
    };
    await page.reload();
    await expect(carteApi).toContainText("4 sur 6");
    simuler409AlerteChangee = true;
    await carteApi.getByRole("button", { name: "Confirmer et remplacer la copie…" }).click();
    await expect(dlg).toBeVisible();
    await dlg.getByRole("button", { name: "Confirmer et remplacer" }).click();
    await expect(carteApi).toContainText("L'alerte a changé. Relisez-la avant de confirmer.");
    await expect(carteApi).toContainText("5 sur 6");

    // Lot A point 2 : en a_confirmer, lecture refusee faite avec lire_cves desactive puis reactive
    // -> badge sous "Lecture recue, non enregistree" dit "CVE : Non lue", tuile conserve 19.
    etatCourant = {
      ...etatCourant,
      en_cours: false,
      dernier_statut: "a_confirmer",
      etat_cves: "lue",
      etat_logiciels: "lue",
      etat_cves_recue: "non_lue",
      etat_logiciels_recue: "lue",
      alerte_reduction: { code: "logiciels_vides", disparues: 42, actives: 42 },
      compte: { ...etatCourant.compte, cves: 0, logiciels: 0 },
    };
    await page.reload();
    await expect(carteApi).toContainText("Lecture reçue, non enregistrée");
    await expect(carteApi).toContainText("CVE : Non lue");
    await expect(carteApi).not.toContainText("0 CVE");
    await expect(carteEtat(page).locator(".k-edr-tuile-valeur").nth(3)).toHaveText("19");

    // Critere 4 : Etat "non lue" -> "Non lue" affiche, jamais "0"
    reglagesApi.lire_cves = false;
    etatCourant = {
      ...etatCourant,
      dernier_statut: "ok",
      alerte_reduction: null,
      etat_cves: "non_lue",
      etat_logiciels: "lue",
      compte: { ...etatCourant.compte, cves: 0, logiciels: 42 },
    };
    await page.reload();
    await expect(carteApi).toContainText("CVE : Non lue");
    await expect(carteEtat(page).locator(".k-edr-tuile-valeur").nth(3)).toHaveText("Non lue");
    await capturer(page, "edr-api-non-lue", 1280, carteApi, 950);
  } finally {
    await page.unroute("**/api/edr/reglages");
    await page.unroute("**/api/edr/sources");
    await page.unroute("**/api/edr/api/etat");
    await page.unroute("**/api/edr/api/synchroniser");
  }
});

test("E4b : suivi du sondage apres enregistrement des reglages (en_cours false -> true -> false)", async ({ page }) => {
  let reglagesApi = {
    actif: true,
    mode: "api",
    url_api: "https://api-edr.exemple.test",
    lire_cves: true,
    lire_logiciels: true,
    frequence_heures: 6,
    delai_nouvel_essai_minutes: 60,
    duree_max_minutes: 5,
    seuil_obsolescence_jours: 7,
    seuil_alerte_heures: 48,
    conservation_jours: 30,
    conservation_sans_lecture_jours: 30,
    types_materiel_suivis_ids: [],
  };
  const maintenant = Date.now();
  const creationApi = new Date(maintenant - 4 * 3600_000).toISOString();
  const lectureApi = new Date(maintenant - 2 * 3600_000).toISOString();
  const essaiApres = new Date(maintenant - 110 * 60_000).toISOString();
  const prochainEssai = new Date(maintenant + 4 * 3600_000).toISOString();
  const etatBase = {
    en_cours: false,
    mode_actif: "api",
    source_active: true,
    url_configuree: true,
    hote_autorise_configure: true,
    secrets_configures: true,
    dernier_statut: "ok",
    dernier_motif: null,
    derniere_lecture_le: lectureApi,
    dernier_essai_le: lectureApi,
    prochain_essai_le: prochainEssai,
    etat_cves: "lue",
    etat_logiciels: "lue",
    alerte_reduction: null,
    compte: {
      lues: 14,
      nouvelles: 0,
      mises_a_jour: 14,
      disparues: 0,
      reapparues: 0,
      cves: 19,
      cves_ignorees: 0,
      logiciels: 42,
      colonnes_ignorees: 0,
      sans_date: 0,
    },
    cves_machine_inconnue: 0,
    logiciels_machine_inconnue: 0,
  };
  let enregistre = false;
  let appelsEtatApresEnregistrement = 0;

  await page.route("**/api/edr/reglages", (route) => {
    if (route.request().method() === "PUT") {
      enregistre = true;
      reglagesApi = { ...reglagesApi, ...route.request().postDataJSON() };
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(reglagesApi),
    });
  });
  let appelsSources = 0;
  await page.route("**/api/edr/sources", (route) => {
    appelsSources += 1;
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([
        {
          id: 901,
          nom: "ZZ-TEST-API-EDR",
          mode: "api",
          cree_le: creationApi,
          derniere_lecture_le: lectureApi,
          dernier_statut: "ok",
          dernier_motif: null,
          nb_machines: appelsEtatApresEnregistrement >= 3 ? 15 : 14,
          nb_disparues: 0,
          nb_cves: 19,
          nb_logiciels: 42,
        },
      ]),
    });
  });
  await page.route("**/api/edr/api/etat", (route) => {
    if (!enregistre) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(etatBase),
      });
    }
    appelsEtatApresEnregistrement += 1;
    const enCours = appelsEtatApresEnregistrement <= 2;
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ...etatBase,
        en_cours: enCours,
        dernier_essai_le: enCours ? etatBase.dernier_essai_le : essaiApres,
      }),
    });
  });

  try {
    // 1. Scenario d'origine sur Parametrage : enregistrer un reglage -> en_cours=true ->
    // "Tester la connexion" grise + message "Synchronisation API EDR en cours" -> sondage -> reactive + sources rechargees.
    await page.goto("/parametres?theme=jetons&onglet=integrations#source-edr");
    const carteConn = carteConnexionApi(page);
    const btnTester = carteConn.getByRole("button", { name: "Tester la connexion" });
    await expect(btnTester).toBeEnabled();
    const sourcesAvant = appelsSources;

    const champFreq = carteReglages(page).getByLabel("Fréquence de lecture API (heures)");
    await champFreq.fill("8");
    await carteReglages(page).getByRole("button", { name: "Enregistrer" }).click();

    await expect(btnTester).toBeDisabled();
    await expect(carteConn).toContainText("Synchronisation API EDR en cours");
    await expect(btnTester).toBeEnabled({ timeout: 8000 });
    expect(appelsEtatApresEnregistrement, "le sondage Parametrage doit relire /edr/api/etat apres en_cours=true").toBeGreaterThanOrEqual(3);
    expect(appelsSources, "le tableau des sources sur Parametrage doit se rafraichir a la fin du sondage").toBeGreaterThan(sourcesAvant);

    // 2. Variante Import > EDR : ouverture pendant en_cours=true -> "Synchroniser maintenant" grise puis reactive.
    appelsEtatApresEnregistrement = 0;
    await page.goto("/import?source=edr");
    const carteApi = carteSynchroApi(page);
    const btnSync = carteApi.getByRole("button", { name: "Synchroniser maintenant" });
    await expect(btnSync).toBeDisabled();
    await expect(btnSync).toBeEnabled({ timeout: 8000 });
    expect(appelsEtatApresEnregistrement, "le sondage Import doit relire /edr/api/etat apres en_cours=true").toBeGreaterThanOrEqual(3);
  } finally {
    await page.unroute("**/api/edr/reglages");
    await page.unroute("**/api/edr/sources");
    await page.unroute("**/api/edr/api/etat");
  }
});

test("PR 2 : onglets Import, source desactivee, lien Changements EDR et garde critere 16", async ({ page }) => {
  // Critere 10 : /import sans parametre ouvre Reprise de donnees inchangee.
  await page.goto("/import");
  await expect(page.getByRole("heading", { name: "Import", exact: true })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Reprise de données" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("heading", { name: "1. Type de fichier" })).toBeVisible();

  // Critere 5 : source desactivee sur Import > EDR -> avertissement + lien Parametrage + import CSV possible.
  await page.route("**/api/edr/reglages", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify({
      actif: false,
      mode: "csv",
      url_api: "",
      lire_cves: true,
      lire_logiciels: true,
      frequence_heures: 6,
      delai_nouvel_essai_minutes: 60,
      duree_max_minutes: 5,
      seuil_obsolescence_jours: 7,
      seuil_alerte_heures: 48,
      conservation_jours: 30,
      conservation_sans_lecture_jours: 30,
      types_materiel_suivis_ids: [],
    }),
  }));
  try {
    await page.getByRole("tab", { name: "EDR" }).click();
    await expect(page).toHaveURL(/\/import\?source=edr/);
    await expect(page.getByText("La source EDR est désactivée.")).toBeVisible();
    await expect(page.getByText(/Rien n'est rapproché.*30 jours/)).toBeVisible();
    await expect(page.getByRole("link", { name: "Activer la source dans le Paramétrage" })).toBeVisible();
    await expect(carteImport(page)).toBeVisible();
  } finally {
    await page.unroute("**/api/edr/reglages");
  }

  // Critere 11 : Changements EDR vide -> le bouton mene a /import?source=edr.
  await page.route("**/api/edr/changements?inclure_masquees=true", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify({ source_active: true, derniere_lecture_le: null, propositions: [] }),
  }));
  try {
    await page.goto("/materiel?vue=changements-edr");
    const btnImport = page.getByRole("link", { name: "Ouvrir Import, onglet EDR" });
    await expect(btnImport).toBeVisible();
    await btnImport.click();
    await expect(page).toHaveURL(/\/import\?source=edr/);
  } finally {
    await page.unroute("**/api/edr/changements?inclure_masquees=true");
  }

  // Critere 16 : reglages EDR modifies non enregistres + clic lien vers Import -> confirmation "Quitter sans enregistrer ?".
  await page.goto("/parametres?theme=jetons&onglet=integrations#source-edr");
  await expect(carteReglages(page)).toBeVisible();
  const champSeuil = carteReglages(page).getByLabel("Alerte si source sans import réussi (heures)");
  const valeurAvant = await champSeuil.inputValue();
  const valeurModifiee = valeurAvant === "72" ? "60" : "72";
  await champSeuil.fill(valeurModifiee);
  await expect(carteReglages(page).getByText("Modifications non enregistrées")).toBeVisible();

  const lienImport = carteReglages(page).getByRole("link", { name: "Administration > Import, onglet EDR" });
  await lienImport.click();
  const dlgQuitter = page.getByRole("dialog", { name: "Modifications non enregistrées" });
  await expect(dlgQuitter).toBeVisible();
  await expect(dlgQuitter).toContainText("Quitter sans enregistrer");

  // Annuler garde la page et la saisie.
  await dlgQuitter.getByRole("button", { name: "Annuler" }).click();
  await expect(dlgQuitter).toHaveCount(0);
  await expect(page).toHaveURL(/\/parametres\?theme=jetons&onglet=integrations/);
  await expect(champSeuil).toHaveValue(valeurModifiee);

  // Confirmer ouvre /import?source=edr.
  await lienImport.click();
  await expect(dlgQuitter).toBeVisible();
  await dlgQuitter.getByRole("button", { name: "Quitter", exact: true }).click();
  await expect(page).toHaveURL(/\/import\?source=edr/);
});
