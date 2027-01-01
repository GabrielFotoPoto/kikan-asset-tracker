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

// Ecran de connexion : oubli de mot de passe disponible, ou bouton Microsoft 365 actif avec compte local de secours.
export async function simulerOubliMotDePasse(page) {
  await page.route(/\/api\/auth\/reset\/config$/, (route) => json(route, { disponible: true }));
}

export async function simulerSsoActif(page) {
  await page.route(/\/api\/auth\/sso\/config$/, (route) => json(route, { actif: true, mode_local: "autorise" }));
}

// Regle de premiere connexion (LDAP ou Microsoft 365 actif) : les deux premiers salaries actifs sont a valider, les autres ont
// une permission en cours. L'autorisation simulee ne sort pas du navigateur.
export async function simulerPremiereConnexion(page) {
  const autorises = new Set();
  await page.route(/\/api\/users$/, async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const reponse = await route.fetch();
    const liste = await reponse.json();
    const aValider = new Set(liste.filter((u) => u.statut === "actif").slice(0, 2).map((u) => u.id));
    return route.fulfill({ response: reponse, json: liste.map((u) => {
      const a_valider = aValider.has(u.id) && !autorises.has(u.id);
      return { ...u, premiere_liaison: { liee: false, jusqu_au: a_valider ? null : "2027-03-23", a_valider } };
    }) });
  });
  await page.route(/\/api\/users\/premiere-liaison$/, (route) => {
    const { ids } = route.request().postDataJSON();
    ids.forEach((id) => autorises.add(id));
    return json(route, { nb_autorises: ids.length, nb_ignores: 0, jusqu_au: "2027-03-23", autorises: ids, ignores: [], ignores_par_motif: {} });
  });
}

// Changement de mot de passe impose au premier acces (sans modifier le compte admin de la pile).
export async function simulerMotDePasseProvisoire(page) {
  await page.route(/\/api\/auth\/me$/, (route) => json(route, {
    username: "compte.provisoire",
    role: "informatique",
    must_change_password: true,
    portee: { globale: true, vide: false },
  }));
}

export const ID_CONFIRMATION_SIMULEE = "f1c70000000000000000000000000001";

// Liste "A valider" remplie : une demande ordinaire et une demande proche de l'expiration (<= 60 s), plus l'entree du menu.
export async function simulerAValider(page) {
  await page.route(/\/api\/confirmations\/compteur$/, (route) =>
    json(route, { en_attente: 2, delegations_actives: 1 }));
  await page.route(/\/api\/confirmations$/, (route) => {
    const maintenant = Date.now();
    return json(route, [
      {
        id: ID_CONFIRMATION_SIMULEE,
        numero: "CF-0001",
        operation: "users.creer",
        libelle: "Création d'un salarié",
        entite: "Filiale fictive",
        propose_par: "Assistant fictif",
        cree_le: new Date(maintenant - 60_000).toISOString(),
        expire_le: new Date(maintenant + 240_000).toISOString(),
      },
      {
        id: "f1c70000000000000000000000000002",
        numero: "CF-0002",
        operation: "users.completer",
        libelle: "Compléter une fiche salarié",
        entite: "Siège fictif",
        propose_par: "Assistant fictif",
        cree_le: new Date(maintenant - 260_000).toISOString(),
        expire_le: new Date(maintenant + 45_000).toISOString(),
      },
    ]);
  });
}

// Carte de confirmation en attente (modification avec champ change, valeur ignoree et champ inchange replie).
export async function simulerCarteConfirmation(page) {
  await page.route(/\/api\/confirmations\/compteur$/, (route) =>
    json(route, { en_attente: 1, delegations_actives: 1 }));
  await page.route(new RegExp(`/api/confirmations/${ID_CONFIRMATION_SIMULEE}$`), (route) => {
    const maintenant = Date.now();
    return json(route, {
      id: ID_CONFIRMATION_SIMULEE,
      numero: "CF-0001",
      operation: "users.lier",
      libelle: "Lier une fiche salarié existante et compléter les champs vides",
      statut: "en_attente",
      entite: "Filiale fictive",
      propose_par: "Assistant fictif",
      cree_le: new Date(maintenant - 45_000).toISOString(),
      expire_le: new Date(maintenant + 255_000).toISOString(),
      empreinte: "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
      empreinte_courte: "0123-4567",
      recapitulatif: [
        { champ: "id_externe", libelle: "Identifiant externe", avant: null, valeur: "ext-fictif-01" },
        { champ: "service", libelle: "Service", avant: null, valeur: "Exploitation" },
        { champ: "email", libelle: "E-mail", avant: "camille.fictif@exemple.test", valeur: "camille.fictif@exemple.test", ignoree: true, propose: "autre.fictif@exemple.test" },
        { champ: "nom", libelle: "Nom", avant: "Fictif", valeur: "Fictif" },
      ],
    });
  });
}

// Fenetre "Demander un nouveau poste" avec demandes existantes (en attente et acceptee).
export async function simulerDemandePoste(page) {
  await page.route(/\/api\/postes\/demandes\/miennes$/, (route) => json(route, [
    { id: 901, libelle_propose: "Opérateur fictif", statut: "en_attente", cree_le: "2026-11-28T09:00:00", commentaire: null, a_signaler: false },
    { id: 902, libelle_propose: "Magasinier fictif", statut: "acceptee", code_poste: "MAGASINIER-FICTIF", traite_le: "2026-11-29T10:00:00", commentaire: "Ajouté au référentiel", a_signaler: false },
  ]));
}

// Page A propos avec verification des mises a jour active (bandeau de mise a jour disponible).
export async function simulerAProposMaj(page) {
  await page.route(/\/api\/apropos\/mise-a-jour/, (route) => json(route, {
    verification_active: true,
    disponible: true,
    derniere_version: "0.99.0",
    date_publication: "2026-12-01",
    url_release: "https://exemple.invalid/v0.99.0",
  }));
}

// Notification visible (bandeau d'avis de demande de poste traitee) pour auditer le composant Notifications.
export async function simulerNotification(page) {
  await page.route(/\/api\/postes\/demandes\/miennes$/, (route) => json(route, [
    { id: 903, libelle_propose: "Technicien fictif", statut: "acceptee", a_signaler: true, message: "Votre demande de poste « Technicien fictif » a été acceptée." },
  ]));
  await page.route(/\/api\/postes\/demandes\/vues$/, (route) => json(route, { ok: true }));
}

// Listes vides simulees pour l'audit d'accessibilite des etats vides (lot A2), sans toucher aux donnees de demonstration.
export async function simulerMaterielVide(page) {
  await page.route(/\/api\/assets(?:\?.*)?$/, (route) =>
    (route.request().method() === "GET" ? json(route, []) : route.continue()));
}

export async function simulerTicketsVide(page) {
  await page.route(/\/api\/tickets\/recherche$/, (route) => json(route, { items: [], total: 0 }));
  await page.route(/\/api\/tickets$/, (route) =>
    (route.request().method() === "GET" ? json(route, { items: [], total: 0 }) : route.continue()));
}

// Accueil « Aujourd'hui » simule par role (informatique, rh, lecture) et etat (normal ou Tout est a jour)
// pour auditer tous les cas (lot C1) sans toucher aux donnees de demonstration. Donnees entierement fictives.
export function simulerAccueilRole(role, { toutAJour = false } = {}) {
  return async function (page) {
    const estLecture = role === "lecture";
    const enDepart = toutAJour
      ? []
      : [
          estLecture
            ? { id: 901, nom: "Exemple", prenom: "Alice", matricule: "FICT-001", statut: "en_depart" }
            : { id: 901, nom: "Exemple", prenom: "Alice", matricule: "FICT-001", statut: "en_depart", date_sortie: "2099-12-20" },
        ];
    const besoins = toutAJour ? 0 : (estLecture ? 0 : 2);
    const anomalies = toutAJour ? 0 : 1;
    const retard = toutAJour ? 0 : (role === "informatique" ? 1 : 0);
    const tickets = toutAJour ? 0 : (role === "informatique" ? 3 : 0);
    const confirmations = toutAJour ? 0 : (role === "rh" ? 1 : 0);

    await page.route(/\/api\/auth\/me$/, (route) => json(route, {
      username: `audit.${role}`,
      nom_affiche: `Compte ${role} fictif`,
      role,
      must_change_password: false,
      portee: { globale: true, vide: false },
    }));
    await page.route(/\/api\/accueil$/, (route) => json(route, {
      utilisateurs: { total: 42, en_depart: enDepart.length },
      actifs: { total: 80, affecte: 62, stock: 18 },
      compteurs: { besoins, anomalies, retard },
      departs: {
        limite: 50,
        en_depart: enDepart,
        en_depart_total: enDepart.length,
        sortis_recents: [],
        sortis_recents_total: 0,
      },
    }));
    await page.route(/\/api\/accueil\/compteurs$/, (route) => json(route, { besoins, anomalies, retard }));
    await page.route(/\/api\/revues\/anomalies$/, (route) => json(route, { count: anomalies }));
    await page.route(/\/api\/confirmations\/compteur$/, (route) => json(route, { en_attente: confirmations, delegations_actives: 0 }));
    await page.route(/\/api\/tickets\/compteurs$/, (route) => json(route, { nouveaux: tickets }));
    await page.route(/\/api\/backup\/status$/, (route) => json(route, { configure: true, alerte: false }));
    await page.route(/\/api\/apropos\/mise-a-jour/, (route) => json(route, { verification_active: false, disponible: false }));
    await page.route(/\/api\/postes\/demandes\/miennes$/, (route) => json(route, []));
  };
}

// Parametrage > Evenements sortants (lot P16b) : etat fictif de l'envoi (nom d'hote d'exemple, aucune adresse reelle)
// et resultat de l'envoi de test. "erreur" simule une lecture en echec, "test429" un second test dans la minute.
const ETAT_WEBHOOKS_FICTIF = {
  actif: true, etat: "normal", motif_desactivation: null, hote: "n8n.exemple.local",
  evenements: ["depart.cloture", "depart.declare", "remise.signee", "restitution.signee"],
  envoyes: 12, echecs_definitifs: 0, abandonnes: 0, file: 0, file_max: 500,
  dernier_succes: "2026-12-04T09:15:36Z", dernier_echec: null, derniere_erreur: null,
  tentatives_max: 4, delai_sec: 5, secret_defini: true, depuis: "2026-12-04T08:00:00Z",
};

export function simulerWebhooks(etat = "normal") {
  return async (page) => {
    if (etat === "erreur") {
      await page.route(/\/api\/webhooks\/etat$/, (route) => route.fulfill({
        status: 500, contentType: "application/json", body: JSON.stringify({ detail: "erreur interne" }),
      }));
      return;
    }
    const corps = { ...ETAT_WEBHOOKS_FICTIF };
    if (etat === "en_echec") {
      Object.assign(corps, { etat: "en_echec", echecs_definitifs: 3, dernier_echec: "2026-12-04T09:02:11Z", derniere_erreur: "timeout", file: 2 });
    }
    if (etat === "desactive" || etat === "configuration_refusee") {
      Object.assign(corps, { hote: null, secret_defini: false, envoyes: 0, dernier_succes: null });
    }
    if (etat === "desactive") Object.assign(corps, { actif: false, etat: "desactive" });
    if (etat === "configuration_refusee") Object.assign(corps, { etat: "configuration_refusee", motif_desactivation: "Secret absent" });
    await page.route(/\/api\/webhooks\/etat$/, (route) =>
      (route.request().method() === "GET" ? json(route, corps) : route.continue()));
    await page.route(/\/api\/webhooks\/test$/, (route) => {
      if (route.request().method() !== "POST") return route.continue();
      if (etat === "test429") {
        return route.fulfill({
          status: 429, contentType: "application/json", headers: { "Retry-After": "42" },
          body: JSON.stringify({ detail: "Un test par minute au plus" }),
        });
      }
      return json(route, { resultat: "ok", code_http: 200, motif: null, duree_ms: 123 });
    });
  };
}


// ---- Confier la conversation a un assistant (issue #486) : routes de lecture et d'ouverture simulees, etat modifiable ----
const ASSISTANTS_DEMO = [{ id: 7001, nom: "Assistant RH démo" }, { id: 7002, nom: "Assistant lecture démo" }];
const CODE_FICTIF = "kdg_DEMO-FICTIF-0000000000000000000000000000000";
const etatsDelegation = new WeakMap();

const delegationDemo = (secondes) => ({
  id: 7101, assistant: ASSISTANTS_DEMO[0], expire_le: new Date(Date.now() + secondes * 1000).toISOString().slice(0, 19),
});

// options : assistants (liste personnelle), secondes (delegation deja active, restant), refus (l'ouverture repond 404).
export async function simulerDelegation(page, { assistants = ASSISTANTS_DEMO, secondes = null, refus = false } = {}) {
  const etat = { delegations: secondes === null ? [] : [delegationDemo(secondes)] };
  etatsDelegation.set(page, etat);
  await page.route(/\/api\/confirmations\/compteur$/, (route) =>
    json(route, { en_attente: 0, delegations_actives: etat.delegations.length, assistants_disponibles: assistants.length }));
  await page.route(/\/api\/delegations\/assistants$/, (route) => json(route, assistants));
  await page.route(/\/api\/delegations\/\d+\/terminer$/, (route) => {
    etat.delegations = [];
    return route.fulfill({ status: 204 });
  });
  await page.route(/\/api\/delegations$/, (route) => {
    if (route.request().method() !== "POST") return json(route, etat.delegations);
    if (refus) return route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ detail: "Assistant introuvable" }) });
    etat.delegations = [delegationDemo(1800)];
    return route.fulfill({ status: 201, contentType: "application/json",
      body: JSON.stringify({ id: 7101, delegation: CODE_FICTIF, expire_le: etat.delegations[0].expire_le }) });
  });
}

// Kikan coupe la delegation (deconnexion, compte desactive, jeton revoque) : la prochaine lecture ne la liste plus.
export async function couperDelegation(page) {
  etatsDelegation.get(page).delegations = [];
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
}

export const simulerDelegationAucune = (page) => simulerDelegation(page);
export const simulerDelegationAucunAssistant = (page) => simulerDelegation(page, { assistants: [] });
export const simulerDelegationActive = (page) => simulerDelegation(page, { secondes: 1450 });
export const simulerDelegationProche = (page) => simulerDelegation(page, { secondes: 270 });
export const simulerDelegationRefus = (page) => simulerDelegation(page, { refus: true });

// Import CERT-FR : la pile de test n'appelle jamais le CERT-FR, l'avis montre est fictif.
export const REFERENCE_FICTIVE = "CERTFR-2026-AVI-0001";
const URL_AVIS_FICTIF = `https://cert.cyber.gouv.fr/avis/${REFERENCE_FICTIVE}/`;
const AVIS_FICTIF = {
  titre: "Multiples vulnérabilités dans Logiciel Fictif", date_publication: "2026-12-17", date_revision: "2026-12-18", date_cloture: null,
  resume: "De multiples vulnérabilités ont été découvertes dans Logiciel Fictif. Elles permettent une exécution de code à distance.",
  cves: ["CVE-2026-99001", "CVE-2026-99002"], produits: ["Logiciel Fictif versions 8.3.x antérieures à 8.3.38"],
  risques: ["Exécution de code arbitraire à distance", "Déni de service à distance"],
  liens: [], revisions: [{ date: "2026-12-18", description: "Ajout d'une CVE" }], champs_manquants: [],
  avis_editeurs: [{ titre: "Bulletin de sécurité de l'éditeur fictif", url: "https://editeur.exemple.test/securite/2026-01", date_publication: "2026-12-17", cliquable: true }],
  url_source: URL_AVIS_FICTIF,
};

export async function simulerApercuCertFr(page) {
  await page.route(/\/api\/correctifs\/apercu$/, (route) => json(route, {
    reference: REFERENCE_FICTIVE, type: "avis", lien: URL_AVIS_FICTIF, import_actif: true, erreur: null, avis: AVIS_FICTIF,
  }));
}

// Fiche d'un ticket de correctif reel, completee d'un avis importe et d'une relecture qui le change.
export async function simulerAvisImporte(page) {
  await page.route(/\/api\/tickets\/\d+\/correctif$/, async (route) => {
    const fiche = await (await route.fetch()).json();
    await json(route, {
      ...fiche, reference_certfr: REFERENCE_FICTIVE, lien: URL_AVIS_FICTIF, avis: AVIS_FICTIF, avis_copie_le: "2026-12-18T09:30:00Z",
      import_certfr_actif: true, exploitation: "active", importance_proposee: { valeur: "critique", raison: "exploitation_active" },
    });
  });
  await page.route(/\/correctif\/actualisation$/, (route) => json(route, {
    reference_certfr: REFERENCE_FICTIVE, empreinte: "fictive", applique: false, erreur: null,
    differences: [{ champ: "cves", avant: ["CVE-2026-99001"], apres: ["CVE-2026-99001", "CVE-2026-99002"] }],
  }));
}

// Veille du CERT-FR : avis fictifs tenus en memoire pour la page, les actions ne touchent pas la base.
const avisFictif = (reference, type, titre) => ({
  reference, type, titre, resume: "Résumé fictif.", publie_le: "2026-12-22", lu_le: "2026-12-22T07:10:00Z", statut: "a_valider",
  traite_le: null, lien: `https://cert.cyber.gouv.fr/${type}/${reference}/`,
});
export const AVIS_PROPOSES = [
  avisFictif("CERTFR-2026-ALE-999", "alerte", "Vulnérabilité fictive exploitée <script>alert(1)</script>"),
  avisFictif("CERTFR-2026-AVI-9001", "avis", "Vulnérabilités dans Produit DEMO A"),
  avisFictif("CERTFR-2026-AVI-9005", "avis", "Vulnérabilité dans Produit DEMO B"),
];

export async function simulerVeille(page, { echec = false, ticketExistant } = {}) {
  let aValider = [...AVIS_PROPOSES];
  let ecartes = [];
  const veille = () => ({
    active: true, intervalle_heures: 6, conservation_jours: 90, ignores: 0, erreur: echec ? "injoignable" : null, derniere_lecture: new Date(Date.now() - (echec ? 3 * 86400000 : 3600000)).toISOString(),
    non_lus: echec ? { nombre: 3, au_moins: false, references: ["CERTFR-2026-AVI-9002", "CERTFR-2026-AVI-9003", "CERTFR-2026-AVI-9004"],
      url_liste: "https://cert.cyber.gouv.fr/avis/" } : { nombre: 0, au_moins: false, references: [], url_liste: null },
  });
  await page.route(/\/api\/correctifs\/avis\?/, (route) => {
    const lignes = route.request().url().includes("statut=ecarte") ? ecartes : aValider;
    return json(route, { veille: veille(), total: lignes.length, lignes });
  });
  await page.route(/\/api\/correctifs\/avis\/(ecarter|retablir)$/, (route) => {
    const { references } = route.request().postDataJSON();
    const ecarte = route.request().url().endsWith("ecarter");
    const deplaces = (ecarte ? aValider : ecartes).filter((a) => references.includes(a.reference))
      .map((a) => ({ ...a, traite_le: ecarte ? new Date().toISOString() : null }));
    aValider = ecarte ? aValider.filter((a) => !references.includes(a.reference)) : [...aValider, ...deplaces];
    ecartes = ecarte ? [...ecartes, ...deplaces] : ecartes.filter((a) => !references.includes(a.reference));
    return json(route, ecarte ? { ecartes: references.length } : { retablis: references.length });
  });
  await page.route(/\/api\/correctifs\/avis\/CERTFR-[0-9A-Z-]+\/ticket$/, (route) => {
    aValider = aValider.filter((a) => !route.request().url().includes(a.reference));
    return route.fulfill({ status: ticketExistant ? 200 : 201, json: { ticket_id: 1, reference: "TKT-2026-0001", echeance: "2027-01-05", avis_importe: false,
      statut: "nouveau", suivi_actif: true, ...ticketExistant } });
  });
  await page.route(/\/api\/accueil\/compteurs$/, async (route) => {
    const compteurs = await (await route.fetch()).json();
    await json(route, { ...compteurs, avis_a_valider: aValider.length, ...(echec ? { veille_jours_sans_lecture: 3 } : {}) });
  });
}
export const simulerVeilleEnEchec = (page) => simulerVeille(page, { echec: true });

// Fiche d'un ticket venu d'un mail avec une proposition de l'IA a verifier : nature de securite et deux champs applicables.
export async function simulerPropositionIa(page) {
  await page.route(/\/api\/tickets\/\d+$/, async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const reponse = await route.fetch();
    const ticket = await reponse.json();
    await route.fulfill({ response: reponse, json: { ...ticket, statut: "nouveau", proposition_ia: {
      version: 1, statut: "a_verifier", nature_code: null, nature_libelle: null, nature_securite_code: "message_suspect",
      nature_securite_libelle: "Message suspect", criticite: ticket.criticite === "critique" ? "haute" : "critique",
      titre: "DEMO : écran figé à l'ouverture de l'application", champs_appliques: [], titre_precedent: null,
      traitee_par: null, traitee_le: null,
    } } });
  });
}

// Changements EDR et encart Vu par l'EDR (PR 3/10) : donnees strictement fictives (ZZ-TEST-*, DEMO-*),
// alignees sur les vraies reponses de backend/app/edr_changements.py.
function construirePropositionsEdr() {
  const emp = (c) => c.repeat(64);
  const empAcc = (c) => `${c}${"0".repeat(63)}`;
  const visibles = [
    {
      source_id: 1, machine_edr_id: 101, id_edr: "edr-pc-001", genre: "nouvelle_machine",
      empreinte: emp("a"), empreinte_acceptation: empAcc("a"), nom_hote: "ZZ-TEST-PC-001", numero_serie: "DEMO-SN-0001",
      os_nom: "Windows 11", os_type: "desktop", os_version: "24H2",
      categorie: "poste", etat: "absente", a_part: false, groupable: true, preselectionnable: true,
      asset_id: null, candidats_asset_ids: [], avant: null, apres: "ZZ-TEST-PC-001",
      derniere_vue_le: "2026-12-31T06:00:00Z", jours_absence: null, masquee: false, decision: null, jusqu_au: null,
    },
    {
      source_id: 1, machine_edr_id: 102, id_edr: "edr-mob-001", genre: "nouvelle_machine",
      empreinte: emp("b"), empreinte_acceptation: empAcc("b"), nom_hote: "ZZ-TEST-MOB-001", numero_serie: null,
      os_nom: "Android 15", os_type: "mobile", os_version: "15",
      categorie: "mobile", etat: "sans_serie", a_part: true, groupable: true, preselectionnable: false,
      asset_id: null, candidats_asset_ids: [], avant: null, apres: "ZZ-TEST-MOB-001",
      derniere_vue_le: "2026-12-31T06:00:00Z", jours_absence: null, masquee: false, decision: null, jusqu_au: null,
    },
    {
      source_id: 1, machine_edr_id: 103, id_edr: "edr-srv-001", genre: "nouvelle_machine",
      empreinte: emp("c"), empreinte_acceptation: empAcc("c"), nom_hote: "ZZ-TEST-SRV-001", numero_serie: "DEMO-SN-0101",
      os_nom: "Windows Server 2022", os_type: "server", os_version: "21H2",
      categorie: "serveur", etat: "serveur", a_part: false, groupable: true, preselectionnable: false,
      asset_id: null, candidats_asset_ids: [], avant: null, apres: "ZZ-TEST-SRV-001",
      derniere_vue_le: "2026-12-31T06:00:00Z", jours_absence: null, masquee: false, decision: null, jusqu_au: null,
    },
    {
      source_id: 1, machine_edr_id: 104, id_edr: "edr-pc-020", genre: "nom_change",
      empreinte: emp("d"), empreinte_acceptation: empAcc("d"), nom_hote: "ZZ-TEST-PC-120", numero_serie: "DEMO-SN-0020",
      os_nom: "Windows 11", os_type: "desktop", os_version: "24H2",
      categorie: "poste", etat: null, a_part: false, groupable: true, preselectionnable: true,
      asset_id: 1, identifiant_interne_actuel: "ZZ-TEST-PC-020", candidats_asset_ids: [], avant: "ZZ-TEST-PC-020", apres: "ZZ-TEST-PC-120",
      derniere_vue_le: "2026-12-31T06:00:00Z", jours_absence: null, masquee: false, decision: null, jusqu_au: null,
    },
    {
      source_id: 1, machine_edr_id: 108, id_edr: "edr-pc-021", genre: "serie_changee",
      empreinte: emp("1"), empreinte_acceptation: empAcc("1"), nom_hote: "ZZ-TEST-PC-021", numero_serie: "DEMO-SN-0921",
      os_nom: "Windows 11", os_type: "desktop", os_version: "24H2",
      categorie: "poste", etat: null, a_part: false, groupable: false, preselectionnable: false,
      asset_id: 5, identifiant_interne_actuel: "ZZ-TEST-PC-021", candidats_asset_ids: [], avant: "DEMO-SN-0021", apres: "DEMO-SN-0921",
      derniere_vue_le: "2026-12-31T06:00:00Z", jours_absence: null, masquee: false, decision: null, jusqu_au: null,
    },
    {
      source_id: 1, machine_edr_id: 109, id_edr: "edr-pc-005", genre: "rattachement",
      empreinte: emp("2"), empreinte_acceptation: empAcc("2"), nom_hote: "ZZ-TEST-PC-005", numero_serie: "DEMO-SN-0005",
      os_nom: "Windows 11", os_type: "desktop", os_version: "24H2",
      categorie: "poste", etat: null, a_part: false, groupable: false, preselectionnable: false,
      asset_id: 6, identifiant_interne_actuel: "ZZ-TEST-PC-005", candidats_asset_ids: [6], avant: null, apres: "ZZ-TEST-PC-005",
      derniere_vue_le: "2026-12-31T06:00:00Z", jours_absence: null, masquee: false, decision: null, jusqu_au: null,
    },
    {
      source_id: 1, machine_edr_id: 105, id_edr: "edr-pc-050", genre: "plus_vue",
      empreinte: emp("e"), empreinte_acceptation: empAcc("e"), nom_hote: "ZZ-TEST-PC-050", numero_serie: "DEMO-SN-0050",
      os_nom: "Windows 11", os_type: "desktop", os_version: "24H2",
      categorie: "poste", etat: null, a_part: false, groupable: false, preselectionnable: false,
      asset_id: 2, identifiant_interne_actuel: "ZZ-TEST-PC-050", candidats_asset_ids: [], avant: "2026-11-16T06:00:00Z", apres: null,
      derniere_vue_le: "2026-11-16T06:00:00Z", jours_absence: 45, masquee: false, decision: null, jusqu_au: null,
    },
    {
      source_id: 1, machine_edr_id: 106, id_edr: "edr-pc-030", genre: "serie_double",
      empreinte: emp("f"), empreinte_acceptation: empAcc("f"), nom_hote: "ZZ-TEST-PC-030", numero_serie: "DEMO-SN-0030",
      os_nom: "Windows 11", os_type: "desktop", os_version: "24H2",
      categorie: "poste", etat: null, a_part: false, groupable: false, preselectionnable: false,
      asset_id: null, candidats_asset_ids: [3, 4], avant: null, apres: "DEMO-SN-0030",
      derniere_vue_le: "2026-12-31T06:00:00Z", jours_absence: null, masquee: false, decision: null, jusqu_au: null,
    },
  ];
  const masquee = {
    source_id: 1, machine_edr_id: 107, id_edr: "edr-pc-099", genre: "nouvelle_machine",
    empreinte: emp("9"), empreinte_acceptation: empAcc("9"), nom_hote: "ZZ-TEST-PC-099", numero_serie: "DEMO-SN-0099",
    os_nom: "Windows 11", os_type: "desktop", os_version: "24H2",
    categorie: "poste", etat: "absente", a_part: false, groupable: true, preselectionnable: true,
    asset_id: null, candidats_asset_ids: [], avant: null, apres: "ZZ-TEST-PC-099",
    derniere_vue_le: "2026-12-31T06:00:00Z", jours_absence: null, masquee: true, decision: "ignore", jusqu_au: null,
  };
  return { visibles, masquee };
}

function reponseChangementsEdr(visibles, masquee, inclure) {
  const propositions = inclure ? [...visibles, masquee] : visibles;
  const compteurs_par_genre = {};
  for (const p of propositions) {
    compteurs_par_genre[p.genre] = (compteurs_par_genre[p.genre] || 0) + 1;
  }
  return {
    source_active: true,
    mode_actif: "api",
    source_injoignable: false,
    avertissement: null,
    derniere_lecture_le: "2026-12-31T06:00:00Z",
    seuil_obsolescence_jours: 30,
    total_propositions: propositions.length,
    nb_masquees: 1,
    compteurs_par_genre,
    propositions,
    rattachees: [],
  };
}

export async function simulerChangementsEdr(page) {
  const { visibles, masquee } = construirePropositionsEdr();
  await page.route(/\/api\/edr\/changements(\?.*)?$/, (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const inclure = new URL(route.request().url()).searchParams.get("inclure_masquees") === "true";
    return json(route, reponseChangementsEdr(visibles, masquee, inclure));
  });
  await page.route(/\/api\/edr\/materiel\/\d+\/vu-par-edr$/, (route) =>
    json(route, {
      source_active: true,
      vu: true,
      source_injoignable: false,
      avertissement: null,
      source_nom: "DEMO-EDR",
      derniere_lecture_le: "2026-12-31T06:00:00Z",
      nom_hote: "ZZ-TEST-PC-120",
      numero_serie: "DEMO-SN-0020",
      os_nom: "Windows 11",
      os_type: "desktop",
      os_version: "24H2",
      derniere_vue_le: "2026-12-31T06:00:00Z",
    }));
}

export async function simulerVuParEdrPcDemo(page) {
  await simulerChangementsEdr(page);
  await page.route(/\/api\/edr\/materiel\/\d+\/vu-par-edr$/, (route) =>
    json(route, {
      source_active: true,
      vu: true,
      source_injoignable: false,
      avertissement: null,
      source_nom: "DEMO-EDR",
      derniere_lecture_le: "2026-12-31T06:00:00Z",
      nom_hote: "DEMO-PC-0400",
      numero_serie: "DEMO-SN-PC-0400",
      os_nom: "Windows 11",
      os_type: "desktop",
      os_version: "24H2",
      derniere_vue_le: "2026-12-31T06:00:00Z",
    }));
}

export async function simulerChangementsEdrFiches(page) {
  await simulerChangementsEdr(page);
  await page.route(/\/api\/assets$/, (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    return json(route, [
      { id: 1, identifiant_interne: "ZZ-TEST-PC-020", numero_serie: "DEMO-SN-0020", type: "PC portable", statut: "affecte" },
      { id: 2, identifiant_interne: "ZZ-TEST-PC-050", numero_serie: "DEMO-SN-0050", type: "PC portable", statut: "affecte" },
      { id: 3, identifiant_interne: "ZZ-TEST-PC-030", numero_serie: "DEMO-SN-0030", type: "PC fixe", statut: "stock" },
      { id: 4, identifiant_interne: "ZZ-TEST-PC-031", numero_serie: "DEMO-SN-0030", type: "PC fixe", statut: "stock" },
      { id: 5, identifiant_interne: "ZZ-TEST-PC-021", numero_serie: "DEMO-SN-0021", type: "PC portable", statut: "affecte" },
      { id: 6, identifiant_interne: "ZZ-TEST-PC-005", numero_serie: "DEMO-SN-0900", type: "PC portable", statut: "stock" },
    ]);
  });
}

export async function simulerChangementsEdrBilanConflit(page) {
  const { visibles, masquee } = construirePropositionsEdr();
  let apresAccept = false;
  await simulerChangementsEdrFiches(page);
  await page.route(/\/api\/edr\/changements(\?.*)?$/, (route) => {
    if (route.request().method() !== "GET" || !apresAccept) return route.fallback();
    const inclure = new URL(route.request().url()).searchParams.get("inclure_masquees") === "true";
    const restantes = visibles.filter((p) => p.id_edr !== "edr-pc-001");
    return json(route, reponseChangementsEdr(restantes, masquee, inclure));
  });
  await page.route(/\/api\/assets\/catalogue\/types$/, (route) =>
    json(route, ["PC portable", "PC fixe", "Serveur"]));
  await page.route(/\/api\/entites$/, (route) =>
    json(route, [{ id: 1, nom: "ZZ-TEST-Entité A", code: "ZZ-A" }]));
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
            source_id: 1,
            id_edr: "edr-pc-001",
            genre: "nouvelle_machine",
            statut: "cree",
            asset_id: 901,
            identifiant_interne: "ZZ-TEST-PC-001",
            message: null,
            proposition_actuelle: null,
          },
          {
            source_id: 1,
            id_edr: "edr-srv-001",
            genre: "nouvelle_machine",
            statut: "conflit",
            asset_id: null,
            identifiant_interne: null,
            message: "Numéro de série déjà utilisé par une fiche existante.",
            proposition_actuelle: null,
          },
        ],
      }),
    });
  });
}
