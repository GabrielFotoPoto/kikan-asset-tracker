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

// Confirmation prouvee (lot 0c-2) : un assistant prepare une creation de salarie, la personne connectee la valide ou la
// refuse sur la carte rendue par Kikan. Donnees fictives (prefixe E2E-CF). Le jeton de l'assistant et la delegation ne sont
// jamais ecrits dans les messages du test.
import { randomBytes } from "node:crypto";
import { expect, test } from "@playwright/test";
import { PASSAGE, apiGet, apiPost, attendreFileVide, seConnecter } from "../lib/session.js";

const ENTITE = `E2E-CF-${PASSAGE}`;
let assistant = null;   // { id, jeton, delegation } : prepare une fois pour le fichier (meme session admin)
let numero = 0;

async function preparerAssistant(page) {
  if (assistant) return assistant;
  await apiPost(page.request, "/entites", { code: ENTITE, nom: `Filiale fictive ${PASSAGE}` });
  const jeton = await apiPost(page.request, "/integrations/tokens", {
    nom: `Assistant fictif ${PASSAGE}`, source: "e2e-assistant", droits: ["users_lecture", "users_ecriture", "referentiels_lecture"],
    portee_globale: true, mode_strict: true, jours: 1, usage: "assistant", roles_delegants: ["informatique"],
  });
  const delegation = await apiPost(page.request, "/delegations", { token_id: jeton.id });
  assistant = { id: jeton.id, jeton: jeton.jeton, delegation: delegation.delegation };
  return assistant;
}

// Simulation par l'assistant (son jeton + la delegation) : Kikan enregistre la demande et renvoie sa confirmation.
async function simuler(page, playwright, ext, donnees) {
  const a = await preparerAssistant(page);
  const externe = await playwright.request.newContext({ baseURL: test.info().project.use.baseURL, ignoreHTTPSErrors: true });
  try {
    const r = await externe.put(`/api/v1/users/${ext}?dry_run=true`, {
      headers: { Authorization: `Bearer ${a.jeton}`, "X-Kikan-Delegation": a.delegation },
      data: donnees,
    });
    expect(r.status(), "simulation par l'assistant").toBe(200);
    const corps = await r.json();
    expect(corps.confirmation, "la simulation renvoie une confirmation").toBeTruthy();
    return corps.confirmation;
  } finally {
    await externe.dispose();
  }
}

async function preparerCreation(page, playwright) {
  numero += 1;
  const ext = `e2e-cf-${PASSAGE.toLowerCase()}-${numero}`;
  const prenom = `Lea${PASSAGE}${numero}`;
  const donnees = { nom: "Fictif", prenom, matricule: `E2E-CF-${PASSAGE}-${numero}`, entite_code: ENTITE, service: null };
  const conf = await simuler(page, playwright, ext, donnees);
  return { conf, prenom, ext, donnees };
}

const ENTETES_CLIC = { "X-Kikan-Request": "1" };

const carte = (page) => page.locator("section.carte-kikan");

test("Carte : validation par la personne, double clic sans double ecriture, recu", async ({ page, playwright }) => {
  const { conf, prenom } = await preparerCreation(page, playwright);
  await page.goto(`/confirmations/${conf.id}`);
  await expect(carte(page)).toContainText("Récapitulatif Kikan - Création d'un salarié");
  await expect(carte(page)).toContainText(prenom);
  await expect(carte(page)).toContainText("non renseigné");   // les champs vides sont montres
  await expect(carte(page)).toContainText(/Expire dans [45]:\d\d/);
  await expect(carte(page)).toContainText(conf.empreinte.slice(0, 4));

  await carte(page).getByRole("button", { name: "Valider et créer le salarié" }).dblclick();
  await expect(carte(page)).toHaveAttribute("data-statut", "validee");
  await expect(carte(page)).toContainText(/Salarié créé : référence Kikan \d+/);
  await expect(carte(page)).toContainText("Validé par");

  const journal = await apiGet(page.request, "/audit?action=confirmation_validee&limit=50");
  const lignes = (Array.isArray(journal) ? journal : journal.items).filter((l) => l.target === `confirmations/${conf.id}`);
  expect(lignes.length, "une seule ecriture malgre le double clic").toBe(1);
  expect(lignes[0].confirme_par, "confirme par la personne connectee").toBeTruthy();

  const rejeu = await page.request.post(`/api/confirmations/${conf.id}/valider`, {
    headers: { "X-Kikan-Request": "1" }, data: { empreinte: conf.empreinte },
  });
  expect(rejeu.status(), "second clic : deja traitee").toBe(409);

  await page.reload();
  await expect(carte(page)).toHaveAttribute("data-statut", "validee");
  await expect(carte(page)).not.toContainText(prenom);   // contenu efface une fois la demande traitee
});

test("Carte : refus avec signalement, contenu efface", async ({ page, playwright }) => {
  const { conf, prenom } = await preparerCreation(page, playwright);
  await page.goto(`/confirmations/${conf.id}`);
  await carte(page).getByRole("button", { name: "Refuser" }).click();
  const fenetre = page.getByRole("alertdialog");
  await fenetre.getByLabel("Je n'ai pas demandé cette action").check();
  await fenetre.getByRole("button", { name: "Refuser la demande" }).click();
  await expect(carte(page)).toHaveAttribute("data-statut", "refusee");
  await expect(carte(page)).toContainText("Rien n'a été écrit");
  await expect(carte(page)).not.toContainText(prenom);
  await expect(carte(page).getByRole("button", { name: /Valider/ })).toHaveCount(0);
  await attendreFileVide(page.request);
  const journal = await apiGet(page.request, "/audit?action=confirmation_signalee&limit=50");
  expect((Array.isArray(journal) ? journal : journal.items).some((l) => l.target === `confirmations/${conf.id}`), "refus signale trace").toBeTruthy();
});

// Le rendu des caracteres invisibles (U+202E, sauts de ligne) est verifie par confirmations.test.js (valeurAffichee) : ici,
// l'isolation reelle dans le navigateur, sur une valeur ordinaire (le serveur pourra refuser ces caracteres en amont).
test("Carte : chaque valeur du recapitulatif isolee (<bdi>, unicode-bidi: isolate, pas de retour a la ligne force)", async ({ page, playwright }) => {
  const { conf, prenom } = await preparerCreation(page, playwright);
  await page.goto(`/confirmations/${conf.id}`);
  const valeur = carte(page).getByRole("row").filter({ hasText: "Prénom" }).locator("bdi");
  await expect(valeur).toHaveText(prenom);
  const style = await valeur.evaluate((e) => ({ bidi: getComputedStyle(e).unicodeBidi, blancs: getComputedStyle(e).whiteSpace, dir: e.dir }));
  expect(style).toEqual({ bidi: "isolate", blancs: "normal", dir: "auto" });
});

test("Carte : caracteres invisibles (dont U+3164, U+00AD, U+2800, U+E0100) refuses a la creation et rendus visibles si deja en base", async ({ page, playwright }) => {
  const a = await preparerAssistant(page);
  const externe = await playwright.request.newContext({ baseURL: test.info().project.use.baseURL, ignoreHTTPSErrors: true });
  try {
    for (const c of ["\u3164", "\u00AD", "\u2800", "\u{E0100}"]) {
      const r = await externe.put(`/api/v1/users/e2e-inv-${PASSAGE.toLowerCase()}?dry_run=true`, {
        headers: { Authorization: `Bearer ${a.jeton}`, "X-Kikan-Delegation": a.delegation },
        data: { nom: `Fictif${c}Test`, prenom: "Lea", matricule: `E2E-INV-${PASSAGE}`, entite_code: ENTITE, service: null },
      });
      expect(r.status(), "simulation renvoyee avec refus").toBe(200);
      const corps = await r.json();
      expect(corps.resultat, "caractere invisible refuse").toBe("refuse");
      expect(corps.confirmation, "aucune carte creee").toBeUndefined();
      expect(corps.message).toMatch(/Caractères invisibles ou de contrôle refusés : nom/);
    }
  } finally {
    await externe.dispose();
  }

  const { conf } = await preparerCreation(page, playwright);
  await page.route(`**/api/confirmations/${conf.id}`, async (route) => {
    const resp = await route.fetch();
    const corps = await resp.json();
    corps.recapitulatif = corps.recapitulatif.map((l) => (
      l.champ === "prenom" ? { ...l, valeur: "Lea\u3164\u00AD\u2028\u2029\u2800\u{E0100}Test" } : l
    ));
    await route.fulfill({ response: resp, json: corps });
  });
  await page.goto(`/confirmations/${conf.id}`);
  const valeur = carte(page).getByRole("row").filter({ hasText: "Prénom" }).locator("bdi");
  await expect(valeur).toHaveText("Lea[U+3164][U+00AD][U+2028][U+2029][U+2800][U+E0100]Test");
});

test("Carte : a echeance, montree expiree sans bouton (horloge avancee de 5 minutes)", async ({ page, playwright }) => {
  const { conf } = await preparerCreation(page, playwright);
  await page.clock.install();
  await page.goto(`/confirmations/${conf.id}`);
  await expect(carte(page)).toHaveAttribute("data-statut", "en_attente");
  await page.clock.fastForward("05:01");
  await expect(carte(page)).toHaveAttribute("data-statut", "expiree");
  await expect(carte(page).getByRole("status")).toContainText("Cette demande a expiré");   // annonce aux lecteurs d'ecran
  await expect(carte(page).getByRole("button", { name: /Valider/ })).toHaveCount(0);
});

test("Carte de modification : tableau avant / apres, champs inchanges replies", async ({ page, playwright }) => {
  const { conf: creation, ext, donnees } = await preparerCreation(page, playwright);
  const ecrit = await page.request.post(`/api/confirmations/${creation.id}/valider`, { headers: ENTETES_CLIC, data: { empreinte: creation.empreinte } });
  expect(ecrit.status(), "salarie fictif cree par une premiere validation").toBe(200);
  const email = `${ext}@exemple.test`;
  const conf = await simuler(page, playwright, ext, { ...donnees, email });

  await page.goto(`/confirmations/${conf.id}`);
  await expect(carte(page)).toContainText("Compléter une fiche salarié");
  const tableau = carte(page).getByRole("table").first();
  await expect(tableau.getByRole("columnheader", { name: "Avant" })).toBeVisible();
  await expect(tableau.getByRole("columnheader", { name: "Après" })).toBeVisible();
  const ligneEmail = tableau.getByRole("row").filter({ hasText: "E-mail" });
  await expect(ligneEmail).toContainText("non renseigné");
  await expect(ligneEmail).toContainText(email);
  await expect(ligneEmail).toHaveClass(/champ-change/);
  await expect(tableau).not.toContainText(donnees.prenom);   // inchange : replie, pas dans le tableau des changements

  const replies = carte(page).locator("details").filter({ has: page.getByText(/Champs inchangés \(\d+\)/) });
  await expect(replies).not.toHaveAttribute("open", "");
  await expect(replies.getByRole("cell", { name: donnees.prenom }).first()).toBeHidden();
  await replies.getByText(/Champs inchangés/).click();
  await expect(replies.getByRole("cell", { name: donnees.prenom }).first()).toBeVisible();
  await expect(carte(page).getByRole("button", { name: "Valider et compléter la fiche" })).toBeEnabled();
});

test("Carte de liaison : seuls les champs vides remplis sont des changements, les valeurs deja renseignees ne sont pas ecrites", async ({ page, playwright }) => {
  numero += 1;
  const id = `${PASSAGE.toLowerCase()}-${numero}`;
  const matricule = `E2E-CF-${PASSAGE}-L${numero}`;
  const email = `lie.${id}@exemple.test`;
  const autreEmail = `autre.${id}@exemple.test`;
  const fiche = await apiPost(page.request, "/users", { nom: "Fictif", prenom: `Lien${PASSAGE}`, matricule, email });
  const ext = `e2e-cf-lien-${id}`;
  const conf = await simuler(page, playwright, ext, { nom: "Fictif", prenom: `Lien${PASSAGE}`, matricule, email: autreEmail, entite_code: ENTITE });
  expect(conf.operation, "salarie retrouve par matricule").toBe("users.lier");

  await page.goto(`/confirmations/${conf.id}`);
  await expect(carte(page)).toContainText("Lier une fiche salarié existante et compléter les champs vides");
  const changes = carte(page).getByRole("table").first();
  await expect(changes.getByRole("row").filter({ hasText: "Identifiant externe" })).toContainText(ext);
  await expect(changes.getByRole("row").filter({ hasText: "Entité" })).toContainText(ENTITE);   // vide : rempli
  await expect(changes).not.toContainText("E-mail");   // deja renseigne : pas un changement
  await expect(carte(page)).toContainText("champ déjà renseigné, la fiche garde sa valeur");
  const ignoree = carte(page).getByRole("table").nth(1).getByRole("row").filter({ hasText: "E-mail" });
  await expect(ignoree).toContainText(email);
  await expect(ignoree).toContainText(autreEmail);

  await carte(page).getByRole("button", { name: "Valider et lier la fiche salarié" }).click();
  await expect(carte(page)).toHaveAttribute("data-statut", "validee");
  const apres = await apiGet(page.request, `/users/${fiche.id}`);
  expect(apres.email, "e-mail deja renseigne : jamais ecrase").toBe(email);
  expect(apres.entite_id, "entite vide : remplie").toBeTruthy();
});

test("Carte de liaison : un e-mail deja porte par une autre fiche est montre non ecrit, avec un motif neutre", async ({ page, playwright }) => {
  numero += 1;
  const id = `${PASSAGE.toLowerCase()}-${numero}`;
  const matricule = `E2E-CF-${PASSAGE}-P${numero}`;
  const emailPris = `pris.${id}@exemple.test`;
  await apiPost(page.request, "/users", { nom: "Porteur", prenom: `Porteur${PASSAGE}`, matricule: `${matricule}-B`, email: emailPris });
  const fiche = await apiPost(page.request, "/users", { nom: "Fictif", prenom: `Pris${PASSAGE}`, matricule });
  const ext = `e2e-cf-pris-${id}`;
  const conf = await simuler(page, playwright, ext, { nom: "Fictif", prenom: `Pris${PASSAGE}`, matricule, email: emailPris });
  expect(conf.operation, "salarie retrouve par matricule").toBe("users.lier");

  await page.goto(`/confirmations/${conf.id}`);
  await expect(carte(page)).toContainText("Lier une fiche salarié existante, sans la modifier");
  await expect(carte(page).getByRole("table").first()).not.toContainText("E-mail");   // jamais annonce rempli
  await expect(carte(page)).toContainText("Valeurs proposées non écrites : la fiche garde sa valeur");
  const ignoree = carte(page).getByRole("table").nth(1).getByRole("row").filter({ hasText: "E-mail" });
  await expect(ignoree).toContainText(emailPris);
  await expect(ignoree).toContainText("non renseigné");
  await expect(ignoree).toContainText("E-mail déjà utilisé");
  await expect(carte(page)).not.toContainText(`Porteur${PASSAGE}`);

  await carte(page).getByRole("button", { name: "Valider et lier la fiche salarié" }).click();
  await expect(carte(page)).toHaveAttribute("data-statut", "validee");
  const apres = await apiGet(page.request, `/users/${fiche.id}`);
  expect(apres.email ?? null, "e-mail pris par une autre fiche : jamais ecrit").toBeNull();
});

test("Clic refuse par le serveur (deja traitee ailleurs : 409) : message d'alerte, carte relue, sans bouton", async ({ page, playwright }) => {
  const { conf } = await preparerCreation(page, playwright);
  await page.goto(`/confirmations/${conf.id}`);
  const bouton = carte(page).getByRole("button", { name: "Valider et créer le salarié" });
  await expect(bouton).toBeEnabled();
  // La meme personne valide depuis un autre onglet : la carte ouverte ici ne le sait pas encore.
  const ailleurs = await page.request.post(`/api/confirmations/${conf.id}/valider`, { headers: ENTETES_CLIC, data: { empreinte: conf.empreinte } });
  expect(ailleurs.status()).toBe(200);
  const reponse = page.waitForResponse((r) => r.url().endsWith(`/confirmations/${conf.id}/valider`));
  await bouton.click();
  expect((await reponse).status(), "second clic").toBe(409);
  await expect(carte(page).getByRole("alert")).toContainText("déjà été traitée");
  await expect(carte(page)).toHaveAttribute("data-statut", "validee");
  await expect(carte(page).getByRole("button", { name: /Valider/ })).toHaveCount(0);
});

test("A valider : liste sans donnee du salarie, badge, puis ouverture de la carte", async ({ page, playwright }) => {
  const { conf, prenom } = await preparerCreation(page, playwright);
  await page.goto("/");
  const entree = page.getByRole("navigation", { name: "Navigation principale" }).getByRole("link", { name: /À valider/ });
  await expect(entree).toBeVisible();
  await expect(entree).toContainText(/\d/);
  await page.goto("/a-valider");
  const ligne = page.getByRole("row").filter({ has: page.locator(`a[href="/confirmations/${conf.id}"]`) });
  await expect(ligne).toContainText("Création d'un salarié");
  await expect(ligne).toContainText(`Filiale fictive ${PASSAGE}`);
  await expect(page.locator("main")).not.toContainText(prenom);
  const ouvrir = ligne.getByRole("link", { name: /^Ouvrir la demande \S+ : Création d'un salarié$/ });   // nom contextuel, sans le salarie
  await expect(ouvrir).toHaveText("Ouvrir");
  await ouvrir.click();
  await expect(carte(page)).toContainText(prenom);
});

test("Autre compte : meme page 404 que pour une demande inexistante, pas d'entree A valider", async ({ page, playwright, browser }) => {
  const { conf } = await preparerCreation(page, playwright);
  const autre = { username: `info.cf.${PASSAGE.toLowerCase()}`, password: `If-${randomBytes(12).toString("hex")}-Aa1` };
  await apiPost(page.request, "/auth/accounts", { ...autre, role: "informatique", nom_affiche: "Informatique essai" });
  const { baseURL } = test.info().project.use;
  const contexte = await browser.newContext({ baseURL, ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
  try {
    const vue = await contexte.newPage();
    await seConnecter(vue, autre);
    await expect(vue.getByRole("heading", { name: "Aujourd'hui" })).toBeVisible();
    // Depuis #486 l'entree existe pour tout compte dont un assistant est disponible (ici celui du fichier, role informatique) : on
    // l'attend, puis on verifie qu'elle n'annonce aucune demande. Attendre l'entree evite d'asserter avant la lecture du compteur.
    const entree = vue.getByRole("navigation", { name: "Navigation principale" }).getByRole("link", { name: /À valider/ });
    await expect(entree).toBeVisible();
    await expect(entree.locator(".k-nb-menu")).toHaveCount(0);
    const compteur = await vue.request.get("/api/confirmations/compteur");
    expect((await compteur.json()).en_attente, "demandes en attente d'un autre compte").toBe(0);
    await vue.goto(`/confirmations/${conf.id}`);
    await expect(vue.getByRole("heading", { name: "Page introuvable" })).toBeVisible();
    const pageAutre = await vue.locator("main").innerText();
    await vue.goto(`/confirmations/${"0".repeat(32)}`);
    await expect(vue.getByRole("heading", { name: "Page introuvable" })).toBeVisible();
    expect(await vue.locator("main").innerText(), "meme page, au caractere pres").toBe(pageAutre);
    const clic = await vue.request.post(`/api/confirmations/${conf.id}/valider`, {
      headers: { "X-Kikan-Request": "1" }, data: { empreinte: conf.empreinte },
    });
    expect(clic.status(), "validation par un autre compte").toBe(404);
  } finally {
    await contexte.close();
  }
});

test("Parametrage : jeton assistant (souple impossible), puis outil -> assistant par la fenetre de confirmation", async ({ page }) => {
  await page.goto("/parametres");
  await page.getByRole("tab", { name: "Jetons et assistant" }).click();
  await page.getByRole("navigation", { name: "Sections du paramétrage" }).getByRole("link", { name: "Intégrations", exact: true }).click();
  const nomAssistant = `Assistant ecran ${PASSAGE}`;

  await page.getByRole("button", { name: "Nouveau jeton…" }).click();
  const feuille = page.getByRole("dialog", { name: "Nouveau jeton" });
  await feuille.getByLabel("Nom du jeton").fill(nomAssistant);
  await feuille.getByRole("radio", { name: /^Outil automatique/ }).check();
  await feuille.getByRole("button", { name: "Suivant" }).click();
  await feuille.getByLabel("Toute l'organisation").check();
  await feuille.getByRole("button", { name: "Suivant" }).click();

  await feuille.locator("details.k-acc-droits > summary").click();
  await feuille.locator("details.k-droits-dom > summary", { hasText: "Tickets" }).click();
  const ecrireTickets = feuille.getByRole("checkbox", { name: /^Écrire les tickets/ });
  await ecrireTickets.check();   // coche en outil : retire du DOM en passant en assistant

  // Retour a l'etape 1 : bascule en assistant, verification des roles delegants obligatoires.
  await feuille.getByRole("button", { name: "Précédent" }).click();
  await feuille.getByRole("button", { name: "Précédent" }).click();
  await feuille.getByRole("radio", { name: /Assistant qui agit pour une personne connectée/ }).check();
  await expect(feuille.getByText(/Confirmation valable 5 minutes, délégation 30 minutes au plus/)).toBeVisible();
  await feuille.getByLabel("Rôle informatique").uncheck();
  await feuille.getByRole("button", { name: "Suivant" }).click();
  await expect(feuille.getByRole("alert")).toContainText("au moins un rôle");
  await feuille.getByLabel("Rôle RH").check();
  await feuille.getByRole("button", { name: "Suivant" }).click();
  await feuille.getByRole("button", { name: "Suivant" }).click();

  // En assistant : ni radio Souple ni droit tickets_ecriture dans la page, et pas de doublon (validation humaine).
  await expect(feuille.getByRole("radio", { name: /^Souple/ })).toHaveCount(0);
  await expect(ecrireTickets).toHaveCount(0);
  const domaines = feuille.locator("details.k-droits-dom");
  const nbDomaines = await domaines.count();
  for (let i = 0; i < nbDomaines; i += 1) {
    if (!(await domaines.nth(i).evaluate((el) => el.open))) {
      await domaines.nth(i).locator("summary").click();
    }
  }
  const libellesDroits = await feuille.locator("details.k-acc-droits label.k-case").allInnerTexts();
  expect(libellesDroits.length).toBeGreaterThan(10);
  for (const texte of libellesDroits) {
    expect(texte, texte).not.toMatch(/\(validation humaine\)/i);
    expect((texte.match(/validation humaine/gi) || []).length, texte).toBeLessThanOrEqual(1);
  }
  for (const nom of [/^Lire le matériel/, /^Lire les référentiels/]) {
    const c = feuille.getByRole("checkbox", { name: nom });
    if (await c.isChecked()) await c.uncheck();
  }
  await feuille.getByRole("button", { name: "Suivant" }).click();
  await expect(feuille.getByRole("alert")).toContainText("au moins un droit");
  await feuille.getByRole("checkbox", { name: /^Lire le matériel/ }).check();
  await feuille.getByRole("button", { name: "Suivant" }).click();

  await feuille.getByRole("radio", { name: /^Externe/ }).check();
  await feuille.getByRole("button", { name: "Suivant" }).click();
  await feuille.getByRole("button", { name: "Vérifier" }).click();
  await feuille.getByRole("button", { name: "Créer le jeton" }).click();
  await page.getByRole("dialog", { name: "Jeton créé" }).getByRole("button", { name: "J'ai noté le jeton, fermer" }).click();

  const ligneAssistant = page.getByRole("row").filter({ hasText: nomAssistant });
  await expect(ligneAssistant).toContainText("assistant");
  await expect(ligneAssistant).toContainText("délégué par : RH");
  await expect(ligneAssistant.getByRole("button", { name: /Passer en souple/ })).toHaveCount(0);

  const nomOutil = `Outil ecran ${PASSAGE}`;
  await page.getByRole("button", { name: "Nouveau jeton…" }).click();
  await feuille.getByLabel("Nom du jeton").fill(nomOutil);
  await feuille.getByRole("radio", { name: /^Outil automatique/ }).check();
  await feuille.getByRole("button", { name: "Suivant" }).click();
  await feuille.getByLabel("Toute l'organisation").check();
  await feuille.getByRole("button", { name: "Suivant" }).click();
  await feuille.getByRole("button", { name: "Suivant" }).click();
  await feuille.getByRole("radio", { name: /^Externe/ }).check();
  await feuille.getByRole("button", { name: "Suivant" }).click();
  await feuille.getByRole("button", { name: "Vérifier" }).click();
  await feuille.getByRole("button", { name: "Créer le jeton" }).click();
  await page.getByRole("dialog", { name: "Jeton créé" }).getByRole("button", { name: "J'ai noté le jeton, fermer" }).click();

  const ligneOutil = page.getByRole("row").filter({ hasText: nomOutil });
  await expect(ligneOutil).toContainText("outil");
  await ligneOutil.getByRole("button", { name: "Exiger la validation humaine…" }).click();
  const fenetre = page.getByRole("dialog");
  await expect(fenetre).toContainText("définitif");
  await fenetre.getByRole("button", { name: "Exiger la validation humaine" }).click();
  await expect(ligneOutil).toContainText("délégué par : RH");
  await expect(ligneOutil.getByRole("button", { name: /Exiger la validation humaine/ })).toHaveCount(0);
});

test("Journal d'audit : colonne et filtre Confirme par, refus signale en alerte", async ({ page, playwright }) => {
  // Une validation et un refus signale, prepares ici pour que le test se suffise a lui-meme.
  const entetes = { "X-Kikan-Request": "1" };
  const validee = (await preparerCreation(page, playwright)).conf;
  expect((await page.request.post(`/api/confirmations/${validee.id}/valider`, { headers: entetes, data: { empreinte: validee.empreinte } })).status()).toBe(200);
  const signalee = (await preparerCreation(page, playwright)).conf;
  expect((await page.request.post(`/api/confirmations/${signalee.id}/refuser`, { headers: entetes, data: { signaler: true } })).status()).toBe(200);
  await attendreFileVide(page.request);
  await page.goto("/journal");
  await page.getByLabel("Seulement les écritures confirmées").check();
  await page.getByRole("button", { name: "Filtrer" }).click();
  await expect(page).toHaveURL(/confirmees=1/);
  const tableau = page.getByRole("table", { name: "Journal d'audit, page affichée" });
  await expect(tableau.getByRole("columnheader", { name: "Confirmé par" })).toBeVisible();
  await expect(tableau).toContainText("confirmation_validee");
  await expect(tableau).not.toContainText("confirmation_creee");   // une simulation n'est confirmee par personne
  // A 1440 px : aucun defilement horizontal et le nom d'assistant dans Compte ne coupe pas au milieu d'un mot.
  const compte = tableau.locator("tbody tr", { hasText: `api:Assistant fictif ${PASSAGE}` }).first().locator(".k-coupe-mots");
  await expect(compte).toBeVisible();
  const renduCompte = await compte.evaluate((el) => {
    const cs = getComputedStyle(el);
    const noeud = el.firstChild;
    const plage = document.createRange();
    const mot = "api:Assistant";
    plage.setStart(noeud, 0);
    plage.setEnd(noeud, mot.length);
    const rects = [...plage.getClientRects()];
    return {
      overflowWrap: cs.overflowWrap,
      wordBreak: cs.wordBreak,
      lignesPremierMot: new Set(rects.map((r) => Math.round(r.top))).size,
      defilePage: document.documentElement.scrollWidth > document.documentElement.clientWidth,
      defileTableau: el.closest(".k-defile").scrollWidth > el.closest(".k-defile").clientWidth,
    };
  });
  expect(renduCompte.overflowWrap).toBe("break-word");
  expect(renduCompte.wordBreak).toBe("normal");
  expect(renduCompte.lignesPremierMot).toBe(1);
  expect(renduCompte.defilePage).toBe(false);
  expect(renduCompte.defileTableau).toBe(false);
  await page.getByLabel("Seulement les écritures confirmées").uncheck();
  await page.getByLabel("Action (début)").fill("confirmation_signalee");
  await page.getByRole("button", { name: "Filtrer" }).click();
  // Charte (lot 5) : la ligne en alerte porte le badge « Alerte » (le mot, plus seulement la couleur).
  await expect(tableau.getByRole("row").filter({ hasText: `confirmations/${signalee.id}` }).filter({ hasText: "Alerte" })).toBeVisible();
});
