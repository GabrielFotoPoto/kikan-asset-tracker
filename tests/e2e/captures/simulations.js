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

// Reponses simulees (page.route) pour produire les captures de la documentation qui exigent un etat particulier
// (GLPI, SharePoint, DocuWare, alerte de sauvegarde, perimetre RH limite, chaine de scellement, demandes de postes,
// echeances des revues...) sans modifier ni la base de demonstration ni la pile de test. Donnees entierement fictives.
import { apiGet } from "../lib/session.js";

const json = (route, corps, status = 200) =>
  route.fulfill({ status, contentType: "application/json", body: JSON.stringify(corps) });

const GLPI_ENTITES = [
  { id: 1, nom: "Exemple Nord" },
  { id: 2, nom: "Exemple Sud" },
];

const GLPI_IMPORT_ACTIFS = [
  {
    externe_id: "Computer-1", itemtype: "Computer", nom: "PC-NG-01", id_interne_propose: "PC-NG-01",
    serial: "FICT-GL-PC-01", inventaire: "", fabricant: "Dell", modele: "Latitude 7440",
    utilisateur: "n.garnier", etat_import: "nouveau", importable: true, type_kikan: "PC portable",
  },
  {
    externe_id: "Computer-2", itemtype: "Computer", nom: "PC-STOCK-05", id_interne_propose: "PC-STOCK-05",
    serial: "FICT-GL-PC-05", inventaire: "", fabricant: "HP", modele: "EliteBook 840",
    utilisateur: "", etat_import: "nouveau", importable: true, type_kikan: "PC portable",
  },
  {
    externe_id: "Computer-3", itemtype: "Computer", nom: "PC-TL-02", id_interne_propose: "PC-TL-02",
    serial: "FICT-GL-PC-02", inventaire: "", fabricant: "Lenovo", modele: "ThinkPad T14",
    utilisateur: "t.lefevre", etat_import: "nouveau", importable: true, type_kikan: "PC portable",
  },
  {
    externe_id: "Phone-4", itemtype: "Phone", nom: "TEL-NG-01", id_interne_propose: "TEL-NG-01",
    serial: "FICT-GL-TEL-01", inventaire: "", fabricant: "Samsung", modele: "Galaxy S24",
    utilisateur: "n.garnier", etat_import: "nouveau", importable: true, type_kikan: "Smartphone",
  },
];

const GLPI_IMPORT_SALARIES = [
  {
    externe_id: "User-1", login: "n.garnier", prenom: "Nathalie", nom: "Garnier",
    email: "nathalie.garnier@exemple.test", matricule: "FICT-201", entite_glpi: "Exemple Nord",
    etat_import: "nouveau", importable: true,
  },
  {
    externe_id: "User-2", login: "t.lefevre", prenom: "Thomas", nom: "Lefèvre",
    email: "thomas.lefevre@exemple.test", matricule: "FICT-202", entite_glpi: "Exemple Nord",
    etat_import: "nouveau", importable: true,
  },
  {
    externe_id: "User-3", login: "glpi-system", prenom: "", nom: "Support",
    email: "", matricule: "", entite_glpi: "Exemple Nord",
    etat_import: "incomplet", importable: false,
  },
  {
    externe_id: "User-4", login: "glpi", prenom: "", nom: "",
    email: "", matricule: "", entite_glpi: "Exemple Nord",
    etat_import: "incomplet", importable: false,
  },
  {
    externe_id: "User-5", login: "tech", prenom: "", nom: "",
    email: "", matricule: "", entite_glpi: "Exemple Nord",
    etat_import: "incomplet", importable: false,
  },
];

const GLPI_EXPORT = {
  profil: "Self-Service",
  profil_trouve: true,
  salaries: [
    {
      id: 900001, prenom: "Julien", nom: "Bernard", email: "julien.bernard@exemple.test",
      matricule: "DEMO-0002", etat_export: "a_creer", a_traiter: true,
      actifs: [
        { id: 900101, type: "PC portable", marque: "Lenovo", modele: "ThinkPad T14", numero_serie: "DEMO-SN-PC-0001", etat_export: "a_creer" },
      ],
    },
    {
      id: 900002, prenom: "Sophie", nom: "Durand", email: "sophie.durand@exemple.test",
      matricule: "DEMO-0003", etat_export: "a_creer", a_traiter: true,
      actifs: [
        { id: 900102, type: "PC portable", marque: "HP", modele: "EliteBook 840 G10", numero_serie: "DEMO-SN-PC-0002", etat_export: "a_creer" },
        { id: 900103, type: "Smartphone", marque: "Apple", modele: "iPhone 15", numero_serie: "DEMO-SN-TEL-0002", etat_export: "a_creer" },
      ],
    },
    {
      id: 900003, prenom: "Nathalie", nom: "Garnier", email: "nathalie.garnier@exemple.test",
      matricule: "FICT-201", etat_export: "deja_lie", a_traiter: false,
      actifs: [],
    },
    {
      id: 900004, prenom: "Camille", nom: "Martin", email: "camille.martin@exemple.test",
      matricule: "DEMO-0001", etat_export: "a_creer", a_traiter: true,
      actifs: [
        { id: 900104, type: "PC portable", marque: "Dell", modele: "Latitude 5550", numero_serie: "DEMO-SN-PC-0000", etat_export: "a_creer" },
        { id: 900105, type: "Smartphone", marque: "Samsung", modele: "Galaxy A55", numero_serie: "DEMO-SN-TEL-0000", etat_export: "a_creer" },
      ],
    },
  ],
};

// Connecteur GLPI preconfigure (sans modification manuelle avant "Lire GLPI"), avec apercus d'import et d'export.
export async function simulerGlpiCapture(page) {
  const entites = await apiGet(page.request, "/entites");
  const nord = entites.find((e) => e.nom === "Exemple Nord") || entites[0];
  await page.route(/\/api\/glpi\/config$/, async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const reponse = await route.fetch();
    const corps = await reponse.json();
    return route.fulfill({
      response: reponse,
      json: {
        ...corps,
        jeton_defini: true,
        jeton_application_defini: false,
        config: {
          ...corps.config,
          url: "https://glpi.exemple.test",
          entite_kikan: nord ? nord.id : null,
          entite_glpi: 0,
          profil: "Self-Service",
          verifier_cert: true,
          types_computer: ["PC portable"],
          types_phone: ["Smartphone"],
          actif: true,
        },
      },
    });
  });
  await page.route(/\/api\/glpi\/tester$/, (route) =>
    json(route, { ordinateurs: 3, telephones: 1, utilisateurs: 5, profil_trouve: true, entites: GLPI_ENTITES }));
  await page.route(/\/api\/glpi\/import\/apercu$/, (route) =>
    json(route, { actifs: GLPI_IMPORT_ACTIFS, salaries: GLPI_IMPORT_SALARIES }));
  await page.route(/\/api\/glpi\/export\/apercu$/, (route) => json(route, GLPI_EXPORT));
}

// Apercu d'envoi des e-mails (Parametrage > E-mails).
export async function simulerMailApercu(page) {
  await page.route(/\/api\/mail\/apercu$/, (route) =>
    json(route, {
      rappels: [
        {
          destinataire: "informatique@exemple.test",
          elements: { renouv: 10, depart: 1, nonrestit: 2, besoins: 3, purge: 1, revue: 1 },
        },
        {
          destinataire: "rh.nord@exemple.test",
          elements: { renouv: 0, depart: 1, nonrestit: 0, besoins: 2, purge: 0, revue: 0 },
        },
      ],
      rapport: ["informatique@exemple.test"],
    }));
}

// Page Stockage : etat SharePoint Online ou DocuWare + resultat de test de connexion.
export function simulerStockage(backend) {
  const estSharePoint = backend === "sharepoint";
  const status = {
    active: backend,
    backends: ["local", "smb", "webdav", "sharepoint", "docuware"],
    documents_seulement: true,
    description: estSharePoint
      ? { site: "zz.sharepoint.test:/sites/Kikan", bibliotheque: "Documents", dossier: "Kikan" }
      : { armoire: "Kikan", champs_associes: ["annee", "cle", "entite", "numero", "type"] },
    documents: {
      par_backend: {
        local: 0,
        smb: 0,
        webdav: 0,
        sharepoint: estSharePoint ? 2 : 0,
        docuware: estSharePoint ? 0 : 2,
      },
      en_attente_de_depot: 0,
      references_illisibles: 0,
    },
    pieces_jointes: {
      active: "local",
      description: {},
      par_backend: { local: 0 },
      total: 0,
      en_attente_de_depot: 0,
      volume_octets: 0,
      plafond_octets: 2147483648,
    },
  };
  return async (page) => {
    await page.route(/\/api\/storage\/status$/, (route) => json(route, status));
    await page.route(/\/api\/storage\/test$/, (route) =>
      json(route, {
        backend,
        ok: true,
        latency_ms: estSharePoint ? 4 : 6,
        detail: "écriture, lecture et suppression réussies",
      }));
  };
}

// Bandeau "Sauvegarde a verifier" sur le tableau de bord.
export async function simulerBackupAlerte(page) {
  await page.route(/\/api\/backup\/status$/, (route) =>
    json(route, { alerte: true, configure: true, dernier_echec: "échec simulé", age_heures: 48 }));
}

// Compte RH limite a l'entite Exemple Nord (barre laterale + liste filtree).
export async function simulerRhLimite(page) {
  const entites = await apiGet(page.request, "/entites");
  const nord = entites.find((e) => e.nom === "Exemple Nord");
  if (!nord) throw new Error("entite Exemple Nord introuvable dans le jeu de demonstration");
  await page.route(/\/api\/auth\/me$/, (route) =>
    json(route, {
      username: "demo.rh.nord",
      role: "rh",
      must_change_password: false,
      portee: { vide: false, globale: false, entites: [nord.id] },
    }));
  await page.route(/\/api\/users$/, async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const reponse = await route.fetch();
    const liste = await reponse.json();
    return route.fulfill({ response: reponse, json: liste.filter((u) => u.entite_id === nord.id) });
  });
  await page.route(/\/api\/postes\/demandes\/miennes$/, (route) => json(route, []));
}

// Compte RH sans aucun perimetre defini (bandeau d'alerte + listes vides).
export async function simulerSansPerimetre(page) {
  await page.route(/\/api\/auth\/me$/, (route) =>
    json(route, {
      username: "rh.sans.perimetre",
      role: "rh",
      must_change_password: false,
      portee: { vide: true, globale: false, entites: [] },
    }));
  await page.route(/\/api\/accueil$/, (route) => json(route, {
    utilisateurs: { total: 0, en_depart: 0 },
    actifs: { total: 0, affecte: 0, stock: 0 },
    compteurs: { arrivees: 0, departs: 0, anomalies: 0 },
    departs: { limite: 50, en_depart: [], en_depart_total: 0, sortis_recents: [], sortis_recents_total: 0 },
  }));
  await page.route(/\/api\/accueil\/compteurs$/, (route) => json(route, { arrivees: 0, departs: 0 }));
  await page.route(/\/api\/users$/, (route) => json(route, []));
  await page.route(/\/api\/assets$/, (route) => json(route, []));
  await page.route(/\/api\/besoins(\?.*)?$/, (route) => json(route, []));
  await page.route(/\/api\/revues\/anomalies$/, (route) => json(route, { count: 0, anomalies: [] }));
  await page.route(/\/api\/stats$/, (route) => json(route, { besoins_a_traiter: 0 }));
  await page.route(/\/api\/confirmations\/compteur$/, (route) => json(route, 0));
  await page.route(/\/api\/postes\/demandes\/miennes$/, (route) => json(route, []));
}

// Compte RH avec perimetre sur toute l'organisation (ex. saisie de salarie ou demande de poste).
export async function simulerRhGlobal(page) {
  await page.route(/\/api\/auth\/me$/, (route) =>
    json(route, {
      username: "rh.demo",
      role: "rh",
      must_change_password: false,
      portee: { vide: false, globale: true, entites: [] },
    }));
  await page.route(/\/api\/postes\/demandes\/miennes$/, (route) => json(route, []));
}

// Notification affichee a un compte RH lorsque sa demande de poste vient d'etre acceptee.
export async function simulerNotificationDemandePoste(page) {
  await page.route(/\/api\/auth\/me$/, (route) =>
    json(route, {
      username: "rh.demo",
      role: "rh",
      must_change_password: false,
      portee: { vide: false, globale: true, entites: [] },
    }));
  await page.route(/\/api\/postes\/demandes\/miennes$/, (route) =>
    json(route, [
      {
        id: 901,
        libelle_propose: "Chauffeur poids lourd",
        statut: "acceptee",
        code_poste: "CHAUFFEUR-POIDS-LOURD",
        a_signaler: true,
        message: "Votre demande de poste « Chauffeur poids lourd » a été acceptée : poste CHAUFFEUR-POIDS-LOURD disponible dans la fiche salarié.",
      },
    ]));
  await page.route(/\/api\/postes\/demandes\/vues$/, (route) => json(route, { ok: true }));
}

// Page Besoins vue par un compte RH sur un arrivant qui a deja un besoin "demande".
export async function cheminEtSimulationBesoinsRh(page) {
  const besoins = await apiGet(page.request, "/besoins");
  const liste = Array.isArray(besoins) ? besoins : besoins.items || [];
  const demande = liste.find((b) => b.statut === "demande");
  if (!demande) throw new Error("aucun besoin au statut demande dans le jeu de demonstration");
  const users = await apiGet(page.request, "/users");
  const salarie = users.find((u) => u.id === demande.user_id);
  const entiteId = salarie?.entite_id;
  await page.route(/\/api\/auth\/me$/, (route) =>
    json(route, {
      username: "demo.rh",
      role: "rh",
      must_change_password: false,
      portee: { vide: false, globale: !entiteId, entites: entiteId ? [entiteId] : [] },
    }));
  await page.route(/\/api\/postes\/demandes\/miennes$/, (route) => json(route, []));
  return `/besoins?user=${demande.user_id}`;
}

// Parametrage > Postes a la premiere installation (liste vide).
export async function simulerPostesVides(page) {
  await page.route(/\/api\/parametres\/postes$/, (route) =>
    (route.request().method() === "GET" ? json(route, []) : route.continue()));
  await page.route(/\/api\/parametres\/postes\/demandes$/, (route) =>
    json(route, { en_attente: [], traitees: [] }));
}

// Parametrage > Postes : trois demandes d'ajout en attente (dont une du compte connecte).
export async function simulerPostesDemandes(page) {
  await page.route(/\/api\/parametres\/postes\/demandes$/, (route) =>
    json(route, {
      en_attente: [
        {
          id: 911,
          cree_le: "2026-11-29T10:02:00",
          libelle_propose: "Agent de quai",
          motif: "Poste créé dans l'outil de recrutement",
          demande_par: "jeton : SIRH fictif",
          statut: "en_attente",
          la_mienne: false,
        },
        {
          id: 912,
          cree_le: "2026-11-29T10:02:00",
          libelle_propose: "Technicien informatique N2",
          motif: "Distinguer le support de niveau 2",
          demande_par: "admin",
          statut: "en_attente",
          la_mienne: true,
        },
        {
          id: 913,
          cree_le: "2026-11-29T10:02:00",
          libelle_propose: "Chauffeur poids lourd",
          motif: "Nouveau site de stockage, recrutements prévus",
          demande_par: "rh.demo",
          statut: "en_attente",
          la_mienne: false,
        },
      ],
      traitees: [],
    }));
}

// Parametrage > Etat du scellement : certificat signe par une AC fictive (chaine a 2 certificats).
export async function simulerEtatScellement(page) {
  await page.route(/\/api\/parametres\/etat$/, async (route) => {
    const reponse = await route.fetch();
    const corps = await reponse.json();
    return route.fulfill({
      response: reponse,
      json: {
        ...corps,
        certificat: {
          sujet: "CN=Kikan Seal,O=Exemple Fictif",
          emetteur: "CN=AC Cachets Exemple,O=Exemple Fictif",
          auto_signe: false,
          valide_du: "2026-01-15",
          valide_au: "2029-01-15",
          jours_restants: 775,
          empreinte_sha256: "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        },
        chaine: { etat: "valide", certificats: 2 },
        secret: { etat: "present", certificat_correspond: true, cle_en_clair: false },
      },
    });
  });
}

// Parametrage > Revue des acces : periode configuree + historique SMSI.
export async function simulerRevueAccesParametres(page) {
  await page.route(/\/api\/parametres\/revue-acces$/, (route) =>
    (route.request().method() === "GET" ? json(route, {
      periodes: [1, 3, 6, 12],
      reference_max: 200,
      situation: {
        periode_mois: 12,
        periode_defaut: 12,
        derniere_complete: { id: 1, titre: "Revue des accès 2026 S2", cloture_le: "2026-09-15T17:00:00" },
        echeance: "2027-09-15",
        revue_en_cours: null,
      },
      apercu: {
        "1": { echeance: "2026-10-15", etat: "en_retard", jours_restants: -45 },
        "3": { echeance: "2026-12-15", etat: "a_jour", jours_restants: 16 },
        "6": { echeance: "2027-03-15", etat: "a_jour", jours_restants: 106 },
        "12": { echeance: "2027-09-15", etat: "a_jour", jours_restants: 289 },
      },
      historique: [
        { le: "2026-11-29T13:41:00", compte: "info.demo", ancienne: 6, nouvelle: 12, reference: "Revue de direction 2026" },
        { le: "2026-11-29T13:41:00", compte: "info2.demo", ancienne: 12, nouvelle: 6, reference: "PSSI v3, section 5.18" },
      ],
    }) : route.continue()));
}

// Revue des acces > onglet Revues : echeances propres par application (en retard, bientot due, a jour).
export async function simulerRevueEcheancesApps(page) {
  await page.route(/\/api\/revues$/, (route) =>
    (route.request().method() === "GET" ? json(route, [
      {
        id: 1, titre: "Revue des accès 2026 S2", statut: "cloturee",
        cree_le: "2026-09-01T09:00:00", cree_par: "info.demo", echeance: "2026-09-30",
        cloture_le: "2026-09-15T17:00:00", cloture_par: "info.demo",
        complete: true, perimetre_libelle: "", rapport: true,
        total: 42, a_traiter: 0, maintenu: 40, a_retirer: 2, anomalies: 0,
      },
    ]) : route.continue()));
  await page.route(/\/api\/revues\/periodique$/, (route) =>
    json(route, {
      periode_mois: 12,
      periode_defaut: 12,
      derniere_complete: { id: 1, titre: "Revue des accès 2026 S2", cloture_le: "2026-09-15T17:00:00" },
      echeance: "2027-09-15",
      etat: "a_jour",
      jours_restants: 289,
      revue_en_cours: null,
      date_limite_proposee: "2027-09-15",
      applications: [
        {
          application_id: 1, nom: "Paie", periode_mois: 1, acces_actifs: 12,
          derniere_revue: { titre: "Revue des accès 2026 S2", cloture_le: "2026-09-15T17:00:00" },
          echeance: "2026-10-15", etat: "en_retard", jours_restants: -45,
        },
        {
          application_id: 2, nom: "ERP Gestion", periode_mois: 1, acces_actifs: 48,
          derniere_revue: { titre: "Revue ciblée ERP", cloture_le: "2026-11-05T14:00:00" },
          echeance: "2026-12-05", etat: "bientot_due", jours_restants: 6,
        },
        {
          application_id: 3, nom: "VPN", periode_mois: 6, acces_actifs: 35,
          derniere_revue: { titre: "Revue des accès 2026 S2", cloture_le: "2026-09-15T17:00:00" },
          echeance: "2027-03-15", etat: "a_jour", jours_restants: 106,
        },
      ],
    }));
}

// Fin de session proche (lot P5-e) : le serveur annonce 2 minutes restantes, donc la boite d'avertissement s'ouvre tout de suite.
export async function simulerFinDeSession(page) {
  await page.route(/\/api\/auth\/session$/, (route) =>
    json(route, { restant_s: 119, plafond_restant_s: 40000, duree_s: 14400, avertir_avant_s: 120, peut_prolonger: true }));
}
