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

// Reponses simulees (page.route) pour auditer des tableaux que le jeu de demonstration laisse vides : connecteur GLPI
// (aucun serveur GLPI dans la pile de test), revue des acces en cours et retraits a confirmer (les creer changerait
// les captures de la documentation). Rien n'est ecrit en base : seules les lectures de la page sont remplacees.
// Donnees entierement fictives.

const json = (route, corps) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(corps) });

const GLPI_ENTITES = [{ id: 1, nom: "Siege fictif" }, { id: 2, nom: "Agence fictive" }];
const GLPI_ACTIFS = [
  { externe_id: "Computer-1", itemtype: "Computer", nom: "PC-FICTIF-01", id_interne_propose: "PC-FICTIF-01", serial: "SN-FICTIF-01",
    inventaire: "", fabricant: "Fabricant A", modele: "Modele 1", utilisateur: "a.exemple", etat_import: "nouveau", importable: true, type_kikan: "PC portable" },
  { externe_id: "Phone-2", itemtype: "Phone", nom: "TEL-FICTIF-02", id_interne_propose: "", serial: "",
    inventaire: "", fabricant: "Fabricant B", modele: "Modele 2", utilisateur: "", etat_import: "sans_serie", importable: true, type_kikan: null },
];
const GLPI_SALARIES = [
  { externe_id: "User-1", login: "a.exemple", prenom: "Alice", nom: "Exemple", email: "a.exemple@exemple.invalid", matricule: "FICT-001",
    entite_glpi: "Siege fictif", etat_import: "nouveau", importable: true },
  { externe_id: "User-2", login: "b.fictif", prenom: "Bruno", nom: "Fictif", email: "", matricule: "FICT-002",
    entite_glpi: "Agence fictive", etat_import: "homonyme", importable: true },
];
const GLPI_EXPORT = {
  profil: "Self-Service", profil_trouve: true,
  salaries: [
    { id: 900001, prenom: "Alice", nom: "Exemple", email: "a.exemple@exemple.invalid", matricule: "FICT-001", etat_export: "a_creer", a_traiter: true,
      actifs: [{ id: 900101, type: "PC portable", marque: "Fabricant A", modele: "Modele 1", numero_serie: "SN-FICTIF-01", etat_export: "a_creer" }] },
  ],
};

// Connecteur GLPI actif, connexion testee, apercus d'import et d'export remplis.
export async function simulerGlpi(page) {
  await page.route(/\/api\/glpi\/config$/, async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const reponse = await route.fetch();
    const corps = await reponse.json();
    return route.fulfill({ response: reponse, json: { ...corps, config: { ...corps.config, actif: true } } });
  });
  await page.route(/\/api\/glpi\/tester$/, (route) =>
    json(route, { ordinateurs: 1, telephones: 1, utilisateurs: 2, profil_trouve: true, entites: GLPI_ENTITES }));
  await page.route(/\/api\/glpi\/import\/apercu$/, (route) => json(route, { actifs: GLPI_ACTIFS, salaries: GLPI_SALARIES }));
  await page.route(/\/api\/glpi\/export\/apercu$/, (route) => json(route, GLPI_EXPORT));
}

const REVUE_ID = 900001;
const REVUE = {
  id: REVUE_ID, titre: "Revue fictive", statut: "en_cours", cree_le: "2026-01-05T09:00:00", cree_par: "admin",
  echeance: "2026-02-05", cloture_le: null, cloture_par: null, complete: true, perimetre_libelle: "", rapport: false,
  total: 2, a_traiter: 1, maintenu: 1, a_retirer: 0, anomalies: 1,
};
const LIGNES = [
  { id: 1, matricule: "FICT-001", salarie: "Alice Exemple", application: "Application fictive", note: "Profil standard",
    anomalie: "Salarie sorti", decision: "a_traiter", decide_par: null, commentaire: null },
  { id: 2, matricule: "FICT-002", salarie: "Bruno Fictif", application: "Application fictive", note: "",
    anomalie: null, decision: "maintenu", decide_par: "admin", commentaire: "Toujours en poste" },
];
const RETRAITS = [
  { id: 1, matricule: "FICT-003", salarie: "Chloe Modele", application: "Application fictive", revue: "Revue fictive",
    cloture_le: "2026-01-20T10:00:00", commentaire: "Changement de service" },
];

// Une revue des acces en cours, ouverte par le bouton Ouvrir, avec ses lignes a decider.
export async function simulerRevueEnCours(page) {
  await page.route(/\/api\/revues$/, (route) =>
    (route.request().method() === "GET" ? json(route, [REVUE]) : route.continue()));
  await page.route(new RegExp(`/api/revues/${REVUE_ID}$`), (route) => json(route, REVUE));
  await page.route(new RegExp(`/api/revues/${REVUE_ID}/lignes`), (route) => json(route, { total: LIGNES.length, lignes: LIGNES }));
}

// Des retraits d'acces a confirmer dans les applications (revue cloturee).
export async function simulerRetraits(page) {
  await page.route(/\/api\/revues\/retraits$/, (route) =>
    (route.request().method() === "GET" ? json(route, RETRAITS) : route.continue()));
}
