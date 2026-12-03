/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

// Jetons d'integration (Parametrage > Integrations, lot E2 Nuit) : assistant de creation en 5 questions, 4 profils,
// 3 cartes de permissions, accordeon Personnaliser, score de preparation, simulation avec pastilles icone + mot,
// secret unique, modes strict/souple, plafond 365 jours, restriction reseau local/externe et revocation.
import { expect, test } from "@playwright/test";
import { PASSAGE } from "../lib/session.js";

const NOM_JETON = `Inventaire essai ${PASSAGE}`;

test("Jeton d'API en 5 questions : profils, 3 cartes, score, simulation, secret unique, modes et revocation", async ({ page, playwright }) => {
  await page.goto("/parametres");
  await page.getByRole("tab", { name: "Jetons et assistant" }).click();
  await page.getByRole("navigation", { name: "Sections du paramétrage" }).getByRole("link", { name: "Intégrations", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Jetons d'accès à l'API" })).toBeVisible();
  await expect(page.locator(".k-etat-chip", { hasText: "Nécessite votre confirmation" })).toBeVisible();

  await page.getByRole("button", { name: "Nouveau jeton…" }).click();
  const feuille = page.getByRole("dialog", { name: "Nouveau jeton" });
  await expect(feuille).toBeVisible();
  await expect(feuille.getByText("Question 1 sur 5")).toBeVisible();
  await expect(feuille.getByText("Score de préparation")).toBeVisible();

  // Les 4 profils sont proposes ; un nom absent bloque l'avancee.
  for (const profil of [/^Assistant parc/, /^Assistant RH/, /^Lecteur d'audit/, /^Sur mesure/]) {
    await expect(feuille.getByRole("radio", { name: profil })).toBeVisible();
  }
  await feuille.getByRole("button", { name: "Suivant" }).click();
  await expect(feuille.getByRole("alert")).toContainText("3 à 60 caractères");

  await feuille.getByLabel("Nom du jeton").fill(NOM_JETON);
  await feuille.getByRole("radio", { name: /^Outil automatique/ }).check();
  await feuille.getByRole("button", { name: "Suivant" }).click();

  // Question 2 : perimetre.
  await expect(feuille.getByRole("heading", { name: "2. Sur quel périmètre peut-il agir ?" })).toBeVisible();
  await feuille.getByLabel("Toute l'organisation").check();
  await feuille.getByRole("button", { name: "Suivant" }).click();

  // Question 3 : 3 cartes + accordeon Personnaliser + mode strict par defaut (choix radio).
  await expect(feuille.getByRole("heading", { name: "3. Que peut-il faire ?" })).toBeVisible();
  await expect(feuille.getByRole("region", { name: /^Lecture/ })).toBeVisible();
  await expect(feuille.getByRole("region", { name: /^Actions d'écriture directe/ })).toBeVisible();
  await expect(feuille.getByRole("region", { name: /^Jamais autorisé/ })).toBeVisible();

  await feuille.locator("details.k-acc-droits > summary").click();
  // Un droit reserve aux assistants n'existe pas dans le DOM pour un jeton outil.
  await feuille.locator("details.k-droits-dom > summary", { hasText: "Salariés" }).click();
  await expect(feuille.getByRole("checkbox", { name: /Supprimer des salariés/ })).toHaveCount(0);
  await expect(feuille.getByRole("radio", { name: /^Strict \(recommandé\)/ })).toBeChecked();
  await expect(feuille.getByRole("radio", { name: /^Souple/ })).toBeVisible();
  await feuille.getByRole("button", { name: "Suivant" }).click();

  // Question 4 : hebergement (externe choisi ici pour appeler /api/v1/me depuis le contexte Playwright).
  await expect(feuille.getByRole("heading", { name: "4. Où est-il hébergé ?" })).toBeVisible();
  await expect(feuille.getByRole("radio", { name: /^En local/ })).toBeChecked();
  await feuille.getByRole("radio", { name: /^Externe/ }).check();
  await expect(feuille.getByText("Avis du DPO nécessaire.")).toBeVisible();
  await feuille.getByRole("button", { name: "Suivant" }).click();

  // Question 5 : duree (plafond 365 jours verifie).
  await expect(feuille.getByRole("heading", { name: "5. Combien de temps doit-il fonctionner ?" })).toBeVisible();
  await feuille.getByRole("radio", { name: /^Autre durée/ }).check();
  await feuille.getByLabel("Nombre de jours (1 à 365)").fill("366");
  await feuille.getByRole("button", { name: "Vérifier" }).click();
  await expect(feuille.getByRole("alert")).toContainText("365 jours");
  await feuille.getByLabel("Nombre de jours (1 à 365)").fill("7");
  await feuille.getByRole("button", { name: "Vérifier" }).click();

  // Etape 6 : verification, score de preparation et simulation locale sans aucune requete reseau.
  await expect(feuille.getByRole("heading", { name: "Vérification avant création" })).toBeVisible();
  await expect(feuille.locator(".k-etat-chip", { hasText: "Aperçu seulement" })).toBeVisible();

  const requetesPendantEssai = [];
  const ecouterRequete = (req) => requetesPendantEssai.push(`${req.method()} ${req.url()}`);
  page.on("request", ecouterRequete);
  try {
    await feuille.getByRole("button", { name: /Simuler une action permise/ }).click();
    const resSim = feuille.getByRole("region", { name: "Résultat de la simulation" });
    await expect(resSim.locator(".k-etat-chip", { hasText: "Simulation" })).toBeVisible();
    await expect(resSim.locator(".k-etat-chip", { hasText: "Aperçu seulement" })).toBeVisible();

    await feuille.getByRole("button", { name: "Simuler une action interdite" }).click();
    await expect(resSim.locator(".k-etat-chip", { hasText: "Refusé : jamais autorisé" })).toBeVisible();
  } finally {
    page.off("request", ecouterRequete);
  }
  expect(requetesPendantEssai, "aucune requete reseau pendant Essayer avant de creer").toEqual([]);

  await feuille.getByRole("button", { name: "Créer le jeton" }).click();

  const cree = page.getByRole("dialog", { name: "Jeton créé" });
  await expect(cree.getByRole("alert")).toContainText("plus jamais affichée");
  const secret = (await cree.locator("code.k-secret-affiche").innerText()).trim();
  expect(secret.length, "longueur du secret").toBeGreaterThan(30);
  expect(page.url(), "le secret ne figure jamais dans l'URL").not.toContain(secret);
  expect(page.url(), "le prefixe du secret ne figure pas dans l'URL").not.toContain(secret.slice(0, 8));

  const externe = await playwright.request.newContext({ baseURL: test.info().project.use.baseURL, ignoreHTTPSErrors: true });
  const avecJeton = { headers: { Authorization: `Bearer ${secret}` } };
  try {
    const moi = await externe.get("/api/v1/me", avecJeton);
    expect(moi.status(), "jeton actif accepte").toBe(200);
    expect((await moi.json()).nom).toBe(NOM_JETON);
    expect((await externe.get("/api/v1/me")).status(), "sans jeton : refuse").toBe(401);

    await cree.getByRole("button", { name: "J'ai noté le jeton, fermer" }).click();
    await expect(page.locator("code.k-secret-affiche")).toHaveCount(0);
    expect(page.url(), "le secret reste hors de l'URL apres fermeture").not.toContain(secret);

    const ligne = page.getByRole("row").filter({ hasText: NOM_JETON });
    await expect(ligne).toContainText("actif");
    await expect(ligne).toContainText("strict");

    // Consultation des 3 cartes de permissions sur un jeton existant.
    await ligne.getByRole("button", { name: `Voir les droits du jeton ${NOM_JETON}` }).click();
    const detail = page.getByRole("dialog", { name: `Droits du jeton « ${NOM_JETON} »` });
    await expect(detail.getByRole("region", { name: /^Lecture/ })).toBeVisible();
    await expect(detail.getByRole("region", { name: /^Jamais autorisé/ })).toBeVisible();
    await detail.getByRole("button", { name: "Fermer" }).last().click();

    // Bascule strict <-> souple sur un jeton outil.
    await ligne.getByRole("button", { name: "Passer en souple…" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Passer en souple" }).click();
    await expect(ligne).toContainText("souple");
    await ligne.getByRole("button", { name: "Passer en strict…" }).click();
    await page.getByRole("dialog", { name: /Passer le jeton .* en mode strict/ }).getByRole("button", { name: "Passer en strict" }).click();
    await expect(ligne).toContainText("strict");

    // Revocation immediate : les actions disparaissent de la ligne et /v1 refuse le jeton.
    await ligne.getByRole("button", { name: `Révoquer le jeton ${NOM_JETON}` }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Confirmer la révocation" }).click();
    await expect(ligne).toContainText("révoqué");
    await expect(ligne.getByRole("button", { name: "Restreindre…" })).toHaveCount(0);

    expect((await externe.get("/api/v1/me", avecJeton)).status(), "jeton revoque : refuse").toBe(401);
  } finally {
    await externe.dispose();
  }
});

test("Jeton local : creation assistant, restriction sans radio Externe, elargissement 422 et 320 px", async ({ page }) => {
  const nom = `Jeton local ${PASSAGE}`;
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/parametres?onglet=integrations");
  await expect(page.getByRole("heading", { name: "Jetons d'accès à l'API" })).toBeVisible();

  await page.getByRole("button", { name: "Nouveau jeton…" }).click();
  const feuille = page.getByRole("dialog", { name: "Nouveau jeton" });
  await feuille.getByLabel("Nom du jeton").fill(nom);
  await feuille.getByLabel("Système d'origine (identifiant court)").fill("ia-locale");
  await expect(feuille.getByRole("radio", { name: /^Assistant parc/ })).toBeChecked();
  await feuille.getByRole("button", { name: "Suivant" }).click();

  await feuille.getByLabel("Toute l'organisation").check();
  await feuille.getByRole("button", { name: "Suivant" }).click();

  // En usage assistant : carte jaune « Actions avec votre confirmation » et aucun radio Strict/Souple.
  await expect(feuille.getByRole("region", { name: /^Actions avec votre confirmation/ })).toBeVisible();
  await expect(feuille.getByRole("radio", { name: /^Souple/ })).toHaveCount(0);
  await feuille.getByRole("button", { name: "Suivant" }).click();

  // En local : au moins une adresse est obligatoire.
  await expect(feuille.getByRole("radio", { name: /^En local/ })).toBeChecked();
  await feuille.getByRole("button", { name: "Suivant" }).click();
  await expect(feuille.getByRole("alert")).toContainText("adresse IP ou plage CIDR");

  await feuille.getByLabel("Adresses autorisées (CIDR, obligatoire)").fill("192.0.2.10, 192.0.2.20");
  await feuille.getByRole("button", { name: "Suivant" }).click();

  await expect(feuille.getByRole("radio", { name: /^90 jours/ })).toBeChecked();
  await feuille.getByRole("button", { name: "Vérifier" }).click();

  await feuille.getByRole("button", { name: /Simuler une action permise/ }).click();
  await expect(feuille.getByRole("region", { name: "Résultat de la simulation" })
    .locator(".k-etat-chip", { hasText: "Nécessite votre confirmation" })).toBeVisible();
  await feuille.getByRole("button", { name: "Créer le jeton" }).click();

  const cree = page.getByRole("dialog", { name: "Jeton créé" });
  await expect(cree.locator(".k-etat-chip", { hasText: "Nécessite votre confirmation" })).toBeVisible();
  await expect(cree.getByRole("alert")).toContainText("plus jamais affichée");
  await cree.getByRole("button", { name: "J'ai noté le jeton, fermer" }).click();

  const ligne = page.getByRole("row").filter({ hasText: nom });
  await expect(ligne).toContainText("local : 192.0.2.10/32, 192.0.2.20/32");

  // Restriction : un jeton deja local ne propose plus le radio « Externe » dans la page.
  await ligne.getByRole("button", { name: "Restreindre…" }).click();
  const dialogue = page.getByRole("dialog", { name: new RegExp(`Restreindre l'accès réseau du jeton « ${nom} »`) });
  await expect(dialogue.getByRole("radio", { name: /^Externe/ })).toHaveCount(0);
  await dialogue.getByLabel("Adresses autorisées").fill("192.0.2.10");
  await dialogue.getByRole("button", { name: "Restreindre" }).click();

  await expect(page.getByRole("status").filter({ hasText: `Jeton « ${nom} » : accès réseau restreint.` })).toBeVisible();
  await expect(ligne).toContainText("local : 192.0.2.10/32");
  await expect(ligne).not.toContainText("192.0.2.20");

  // Tentative d'elargissement : refusee en 422 avec message explicite en clair.
  await ligne.getByRole("button", { name: "Restreindre…" }).click();
  await expect(dialogue).toBeVisible();
  await dialogue.getByLabel("Adresses autorisées").fill("192.0.2.10, 192.0.2.30");
  await dialogue.getByRole("button", { name: "Restreindre" }).click();

  await expect(page.getByRole("alert").filter({ hasText: "élargirait l'accès du jeton" }))
    .toContainText("créez un nouveau jeton");
  await expect(ligne).toContainText("local : 192.0.2.10/32");
  await expect(ligne).not.toContainText("192.0.2.30");

  // Pas de defilement horizontal a 1440 px ni a 320 px (page et assistant ouvert).
  const verificationLargeur = async (largeur) => {
    await page.setViewportSize({ width: largeur, height: 900 });
    const mesures = await page.evaluate(() => ({
      page: document.documentElement.scrollWidth > document.documentElement.clientWidth,
      zones: [...document.querySelectorAll("#contenu .k-defile")].filter((z) => z.scrollWidth > z.clientWidth).length,
    }));
    expect(mesures.page, `defilement horizontal de la page a ${largeur} px`).toBe(false);
    if (largeur === 320) expect(mesures.zones, `tableau empile a ${largeur} px`).toBe(0);
  };
  await verificationLargeur(1440);
  await verificationLargeur(320);

  await page.getByRole("button", { name: "Nouveau jeton…" }).click();
  await expect(feuille).toBeVisible();
  const debordeDialogue = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(debordeDialogue, "defilement horizontal avec l'assistant ouvert a 320 px").toBe(false);
  await feuille.getByRole("button", { name: "Fermer sans créer" }).click();

  // Trace visible dans le journal d'audit.
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/journal");
  await page.getByLabel("Action (début)").fill("jeton_api_reseau_restreint");
  await page.getByRole("button", { name: "Filtrer" }).click();
  const tableau = page.getByRole("table", { name: "Journal d'audit, page affichée" });
  const trace = tableau.locator("tbody tr", { hasText: nom }).first();
  await expect(trace).toContainText("jeton_api_reseau_restreint");
  await expect(trace).toContainText("local [192.0.2.10/32,192.0.2.20/32] -> local [192.0.2.10/32]");
});
