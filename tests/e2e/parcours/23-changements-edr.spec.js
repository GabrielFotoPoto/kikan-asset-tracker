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

// Lot Changements EDR, PR 3/10 : ecran « Changements EDR » sous Parc > Materiel,
// encart « Vu par l'EDR » sur la fiche materiel, gestes, 409 et controle des droits.
import { expect, test } from "@playwright/test";
import { simulerChangementsEdr, simulerChangementsEdrFiches } from "../accessibilite/simulations.js";
import { PASSAGE, apiPost } from "../lib/session.js";

const EMP_A = "a".repeat(64);
const EMP_B = "b".repeat(64);

test("Changements EDR : source desactivee affiche le message sans liste (C2)", async ({ page }) => {
  await page.route(/\/api\/edr\/changements(\?.*)?$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        source_active: false,
        mode_actif: "csv",
        source_injoignable: false,
        avertissement: null,
        derniere_lecture_le: null,
        seuil_obsolescence_jours: 30,
        total_propositions: 0,
        nb_masquees: 0,
        compteurs_par_genre: {},
        propositions: [],
        rattachees: [],
      }),
    }));

  await page.goto("/materiel?vue=changements-edr");
  await expect(page.getByRole("heading", { name: "Changements EDR" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Source désactivée" })).toBeVisible();
  await expect(page.getByRole("table")).toHaveCount(0);
});

test("Changements EDR : source injoignable affiche avertissement et derniere copie (C3)", async ({ page }) => {
  await page.route(/\/api\/edr\/changements(\?.*)?$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        source_active: true,
        mode_actif: "api",
        source_injoignable: true,
        avertissement: "Source EDR injoignable : propositions calculées sur la dernière copie disponible.",
        derniere_lecture_le: "2026-12-28T06:00:00Z",
        seuil_obsolescence_jours: 30,
        total_propositions: 1,
        nb_masquees: 0,
        compteurs_par_genre: { nouvelle_machine: 1 },
        propositions: [
          {
            source_id: 1, machine_edr_id: 101, id_edr: "edr-pc-001", genre: "nouvelle_machine",
            empreinte: EMP_A, nom_hote: "ZZ-TEST-PC-001", numero_serie: "DEMO-SN-0001",
            os_nom: "Windows 11", os_type: "desktop", os_version: "24H2",
            categorie: "poste", etat: "absente", a_part: false, groupable: true, preselectionnable: true,
            asset_id: null, candidats_asset_ids: [], avant: null, apres: "ZZ-TEST-PC-001",
            derniere_vue_le: "2026-12-28T06:00:00Z", jours_absence: null, masquee: false, decision: null, jusqu_au: null,
          },
        ],
        rattachees: [],
      }),
    }));

  await page.goto("/materiel?vue=changements-edr");
  await expect(page.locator(".k-edr-avert")).toContainText("Source injoignable");
  await expect(page.getByText("ZZ-TEST-PC-001")).toBeVisible();
});

test("Changements EDR : preselection prudente, evolutions alignees serveur, et conflit 409", async ({ page }) => {
  let majChargee = false;
  await simulerChangementsEdrFiches(page);
  await page.route(/\/api\/edr\/changements(\?.*)?$/, async (route) => {
    if (route.request().method() !== "GET" || !majChargee) return route.fallback();
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        source_active: true,
        mode_actif: "api",
        source_injoignable: false,
        avertissement: null,
        derniere_lecture_le: "2026-12-31T06:00:00Z",
        seuil_obsolescence_jours: 30,
        total_propositions: 1,
        nb_masquees: 0,
        compteurs_par_genre: { nouvelle_machine: 1 },
        propositions: [
          {
            source_id: 1, machine_edr_id: 101, id_edr: "edr-pc-001", genre: "nouvelle_machine",
            empreinte: EMP_B, nom_hote: "ZZ-TEST-PC-001-MAJ", numero_serie: "DEMO-SN-0001",
            os_nom: "Windows 11", os_type: "desktop", os_version: "24H2",
            categorie: "poste", etat: "absente", a_part: false, groupable: true, preselectionnable: true,
            asset_id: null, candidats_asset_ids: [], avant: null, apres: "ZZ-TEST-PC-001-MAJ",
            derniere_vue_le: "2026-12-31T06:00:00Z", jours_absence: null, masquee: false, decision: null, jusqu_au: null,
          },
        ],
        rattachees: [],
      }),
    });
  });
  await page.route(/\/api\/assets\/catalogue\/types$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(["PC portable", "PC fixe", "Serveur"]),
    }));
  await page.route(/\/api\/entites$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([{ id: 1, nom: "ZZ-TEST-Entité A", code: "ZZ-A" }]),
    }));
  await page.route(/\/api\/edr\/changements\/accepter$/, (route) => {
    majChargee = true;
    return route.fulfill({
      status: 409,
      contentType: "application/json",
      body: JSON.stringify({
        nb_crees: 0,
        nb_conflits: 1,
        resultats: [
          {
            source_id: 1,
            id_edr: "edr-pc-001",
            genre: "nouvelle_machine",
            statut: "conflit",
            asset_id: null,
            identifiant_interne: null,
            message: "La proposition ou la fiche a changé depuis l'affichage.",
            proposition_actuelle: {
              source_id: 1, machine_edr_id: 101, id_edr: "edr-pc-001", genre: "nouvelle_machine",
              empreinte: EMP_B, nom_hote: "ZZ-TEST-PC-001-MAJ", numero_serie: "DEMO-SN-0001",
              os_nom: "Windows 11", os_type: "desktop", os_version: "24H2",
              categorie: "poste", etat: "absente", a_part: false, groupable: true, preselectionnable: true,
              asset_id: null, candidats_asset_ids: [], avant: null, apres: "ZZ-TEST-PC-001-MAJ",
              derniere_vue_le: "2026-12-31T06:00:00Z", jours_absence: null, masquee: false, decision: null, jusqu_au: null,
            },
          },
        ],
      }),
    });
  });

  await page.goto("/materiel?vue=changements-edr");
  await expect(page.getByText("ZZ-TEST-PC-001")).toBeVisible();
  await expect(page.getByText("ZZ-TEST-MOB-001")).toBeVisible();
  await expect(page.getByText("ZZ-TEST-SRV-001")).toBeVisible();

  // Evolutions affichees avec bouton Accepter pour nom_change, serie_changee, rattachement, serie_double (et jamais plus_vue)
  const tableauEvolutions = page.getByRole("table", { name: "Changements sur des fiches existantes" });
  await expect(tableauEvolutions).toBeVisible();
  await expect(tableauEvolutions.getByRole("link", { name: "ZZ-TEST-PC-020" })).toBeVisible();
  await expect(tableauEvolutions.getByRole("link", { name: "ZZ-TEST-PC-030" })).toBeVisible();
  await expect(tableauEvolutions.getByRole("link", { name: "ZZ-TEST-PC-031" })).toBeVisible();
  await expect(tableauEvolutions).toContainText("Dernière vue le");
  await expect(tableauEvolutions).toContainText("Plus vue depuis 45 jours");
  const lignePlusVue = tableauEvolutions.getByRole("row", { name: /Plus vue/ });
  await expect(lignePlusVue.getByRole("button", { name: /^Accepter$/ })).toHaveCount(0);
  await expect(lignePlusVue.getByRole("checkbox")).toHaveCount(0);
  // Conflit serie_double : selecteur sans choix par defaut, bouton Accepter desactive tant qu'aucune fiche n'est choisie
  const ligneConflit = tableauEvolutions.getByRole("row", { name: /Série en double/ });
  const selectConflit = ligneConflit.getByRole("combobox", { name: /Choisir la fiche/ });
  await expect(selectConflit).toHaveValue("");
  await expect(ligneConflit.getByRole("button", { name: /^Accepter$/ })).toBeDisabled();

  // Cocher les absentes ne coche ni le mobile sans serie ni le serveur
  await page.getByRole("button", { name: "Cocher les lignes « Absente » affichées" }).click();
  await expect(page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-PC-001" })).toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-MOB-001" })).not.toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-SRV-001" })).not.toBeChecked();

  // Choisir type et entite, confirmer, puis verifier bilan 409 + rechargement + decochage
  await page.getByLabel("Type pour la sélection").selectOption({ index: 1 });
  await page.getByLabel("Entité").selectOption({ label: "ZZ-TEST-Entité A" });
  await page.getByRole("button", { name: "Accepter la sélection..." }).click();
  await page.getByRole("button", { name: "Créer les fiches" }).click();

  await expect(page.locator(".k-edr-avert")).toContainText("ont changé depuis l'affichage");
  const tableauBilan = page.getByRole("table", { name: "Bilan de l'import" });
  await expect(tableauBilan).toBeVisible();
  await expect(tableauBilan).toContainText("La proposition ou la fiche a changé depuis l'affichage.");

  await page.getByRole("button", { name: "Revenir à la liste" }).click();
  await expect(page.getByText("ZZ-TEST-PC-001-MAJ")).toBeVisible();
  await expect(page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-PC-001-MAJ" })).not.toBeChecked();
});

test("Changements EDR : 409 avec creation partielle affiche le bilan, le motif reel et decoche le conflit", async ({ page }) => {
  let apresAccept = false;
  await simulerChangementsEdrFiches(page);
  await page.route(/\/api\/edr\/changements(\?.*)?$/, async (route) => {
    if (route.request().method() !== "GET" || !apresAccept) return route.fallback();
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        source_active: true,
        mode_actif: "api",
        source_injoignable: false,
        avertissement: null,
        derniere_lecture_le: "2026-12-31T06:00:00Z",
        seuil_obsolescence_jours: 30,
        total_propositions: 1,
        nb_masquees: 0,
        compteurs_par_genre: { nouvelle_machine: 1 },
        propositions: [
          {
            source_id: 1, machine_edr_id: 103, id_edr: "edr-srv-001", genre: "nouvelle_machine",
            empreinte: "c".repeat(64), nom_hote: "ZZ-TEST-SRV-001", numero_serie: "DEMO-SN-0101",
            os_nom: "Windows Server 2022", os_type: "server", os_version: "21H2",
            categorie: "serveur", etat: "serveur", a_part: false, groupable: true, preselectionnable: false,
            asset_id: null, candidats_asset_ids: [], avant: null, apres: "ZZ-TEST-SRV-001",
            derniere_vue_le: "2026-12-31T06:00:00Z", jours_absence: null, masquee: false, decision: null, jusqu_au: null,
          },
        ],
        rattachees: [],
      }),
    });
  });
  await page.route(/\/api\/assets\/catalogue\/types$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(["PC portable", "Serveur"]) }));
  await page.route(/\/api\/entites$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([{ id: 1, nom: "ZZ-TEST-Entité A", code: "ZZ-A" }]) }));
  await page.route(/\/api\/edr\/changements\/accepter$/, (route) => {
    apresAccept = true;
    return route.fulfill({
      status: 409,
      contentType: "application/json",
      body: JSON.stringify({
        nb_crees: 1,
        nb_conflits: 1,
        resultats: [
          {
            source_id: 1, id_edr: "edr-pc-001", genre: "nouvelle_machine", statut: "cree",
            asset_id: 901, identifiant_interne: "ZZ-TEST-PC-001", message: null, proposition_actuelle: null,
          },
          {
            source_id: 1, id_edr: "edr-srv-001", genre: "nouvelle_machine", statut: "conflit",
            asset_id: null, identifiant_interne: null,
            message: "Numéro de série déjà utilisé par une fiche existante.",
            proposition_actuelle: {
              source_id: 1, machine_edr_id: 103, id_edr: "edr-srv-001", genre: "nouvelle_machine",
              empreinte: "c".repeat(64), nom_hote: "ZZ-TEST-SRV-001", numero_serie: "DEMO-SN-0101",
              os_nom: "Windows Server 2022", os_type: "server", os_version: "21H2",
              categorie: "serveur", etat: "serveur", a_part: false, groupable: true, preselectionnable: false,
              asset_id: null, candidats_asset_ids: [], avant: null, apres: "ZZ-TEST-SRV-001",
              derniere_vue_le: "2026-12-31T06:00:00Z", jours_absence: null, masquee: false, decision: null, jusqu_au: null,
            },
          },
        ],
      }),
    });
  });

  await page.goto("/materiel?vue=changements-edr");
  await page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-PC-001" }).check();
  await page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-SRV-001" }).check();
  await page.getByLabel("Type pour la sélection").selectOption({ index: 1 });
  await page.getByLabel("Entité").selectOption({ label: "ZZ-TEST-Entité A" });
  await page.getByRole("button", { name: "Accepter la sélection..." }).click();
  await page.getByRole("button", { name: "Créer les fiches" }).click();

  await expect(page.locator(".k-edr-avert")).toContainText("n'ont pas pu être acceptées");
  await expect(page.locator(".k-edr-avert")).not.toContainText("ont changé");
  const tableauBilan = page.getByRole("table", { name: "Bilan de l'import" });
  await expect(tableauBilan).toContainText("ZZ-TEST-PC-001");
  await expect(tableauBilan).toContainText("Créé en stock");
  await expect(tableauBilan).toContainText("ZZ-TEST-SRV-001");
  await expect(tableauBilan).toContainText("Numéro de série déjà utilisé par une fiche existante.");

  await page.getByRole("button", { name: "Revenir à la liste" }).click();
  await expect(page.getByText("ZZ-TEST-PC-001")).toHaveCount(0);
  await expect(page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-SRV-001" })).not.toBeChecked();
});

test("Changements EDR : 409 sans proposition_actuelle affiche le bilan et retire la ligne perimee", async ({ page }) => {
  let apresAccept = false;
  await simulerChangementsEdrFiches(page);
  await page.route(/\/api\/edr\/changements(\?.*)?$/, async (route) => {
    if (route.request().method() !== "GET" || !apresAccept) return route.fallback();
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        source_active: true,
        mode_actif: "api",
        source_injoignable: false,
        avertissement: null,
        derniere_lecture_le: "2026-12-31T06:00:00Z",
        seuil_obsolescence_jours: 30,
        total_propositions: 0,
        nb_masquees: 0,
        compteurs_par_genre: {},
        propositions: [],
        rattachees: [],
      }),
    });
  });
  await page.route(/\/api\/assets\/catalogue\/types$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(["PC portable"]) }));
  await page.route(/\/api\/entites$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([{ id: 1, nom: "ZZ-TEST-Entité A", code: "ZZ-A" }]) }));
  await page.route(/\/api\/edr\/changements\/accepter$/, (route) => {
    apresAccept = true;
    return route.fulfill({
      status: 409,
      contentType: "application/json",
      body: JSON.stringify({
        nb_crees: 0,
        nb_conflits: 1,
        resultats: [
          {
            source_id: 1, id_edr: "edr-pc-001", genre: "nouvelle_machine", statut: "conflit",
            asset_id: null, identifiant_interne: null,
            message: "Machine EDR introuvable ou disparue.",
            proposition_actuelle: null,
          },
        ],
      }),
    });
  });

  await page.goto("/materiel?vue=changements-edr");
  await page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-PC-001" }).check();
  await page.getByLabel("Type pour la sélection").selectOption({ index: 1 });
  await page.getByLabel("Entité").selectOption({ label: "ZZ-TEST-Entité A" });
  await page.getByRole("button", { name: "Accepter la sélection..." }).click();
  await page.getByRole("button", { name: "Créer les fiches" }).click();

  const tableauBilan = page.getByRole("table", { name: "Bilan de l'import" });
  await expect(tableauBilan).toBeVisible();
  await expect(tableauBilan).toContainText("Machine EDR introuvable ou disparue.");

  await page.getByRole("button", { name: "Revenir à la liste" }).click();
  await expect(page.getByText("ZZ-TEST-PC-001")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Rien à valider" })).toBeVisible();
});

test("Changements EDR : 409 sur Ignorer recharge la liste et conserve le message d'erreur", async ({ page }) => {
  let nbLectures = 0;
  await simulerChangementsEdrFiches(page);
  await page.route(/\/api\/edr\/changements(\?.*)?$/, async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    nbLectures += 1;
    return route.fallback();
  });
  await page.route(/\/api\/edr\/changements\/ignorer$/, (route) =>
    route.fulfill({
      status: 409,
      contentType: "application/json",
      body: JSON.stringify({ detail: "La proposition a changé depuis l'affichage : rechargez la liste." }),
    }));

  await page.goto("/materiel?vue=changements-edr");
  await expect(page.getByText("ZZ-TEST-PC-001")).toBeVisible();
  const lecturesAvant = nbLectures;

  await page.getByRole("row", { name: /ZZ-TEST-PC-001/ }).getByRole("button", { name: "Ignorer" }).click();
  await expect(page.locator(".k-edr-avert")).toContainText("La proposition a changé depuis l'affichage");
  expect(nbLectures).toBeGreaterThan(lecturesAvant);
});

test("Changements EDR : echec de Vus par Kikan seulement sans boucle, avec bouton Reessayer", async ({ page }) => {
  let nbAppelsReglages = 0;
  let enEchec = true;
  await simulerChangementsEdrFiches(page);
  await page.route(/\/api\/edr\/reglages$/, (route) => {
    nbAppelsReglages += 1;
    if (enEchec) {
      return route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Erreur serveur simulee" }),
      });
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ types_materiel_suivis_ids: [10] }),
    });
  });
  await page.route(/\/api\/parametres\/types$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([{ id: 10, nom: "PC portable" }, { id: 11, nom: "PC fixe" }]),
    }));

  await page.goto("/materiel?vue=changements-edr");
  await page.getByRole("button", { name: "Vus par Kikan seulement" }).click();

  await expect(page.locator(".k-edr-avert")).toContainText("Erreur serveur simulee");
  await expect(page.getByRole("button", { name: "Réessayer" })).toBeVisible();
  await expect(page.getByText("Tous les matériels des types suivis sont vus")).toHaveCount(0);

  await page.waitForTimeout(400);
  expect(nbAppelsReglages).toBe(1);

  enEchec = false;
  await page.getByRole("button", { name: "Réessayer" }).click();
  const tableauKikan = page.getByRole("table", { name: "Matériels vus par Kikan seulement" });
  await expect(tableauKikan).toBeVisible();
  await expect(tableauKikan).toContainText("Absente de la source");
  expect(nbAppelsReglages).toBe(2);
});

test("Changements EDR : liste des decisions affiche le nom de la machine et Retablir fonctionne", async ({ page }) => {
  let retablie = false;
  await simulerChangementsEdrFiches(page);
  await page.route(/\/api\/edr\/changements\/decisions$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(retablie ? [] : [
        {
          id: 42,
          source_id: 1,
          id_edr: "edr-pc-099",
          genre: "nouvelle_machine",
          empreinte: "9".repeat(64),
          decision: "ignore",
          jusqu_au: null,
          decide_le: "2026-12-30T10:00:00Z",
          active: true,
          asset_id: null,
        },
      ]),
    }));
  await page.route(/\/api\/edr\/changements\/decisions\/retablir$/, (route) => {
    retablie = true;
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ nb_retablies: 1 }),
    });
  });

  await page.goto("/materiel?vue=changements-edr");
  await page.getByRole("button", { name: /Voir les ignorées ou reportées/ }).click();

  const tableauDecisions = page.getByRole("table", { name: "Lignes ignorées ou reportées" });
  await expect(tableauDecisions).toBeVisible();
  await expect(tableauDecisions).toContainText("ZZ-TEST-PC-099");
  await expect(tableauDecisions).not.toContainText("edr-pc-099");

  await tableauDecisions.getByRole("button", { name: "Rétablir" }).click();
  await expect(page.getByText("Proposition rétablie dans la liste.")).toBeVisible();
});

test("Fiche materiel : encart Vu par l'EDR visible et date pour informatique", async ({ page }) => {
  await apiPost(page.request, "/assets", {
    type: "PC portable",
    identifiant_interne: `ZZ-TEST-EDR-${PASSAGE}`,
    numero_serie: `DEMO-EDR-${PASSAGE}`,
    statut: "stock",
  });
  await simulerChangementsEdr(page);
  await page.goto("/materiel");
  await page.getByRole("row").filter({ hasText: `ZZ-TEST-EDR-${PASSAGE}` }).click();
  const encart = page.getByRole("region", { name: "Vu par l'EDR" });
  await expect(encart).toBeVisible();
  await expect(encart).toContainText("ZZ-TEST-PC-120");
  await expect(encart).toContainText("DEMO-SN-0020");
  await expect(encart).toContainText("Windows 11 24H2");
});

test("Droits : un compte non-informatique ne voit ni la vue Changements EDR ni l'encart Vu par l'EDR", async ({ page }) => {
  await apiPost(page.request, "/assets", {
    type: "PC portable",
    identifiant_interne: `ZZ-TEST-EDR-DROIT-${PASSAGE}`,
    numero_serie: `DEMO-EDR-DROIT-${PASSAGE}`,
    statut: "stock",
  });
  // Simule un utilisateur lecture sur /auth/me pour verifier la garde cote interface
  await page.route(/\/api\/auth\/me$/, async (route) => {
    const res = await route.fetch();
    const me = await res.json();
    await route.fulfill({ response: res, json: { ...me, role: "lecture" } });
  });
  let appelVuParEdr = false;
  await page.route(/\/api\/edr\/materiel\/\d+\/vu-par-edr$/, (route) => {
    appelVuParEdr = true;
    return route.fulfill({ status: 404, body: "Not Found" });
  });

  await page.goto("/materiel");
  await expect(page.getByRole("button", { name: /Changements EDR/ })).toHaveCount(0);
  await page.getByRole("row").filter({ hasText: `ZZ-TEST-EDR-DROIT-${PASSAGE}` }).click();
  await expect(page.getByRole("region", { name: "Vu par l'EDR" })).toHaveCount(0);
  expect(appelVuParEdr).toBe(false);

  await page.goto("/changements-edr");
  await expect(page.getByRole("heading", { name: /introuvable/i })).toBeVisible();
});

test("Changements EDR (PR 4) : accepter nom change, serie changee, rattachement et resoudre conflit serie en double", async ({ page }) => {
  const corpsEnvoyes = [];
  await simulerChangementsEdrFiches(page);
  await page.route(/\/api\/edr\/changements\/accepter$/, async (route) => {
    const corps = route.request().postDataJSON();
    corpsEnvoyes.push(corps);
    const l = corps.lignes[0];
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        nb_crees: 0,
        nb_appliques: corps.lignes.length,
        nb_conflits: 0,
        resultats: corps.lignes.map((x) => ({
          source_id: x.source_id,
          id_edr: x.id_edr,
          genre: x.genre,
          statut: "applique",
          asset_id: x.asset_id || 1,
          identifiant_interne: "ZZ-TEST-PC-120",
          message: null,
          proposition_actuelle: null,
        })),
      }),
    });
  });

  await page.goto("/materiel?vue=changements-edr");
  const tableauEvolutions = page.getByRole("table", { name: "Changements sur des fiches existantes" });
  await expect(tableauEvolutions).toBeVisible();

  // 1. Accepter un nom change a l'unite (avant/apres affiche dans la confirmation, identifiant ecrit affiche apres coup)
  const ligneNom = tableauEvolutions.getByRole("row", { name: /Nom changé/ });
  await ligneNom.getByRole("button", { name: /^Accepter$/ }).click();
  await expect(page.getByRole("dialog")).toContainText("ZZ-TEST-PC-020");
  await expect(page.getByRole("dialog")).toContainText("ZZ-TEST-PC-120");
  await expect(page.getByRole("dialog")).toContainText("un suffixe est ajouté si le nom est déjà pris");
  await page.getByRole("dialog").getByRole("button", { name: /^Accepter$/ }).click();
  await expect(page.getByText("Identifiant interne mis à jour : ZZ-TEST-PC-120.")).toBeVisible();
  expect(corpsEnvoyes[0].lignes[0]).toEqual({
    source_id: 1,
    id_edr: "edr-pc-020",
    genre: "nom_change",
    empreinte: `d${"0".repeat(63)}`,
  });

  // 2. Accepter une serie changee a l'unite
  const ligneSerie = tableauEvolutions.getByRole("row", { name: /Série changée/ });
  await expect(ligneSerie.getByRole("checkbox")).toHaveCount(0);
  await ligneSerie.getByRole("button", { name: /^Accepter$/ }).click();
  await expect(page.getByRole("dialog")).toContainText("DEMO-SN-0021");
  await expect(page.getByRole("dialog")).toContainText("DEMO-SN-0921");
  await page.getByRole("dialog").getByRole("button", { name: /^Accepter$/ }).click();
  expect(corpsEnvoyes[1].lignes[0].genre).toBe("serie_changee");

  // 3. Accepter un rattachement a confirmer a l'unite
  const ligneRat = tableauEvolutions.getByRole("row", { name: /Rattachement à confirmer/ });
  await expect(ligneRat.getByRole("checkbox")).toHaveCount(0);
  await ligneRat.getByRole("button", { name: /^Accepter$/ }).click();
  await expect(page.getByRole("dialog")).toContainText("Aucun champ de la fiche ne sera modifié.");
  await page.getByRole("dialog").getByRole("button", { name: /^Accepter$/ }).click();
  expect(corpsEnvoyes[2].lignes[0].genre).toBe("rattachement");

  // 4. Resoudre un conflit serie_double : pas de choix par defaut, bouton actif apres selection
  const ligneConflit = tableauEvolutions.getByRole("row", { name: /Série en double/ });
  await expect(ligneConflit.getByRole("checkbox")).toHaveCount(0);
  const selectConflit = ligneConflit.getByRole("combobox", { name: /Choisir la fiche/ });
  await expect(selectConflit).toHaveValue("");
  await expect(ligneConflit.getByRole("button", { name: /^Accepter$/ })).toBeDisabled();
  await selectConflit.selectOption("3");
  await expect(ligneConflit.getByRole("button", { name: /^Accepter$/ })).toBeEnabled();
  await ligneConflit.getByRole("button", { name: /^Accepter$/ }).click();
  await expect(page.getByRole("dialog")).toContainText("ZZ-TEST-PC-030");
  await page.getByRole("dialog").getByRole("button", { name: /^Accepter$/ }).click();
  expect(corpsEnvoyes[3].lignes[0]).toEqual({
    source_id: 1,
    id_edr: "edr-pc-030",
    genre: "serie_double",
    empreinte: `f${"0".repeat(63)}`,
    asset_id: 3,
  });
});

test("Changements EDR (PR 4) : etiquette actuelle distincte du nom EDR, suffixe affiche avant/apres et selection nouvelles preservee", async ({ page }) => {
  const empDec = "4".repeat(64);
  const empAcc = "5".repeat(64);
  const corpsAccept = [];

  await page.route(/\/api\/edr\/changements(\?.*)?$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        source_active: true,
        mode_actif: "api",
        source_injoignable: false,
        avertissement: null,
        derniere_lecture_le: "2026-12-31T06:00:00Z",
        seuil_obsolescence_jours: 30,
        total_propositions: 2,
        nb_masquees: 0,
        compteurs_par_genre: { nouvelle_machine: 1, nom_change: 1 },
        propositions: [
          {
            source_id: 1, machine_edr_id: 201, id_edr: "edr-new-042", genre: "nouvelle_machine",
            empreinte: "a".repeat(64), empreinte_acceptation: "b".repeat(64),
            nom_hote: "DEMO-PC-NOUV-042", numero_serie: "DEMO-SN-NOUV42",
            os_nom: "Windows 11", os_type: "desktop", os_version: "24H2",
            categorie: "poste", etat: "absente", a_part: false, groupable: true, preselectionnable: true,
            asset_id: null, identifiant_interne_actuel: null, candidats_asset_ids: [],
            avant: null, apres: "DEMO-PC-NOUV-042",
            derniere_vue_le: "2026-12-31T06:00:00Z", jours_absence: null, masquee: false, decision: null, jusqu_au: null,
          },
          {
            source_id: 1, machine_edr_id: 202, id_edr: "edr-etiq-042", genre: "nom_change",
            empreinte: empDec, empreinte_acceptation: empAcc,
            nom_hote: "DEMO-PC-NEW", numero_serie: "DEMO-SN-0042",
            os_nom: "Windows 11", os_type: "desktop", os_version: "24H2",
            categorie: "poste", etat: null, a_part: false, groupable: true, preselectionnable: true,
            asset_id: 42, identifiant_interne_actuel: "DEMO-ETIQ-042", candidats_asset_ids: [],
            avant: "DEMO-PC-1", apres: "DEMO-PC-NEW",
            derniere_vue_le: "2026-12-31T06:00:00Z", jours_absence: null, masquee: false, decision: null, jusqu_au: null,
          },
        ],
        rattachees: [],
      }),
    }));
  await page.route(/\/api\/assets$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([
        { id: 42, identifiant_interne: "DEMO-ETIQ-042", numero_serie: "DEMO-SN-0042", type: "PC portable", statut: "affecte" },
      ]),
    }));
  await page.route(/\/api\/assets\/catalogue\/types$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(["PC portable"]) }));
  await page.route(/\/api\/entites$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([{ id: 1, nom: "ZZ-TEST-Entité A", code: "ZZ-A" }]) }));
  await page.route(/\/api\/edr\/changements\/accepter$/, async (route) => {
    const corps = route.request().postDataJSON();
    corpsAccept.push(corps);
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        nb_crees: 0,
        nb_appliques: 1,
        nb_conflits: 0,
        resultats: [
          {
            source_id: 1,
            id_edr: "edr-etiq-042",
            genre: "nom_change",
            statut: "applique",
            asset_id: 42,
            identifiant_interne: "DEMO-PC-NEW-2",
            message: null,
            proposition_actuelle: null,
          },
        ],
      }),
    });
  });

  await page.goto("/materiel?vue=changements-edr");
  const tableauEvolutions = page.getByRole("table", { name: "Changements sur des fiches existantes" });
  const ligneNom = tableauEvolutions.getByRole("row", { name: /Nom changé/ });
  // Le tableau affiche l'etiquette actuelle et la ref EDR a part
  await expect(ligneNom).toContainText("DEMO-ETIQ-042");
  await expect(ligneNom).toContainText("Réf. EDR : DEMO-PC-1");

  // 1. Confirmation a l'unite : affiche l'etiquette actuelle + mention suffixe + ref EDR a part, puis identifiant reellement ecrit
  await ligneNom.getByRole("button", { name: /^Accepter$/ }).click();
  const dialogUnitaire = page.getByRole("dialog");
  await expect(dialogUnitaire).toContainText("l'identifiant interne actuel « DEMO-ETIQ-042 » sera remplacé par « DEMO-PC-NEW »");
  await expect(dialogUnitaire).toContainText("un suffixe est ajouté si le nom est déjà pris");
  await expect(dialogUnitaire).toContainText("Nom de référence EDR précédent : « DEMO-PC-1 »");
  await dialogUnitaire.getByRole("button", { name: /^Accepter$/ }).click();
  await expect(page.getByText("Identifiant interne mis à jour : DEMO-PC-NEW-2.")).toBeVisible();
  expect(corpsAccept[0].lignes[0].empreinte).toBe(empAcc);

  // 2. Selectionner une nouvelle machine, puis accepter le nom en lot : le bilan affiche DEMO-PC-NEW-2 et la nouvelle machine reste cochee
  const cocheNouvelle = page.getByRole("checkbox", { name: "Sélectionner DEMO-PC-NOUV-042" });
  await cocheNouvelle.check();
  await expect(cocheNouvelle).toBeChecked();

  await ligneNom.getByRole("checkbox", { name: "Sélectionner DEMO-PC-NEW" }).check();
  await page.getByRole("button", { name: "Accepter les noms sélectionnés..." }).click();
  const dialogLot = page.getByRole("dialog");
  await expect(dialogLot).toContainText("DEMO-ETIQ-042 -> DEMO-PC-NEW");
  await expect(dialogLot).toContainText("Réf. EDR : DEMO-PC-1");
  await expect(dialogLot).toContainText("un suffixe est ajouté si le nom est déjà pris");
  await dialogLot.getByRole("button", { name: /^Accepter$/ }).click();

  const tableauBilan = page.getByRole("table", { name: "Bilan de l'import" });
  await expect(tableauBilan).toBeVisible();
  await expect(tableauBilan).toContainText("DEMO-PC-NEW-2");
  await expect(tableauBilan).toContainText("Identifiant enregistré : DEMO-PC-NEW-2");

  await page.getByRole("button", { name: "Revenir à la liste" }).click();
  await expect(page.getByRole("checkbox", { name: "Sélectionner DEMO-PC-NOUV-042" })).toBeChecked();
});

test("Changements EDR (PR 4) : lot de noms entierement refuse en 409 affiche le resume appliquees", async ({ page }) => {
  const empDec = "6".repeat(64);
  const empAcc = "7".repeat(64);

  await page.route(/\/api\/edr\/changements(\?.*)?$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        source_active: true,
        mode_actif: "api",
        source_injoignable: false,
        avertissement: null,
        derniere_lecture_le: "2026-12-31T06:00:00Z",
        seuil_obsolescence_jours: 30,
        total_propositions: 1,
        nb_masquees: 0,
        compteurs_par_genre: { nom_change: 1 },
        propositions: [
          {
            source_id: 1, machine_edr_id: 205, id_edr: "edr-nom-409", genre: "nom_change",
            empreinte: empDec, empreinte_acceptation: empAcc,
            nom_hote: "DEMO-PC-CONFLIT", numero_serie: "DEMO-SN-0409",
            os_nom: "Windows 11", os_type: "desktop", os_version: "24H2",
            categorie: "poste", etat: null, a_part: false, groupable: true, preselectionnable: true,
            asset_id: 45, identifiant_interne_actuel: "DEMO-ETIQ-045", candidats_asset_ids: [],
            avant: "DEMO-ETIQ-045", apres: "DEMO-PC-CONFLIT",
            derniere_vue_le: "2026-12-31T06:00:00Z", jours_absence: null, masquee: false, decision: null, jusqu_au: null,
          },
        ],
        rattachees: [],
      }),
    }));
  await page.route(/\/api\/assets$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([
        { id: 45, identifiant_interne: "DEMO-ETIQ-045", numero_serie: "DEMO-SN-0409", type: "PC portable", statut: "affecte" },
      ]),
    }));
  await page.route(/\/api\/assets\/catalogue\/types$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(["PC portable"]) }));
  await page.route(/\/api\/entites$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([{ id: 1, nom: "ZZ-TEST-Entité A", code: "ZZ-A" }]) }));
  await page.route(/\/api\/edr\/changements\/accepter$/, (route) =>
    route.fulfill({
      status: 409,
      contentType: "application/json",
      body: JSON.stringify({
        nb_crees: 0,
        nb_appliques: 0,
        nb_conflits: 1,
        resultats: [
          {
            source_id: 1,
            id_edr: "edr-nom-409",
            genre: "nom_change",
            statut: "conflit",
            asset_id: 45,
            identifiant_interne: null,
            message: "La proposition ou la fiche a changé depuis l'affichage.",
            proposition_actuelle: null,
          },
        ],
      }),
    }));

  await page.goto("/materiel?vue=changements-edr");
  const tableauEvolutions = page.getByRole("table", { name: "Changements sur des fiches existantes" });
  const ligneNom = tableauEvolutions.getByRole("row", { name: /Nom changé/ });
  await ligneNom.getByRole("checkbox", { name: "Sélectionner DEMO-PC-CONFLIT" }).check();
  await page.getByRole("button", { name: "Accepter les noms sélectionnés..." }).click();
  await page.getByRole("dialog").getByRole("button", { name: /^Accepter$/ }).click();

  const resume = page.getByRole("status").filter({ hasText: /conflit/ });
  await expect(resume).toContainText("0 changement appliqué, 1 conflit.");
  await expect(resume).not.toContainText("fiche créée");
});

test("Changements EDR (PR 5) : option marque et modele par paquets de 25, echec C26 partiel et ligne C27 signalee", async ({ page }) => {
  const empBase = "8".repeat(64);
  const props = Array.from({ length: 27 }, (_, i) => ({
    source_id: 1,
    machine_edr_id: 500 + i,
    id_edr: i === 1 ? "DEMO-HORS-FORMAT" : `00000000-0000-4000-8000-${String(i + 1).padStart(12, "0")}`,
    genre: "nouvelle_machine",
    empreinte: empBase,
    empreinte_acceptation: empBase,
    nom_hote: `ZZ-TEST-LOT-${String(i + 1).padStart(2, "0")}`,
    numero_serie: `DEMO-SN-LOT-${String(i + 1).padStart(2, "0")}`,
    os_nom: "Windows 11",
    os_type: "desktop",
    os_version: "24H2",
    categorie: "poste",
    etat: "absente",
    a_part: false,
    groupable: true,
    preselectionnable: true,
    asset_id: null,
    candidats_asset_ids: [],
    avant: null,
    apres: `ZZ-TEST-LOT-${String(i + 1).padStart(2, "0")}`,
    derniere_vue_le: "2026-12-31T06:00:00Z",
    jours_absence: null,
    masquee: false,
    decision: null,
    jusqu_au: null,
  }));

  await page.route(/\/api\/edr\/changements(\?.*)?$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        source_active: true,
        mode_actif: "api",
        source_injoignable: false,
        avertissement: null,
        derniere_lecture_le: "2026-12-31T06:00:00Z",
        seuil_obsolescence_jours: 30,
        total_propositions: props.length,
        nb_masquees: 0,
        compteurs_par_genre: { nouvelle_machine: props.length },
        propositions: props,
        rattachees: [],
      }),
    }));
  await page.route(/\/api\/assets$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([]) }));
  await page.route(/\/api\/assets\/catalogue\/types$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(["PC portable"]) }));
  await page.route(/\/api\/entites$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([{ id: 1, nom: "ZZ-TEST-Entité A", code: "ZZ-A" }]) }));

  const paquetsRecus = [];
  await page.route(/\/api\/edr\/changements\/accepter$/, async (route) => {
    const corps = route.request().postDataJSON();
    paquetsRecus.push(corps);
    if (paquetsRecus.length === 1) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          nb_crees: corps.lignes.length,
          nb_appliques: 0,
          nb_conflits: 0,
          resultats: corps.lignes.map((l, idx) => ({
            source_id: l.source_id,
            id_edr: l.id_edr,
            genre: l.genre,
            statut: "cree",
            asset_id: 900 + idx,
            identifiant_interne: `ZZ-TEST-LOT-${String(idx + 1).padStart(2, "0")}`,
            marque: idx === 1 ? null : "DemoMarque",
            modele: idx === 1 ? null : "Modele 14",
            message: idx === 1 ? "Identifiant EDR hors format : marque et modèle non complétés." : null,
          })),
        }),
      });
    }
    return route.fulfill({
      status: 429,
      contentType: "application/json",
      body: JSON.stringify({
        code: "edr_changement_marque_edr_429",
        detail: "Limite de débit de l'API EDR atteinte (HTTP 429) : aucune fiche créée dans ce paquet. Réessayez plus tard ou décochez « Compléter marque et modèle ».",
      }),
    });
  });

  await page.goto("/materiel?vue=changements-edr");
  await page.getByRole("button", { name: "Cocher les lignes « Absente » affichées" }).click();
  await page.getByLabel("Type pour la sélection").selectOption("PC portable");
  await page.getByLabel("Entité").selectOption({ label: "ZZ-TEST-Entité A" });
  await page.getByRole("button", { name: "Accepter la sélection..." }).click();

  const dialog = page.getByRole("dialog");
  const cocheMarque = dialog.getByRole("checkbox", { name: /Compléter marque et modèle/ });
  await expect(cocheMarque).toBeVisible();
  await expect(cocheMarque).not.toBeChecked();
  await cocheMarque.check();
  await dialog.getByRole("button", { name: "Créer les fiches" }).click();

  // 2 paquets envoyes : 25 puis 2 (le 2e echoue en 429)
  const alerte = page.locator(".k-edr-avert");
  await expect(alerte).toContainText("Arrêt au paquet 2 / 2 : 25 fiches créées déjà, 2 non traitées.");
  await expect(alerte).toContainText("décochez");
  expect(paquetsRecus).toHaveLength(2);
  expect(paquetsRecus[0].lignes).toHaveLength(25);
  expect(paquetsRecus[0].completer_marque_modele).toBe(true);
  expect(paquetsRecus[1].lignes).toHaveLength(2);
  expect(paquetsRecus[1].completer_marque_modele).toBe(true);

  const tableauBilan = page.getByRole("table", { name: "Bilan de l'import" });
  await expect(tableauBilan).toBeVisible();
  await expect(tableauBilan).toContainText("DemoMarque Modele 14");
  await expect(tableauBilan).toContainText("Identifiant EDR hors format : marque et modèle non complétés.");
});

test("Changements EDR (PR 5) : 504 au premier paquet puis au second paquet annonce resultat inconnu et recharge la liste", async ({ page }) => {
  const empBase = "7".repeat(64);
  const props = Array.from({ length: 27 }, (_, i) => ({
    source_id: 1,
    machine_edr_id: 700 + i,
    id_edr: `00000000-0000-4000-8000-${String(i + 101).padStart(12, "0")}`,
    genre: "nouvelle_machine",
    empreinte: empBase,
    empreinte_acceptation: empBase,
    nom_hote: `ZZ-TEST-GW-${String(i + 1).padStart(2, "0")}`,
    numero_serie: `DEMO-SN-GW-${String(i + 1).padStart(2, "0")}`,
    os_nom: "Windows 11",
    os_type: "desktop",
    os_version: "24H2",
    categorie: "poste",
    etat: "absente",
    a_part: false,
    groupable: true,
    preselectionnable: true,
    asset_id: null,
    candidats_asset_ids: [],
    avant: null,
    apres: `ZZ-TEST-GW-${String(i + 1).padStart(2, "0")}`,
    derniere_vue_le: "2026-12-31T06:00:00Z",
    jours_absence: null,
    masquee: false,
    decision: null,
    jusqu_au: null,
  }));

  let nbLectures = 0;
  await page.route(/\/api\/edr\/changements(\?.*)?$/, (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    nbLectures += 1;
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        source_active: true,
        mode_actif: "api",
        source_injoignable: false,
        avertissement: null,
        derniere_lecture_le: "2026-12-31T06:00:00Z",
        seuil_obsolescence_jours: 30,
        total_propositions: props.length,
        nb_masquees: 0,
        compteurs_par_genre: { nouvelle_machine: props.length },
        propositions: props,
        rattachees: [],
      }),
    });
  });
  await page.route(/\/api\/assets$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([]) }));
  await page.route(/\/api\/assets\/catalogue\/types$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(["PC portable"]) }));
  await page.route(/\/api\/entites$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([{ id: 1, nom: "ZZ-TEST-Entité A", code: "ZZ-A" }]) }));

  let modeEchec = "premier_504";
  let appelAccept = 0;
  await page.route(/\/api\/edr\/changements\/accepter$/, async (route) => {
    appelAccept += 1;
    const corps = route.request().postDataJSON();
    if (modeEchec === "premier_504") {
      return route.fulfill({
        status: 504,
        contentType: "text/html",
        body: "<html><body>504 Gateway Time-out</body></html>",
      });
    }
    if (appelAccept === 1) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          nb_crees: corps.lignes.length,
          nb_appliques: 0,
          nb_conflits: 0,
          resultats: corps.lignes.map((l, idx) => ({
            source_id: l.source_id,
            id_edr: l.id_edr,
            genre: l.genre,
            statut: "cree",
            asset_id: 950 + idx,
            identifiant_interne: `ZZ-TEST-GW-${String(idx + 1).padStart(2, "0")}`,
            marque: "DemoMarque",
            modele: "Modele 14",
            message: null,
          })),
        }),
      });
    }
    return route.fulfill({
      status: 504,
      contentType: "text/html",
      body: "<html><body>504 Gateway Time-out</body></html>",
    });
  });

  await page.goto("/materiel?vue=changements-edr");
  await page.getByRole("button", { name: "Cocher les lignes « Absente » affichées" }).click();
  await page.getByLabel("Type pour la sélection").selectOption("PC portable");
  await page.getByLabel("Entité").selectOption({ label: "ZZ-TEST-Entité A" });

  // Cas 1 : 504 au premier paquet -> resultat inconnu, pas de "aucune fiche creee" / "non traitees", rechargement sans effacer l'erreur
  const lecturesAvant1 = nbLectures;
  await page.getByRole("button", { name: "Accepter la sélection..." }).click();
  const dialog1 = page.getByRole("dialog");
  await dialog1.getByRole("checkbox", { name: /Compléter marque et modèle/ }).check();
  await dialog1.getByRole("button", { name: "Créer les fiches" }).click();

  const alerte = page.locator(".k-edr-avert");
  await expect(alerte).toBeVisible();
  await expect(alerte).toContainText(/résultat.*inconnu/i);
  await expect(alerte).toContainText(/vérifiez la liste/i);
  await expect(alerte).not.toContainText(/aucune fiche créée/i);
  await expect(alerte).not.toContainText(/non traitée/i);
  expect(nbLectures).toBeGreaterThan(lecturesAvant1);

  // Cas 2 : 504 au second paquet -> 25 fiches creees deja + resultat inconnu pour ce paquet, pas de "non traitees", rechargement sans effacer l'erreur
  modeEchec = "second_504";
  appelAccept = 0;
  const lecturesAvant2 = nbLectures;
  await page.getByRole("button", { name: "Accepter la sélection..." }).click();
  const dialog2 = page.getByRole("dialog");
  await dialog2.getByRole("checkbox", { name: /Compléter marque et modèle/ }).check();
  await dialog2.getByRole("button", { name: "Créer les fiches" }).click();

  await expect(alerte).toBeVisible();
  await expect(alerte).toContainText("Arrêt au paquet 2 / 2 : 25 fiches créées déjà");
  await expect(alerte).toContainText(/résultat de ce paquet est inconnu/i);
  await expect(alerte).toContainText(/vérifiez la liste/i);
  await expect(alerte).not.toContainText(/non traitée/i);
  await expect(alerte).not.toContainText(/aucune fiche créée/i);
  expect(nbLectures).toBeGreaterThan(lecturesAvant2);
});

test("Changements EDR (PR 5) : 200 en HTML au premier puis au second paquet arrete la boucle, annonce resultat inconnu, recharge et garde les coches", async ({ page }) => {
  const empBase = "8".repeat(64);
  const props = Array.from({ length: 52 }, (_, i) => ({
    source_id: 1,
    machine_edr_id: 800 + i,
    id_edr: `00000000-0000-4000-8000-${String(i + 201).padStart(12, "0")}`,
    genre: "nouvelle_machine",
    empreinte: empBase,
    empreinte_acceptation: empBase,
    nom_hote: `ZZ-TEST-HTML-${String(i + 1).padStart(2, "0")}`,
    numero_serie: `DEMO-SN-HTML-${String(i + 1).padStart(2, "0")}`,
    os_nom: "Windows 11",
    os_type: "desktop",
    os_version: "24H2",
    categorie: "poste",
    etat: "absente",
    a_part: false,
    groupable: true,
    preselectionnable: true,
    asset_id: null,
    candidats_asset_ids: [],
    avant: null,
    apres: `ZZ-TEST-HTML-${String(i + 1).padStart(2, "0")}`,
    derniere_vue_le: "2026-12-31T06:00:00Z",
    jours_absence: null,
    masquee: false,
    decision: null,
    jusqu_au: null,
  }));

  let nbLectures = 0;
  await page.route(/\/api\/edr\/changements(\?.*)?$/, (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    nbLectures += 1;
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        source_active: true,
        mode_actif: "api",
        source_injoignable: false,
        avertissement: null,
        derniere_lecture_le: "2026-12-31T06:00:00Z",
        seuil_obsolescence_jours: 30,
        total_propositions: props.length,
        nb_masquees: 0,
        compteurs_par_genre: { nouvelle_machine: props.length },
        propositions: props,
        rattachees: [],
      }),
    });
  });
  await page.route(/\/api\/assets$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([]) }));
  await page.route(/\/api\/assets\/catalogue\/types$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(["PC portable"]) }));
  await page.route(/\/api\/entites$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([{ id: 1, nom: "ZZ-TEST-Entité A", code: "ZZ-A" }]) }));

  let modeEchec = "premier_html";
  let appelAccept = 0;
  await page.route(/\/api\/edr\/changements\/accepter$/, async (route) => {
    appelAccept += 1;
    const corps = route.request().postDataJSON();
    if (modeEchec === "premier_html") {
      return route.fulfill({
        status: 200,
        contentType: "text/html",
        body: "<html><body>Portail proxy</body></html>",
      });
    }
    if (appelAccept === 1) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          nb_crees: corps.lignes.length,
          nb_appliques: 0,
          nb_conflits: 0,
          resultats: corps.lignes.map((l, idx) => ({
            source_id: l.source_id,
            id_edr: l.id_edr,
            genre: l.genre,
            statut: "cree",
            asset_id: 980 + idx,
            identifiant_interne: `ZZ-TEST-HTML-${String(idx + 1).padStart(2, "0")}`,
            marque: "DemoMarque",
            modele: "Modele 14",
            message: null,
          })),
        }),
      });
    }
    return route.fulfill({
      status: 200,
      contentType: "text/html",
      body: "<html><body>Portail proxy</body></html>",
    });
  });

  await page.goto("/materiel?vue=changements-edr");
  await page.getByRole("button", { name: "Cocher les lignes « Absente » affichées" }).click();
  await page.getByLabel("Type pour la sélection").selectOption("PC portable");
  await page.getByLabel("Entité").selectOption({ label: "ZZ-TEST-Entité A" });

  // Cas 1 : 200 en HTML sur le premier paquet (3 paquets prevus : 25, 25, 2)
  const lecturesAvant1 = nbLectures;
  await page.getByRole("button", { name: "Accepter la sélection..." }).click();
  const dialog1 = page.getByRole("dialog");
  await dialog1.getByRole("checkbox", { name: /Compléter marque et modèle/ }).check();
  await dialog1.getByRole("button", { name: "Créer les fiches" }).click();

  const alerte = page.locator(".k-edr-avert");
  await expect(alerte).toBeVisible();
  await expect(alerte).toContainText(/résultat.*inconnu/i);
  await expect(alerte).toContainText(/vérifiez la liste/i);
  await expect(alerte).not.toContainText(/aucune fiche créée/i);
  await expect(alerte).not.toContainText(/non traitée/i);
  expect(appelAccept).toBe(1);
  expect(nbLectures).toBeGreaterThan(lecturesAvant1);
  await expect(page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-HTML-01" })).toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-HTML-25" })).toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-HTML-26" })).toBeChecked();

  // Cas 2 : 1er paquet reussi (25), 200 en HTML sur le 2e paquet -> pas de 3e paquet, message partiel, liste rechargee, coches du 2e paquet conservees
  modeEchec = "second_html";
  appelAccept = 0;
  const lecturesAvant2 = nbLectures;
  await page.getByRole("button", { name: "Accepter la sélection..." }).click();
  const dialog2 = page.getByRole("dialog");
  await dialog2.getByRole("checkbox", { name: /Compléter marque et modèle/ }).check();
  await dialog2.getByRole("button", { name: "Créer les fiches" }).click();

  await expect(alerte).toBeVisible();
  await expect(alerte).toContainText("Arrêt au paquet 2 / 3 : 25 fiches créées déjà");
  await expect(alerte).toContainText(/résultat de ce paquet est inconnu/i);
  await expect(alerte).toContainText(/vérifiez la liste/i);
  await expect(alerte).not.toContainText(/non traitée/i);
  await expect(alerte).not.toContainText(/aucune fiche créée/i);
  expect(appelAccept).toBe(2);
  expect(nbLectures).toBeGreaterThan(lecturesAvant2);

  await page.getByRole("button", { name: "Revenir à la liste" }).click();
  await expect(page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-HTML-01" })).not.toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-HTML-26" })).toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-HTML-50" })).toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-HTML-52" })).toBeChecked();
});
