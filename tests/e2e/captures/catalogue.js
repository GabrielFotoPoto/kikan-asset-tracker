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

// Catalogue des captures de docs/captures produites automatiquement, sur le jeu de demonstration fictif (scripts/demo_data.py).
// Une entree = un fichier docs/captures/<nom>.png. Champs :
//   chemin   adresse a ouvrir (ou fonction async (page) => adresse, pour un identifiant connu seulement a l'execution)
//   onglet   bouton d'onglet a cliquer apres le chargement (Parametrage, Statistiques)
//   cadre    "page" (fenetre entiere, menu compris : defaut), "contenu" (zone principale seule) ou un selecteur CSS
//   hauteur  hauteur de la fenetre (defaut 900) ; largeur idem (defaut 1440)
//   theme    "light" (defaut) ou "dark"
//   sansSession  page vue avant connexion
//   preparer async (page) => {...} : action avant la capture (ouvrir une fenetre, saisir une recherche...)
//   session  "demandeur" : portail salarie (session creee par lib/session-demandeur.setup.js)
// Les deux seules captures qui restent manuelles sont produites hors de l'interface web : le rendu PNG du PDF d'echange
// (echange-document) et l'interface Mailpit (emails-recapitulatif-recu) ; voir tests/e2e/README.md.
import { request as requeteExterne } from "@playwright/test";
import {
  simulerDelegationActive, simulerDelegationAucunAssistant, simulerDelegationAucune, simulerDelegationProche, simulerPremiereConnexion, simulerRevueEnCours,
  simulerWebhooks, simulerApercuCertFr, simulerAvisImporte, REFERENCE_FICTIVE, simulerVeille, simulerChangementsEdrFiches, simulerChangementsEdrBilanConflit, simulerVuParEdrPcDemo,
} from "../accessibilite/simulations.js";
import { delegationChoix, delegationCode, delegationCoupee, delegationTerminee } from "../lib/delegation-ecran.js";
import { apiGet, apiPost } from "../lib/session.js";
import {
  cheminEtSimulationBesoinsRh, simulerBackupAlerte, simulerEtatScellement, simulerGlpiCapture, simulerMailApercu,
  simulerNotificationDemandePoste, simulerPostesDemandes, simulerPostesVides, simulerRevueAccesParametres,
  simulerFinDeSession, simulerRevueEcheancesApps, simulerRhGlobal, simulerRhLimite, simulerSansPerimetre, simulerStockage,
} from "./simulations.js";

export async function ticketIncident(page) {
  const { items } = await apiGet(page.request, "/tickets?niveau_securite=incident");
  if (!items?.length) throw new Error("aucun ticket incident dans le jeu de demonstration");
  return `/tickets/${items[0].id}`;
}

// Ticket de correctif avec ses appareils (un pilote en echec, une ligne libre), cree une seule fois par jeu de demonstration.
export async function ticketAppareils(page) {
  const titre = "Correctif fictif avec appareils";
  const { items } = await apiGet(page.request, "/tickets");
  let ticket = items?.find((t) => t.titre === titre);
  if (!ticket) {
    for (const n of [1, 2, 3, 4]) {
      await apiPost(page.request, "/assets", { type: "Ordinateur portable", marque: "DEMO", modele: "Modèle A", identifiant_interne: `DEMO-COR-0${n}` });
    }
    ticket = await apiPost(page.request, "/tickets", { nature_code: "correctif_securite", titre, description: "Donnée fictive." });
    const url = `/tickets/${ticket.id}/correctif/appareils`;
    await apiPost(page.request, url, { identifiants: "DEMO-COR-01", pilote: true });
    await apiPost(page.request, url, { identifiants: "DEMO-COR-02 ; DEMO-COR-03 ; DEMO-COR-04", libelle: "Application DEMO (serveur)" });
    const { appareils } = await apiGet(page.request, url);
    const r = await page.request.put(`/api${url}/${appareils[0].id}`, { headers: { "X-Kikan-Request": "1" }, data: { etat: "en_echec" } });
    if (!r.ok()) throw new Error(`resultat du pilote refuse : ${r.status()}`);
  }
  return `/tickets/${ticket.id}`;
}

// Lot 2 anti-phishing : le courriel suspect du jeu de demonstration est une campagne de 37 mails regroupes dans un seul ticket.
export async function ticketCampagne(page) {
  const { items } = await apiGet(page.request, "/tickets");
  const campagne = items?.find((t) => t.nb_mails > 1);
  if (!campagne) throw new Error("aucune campagne (nb_mails > 1) dans le jeu de demonstration");
  return `/tickets/${campagne.id}`;
}

// Marqueur de suspicion : quatre mails fictifs arrivent par l'API /v1 (jeton d'ecriture, comme la passerelle n8n), puis l'informatique
// ecarte la suspicion du dernier. Cree une seule fois par passage, apres le reste du catalogue (ces tickets s'ajoutent a la liste).
let ticketsSuspects = null;
async function creerTicketsSuspects(page) {
  if (ticketsSuspects) return ticketsSuspects;
  const entite = await apiPost(page.request, "/entites", { code: "DEMO-SUSP", nom: "Entité de démonstration (suspicion)" });
  const jeton = await apiPost(page.request, "/integrations/tokens", {
    nom: "Passerelle mail (démonstration)", source: "demo-suspicion", droits: ["tickets_lecture", "tickets_ecriture"], portee_globale: true, jours: 1,
  });
  const externe = await requeteExterne.newContext({ baseURL: process.env.KIKAN_E2E_BASE_URL, ignoreHTTPSErrors: true });
  try {
    const mails = [
      ["anna", "Anna", "phishing", "Facture à régler en urgence", "Bonjour, merci de régler la facture jointe avant ce soir. Cliquez sur le lien pour confirmer."],
      ["lucas", "Lucas", "vol", "Ordinateur portable introuvable", "Mon ordinateur portable a disparu de mon bureau ce matin."],
      ["marc", "Marc", "phishing", "Newsletter fournisseur", "Offre du mois de notre fournisseur habituel."],
      ["nina", "Nina", "aucune", "Imprimante du 2e étage", "L'imprimante du 2e étage n'imprime plus."],
    ];
    const tickets = {};
    for (const [i, [prenom, nom, suspicion, titre, description]] of mails.entries()) {
      const email = `${prenom}.demo@exemple.test`;
      await apiPost(page.request, "/users", { matricule: `DEMO-SUSP-${i + 1}`, nom: "Demo", prenom: nom, email, entite_id: entite.id, statut: "actif" });
      const r = await externe.put(`/api/v1/tickets/demo-suspicion-${i + 1}`, {
        headers: { Authorization: `Bearer ${jeton.jeton}` },
        data: { nature_code: "autre", titre, description, canal: "email", demandeur_email: email, suspicion_securite: suspicion },
      });
      if (!r.ok()) throw new Error(`ticket de suspicion ${titre} : ${r.status()}`);
      tickets[prenom] = await r.json();
    }
    await page.request.delete(`/api/tickets/${tickets.marc.id}/securite/suspicion`, { headers: { "X-Kikan-Request": "1" } });
    ticketsSuspects = tickets;
  } finally {
    await externe.dispose();
  }
  return ticketsSuspects;
}
// Ticket de correctif fictif, cree une seule fois par passage.
let ticketCorrectifCree = null;
export async function ticketCorrectif(page) {
  ticketCorrectifCree ??= await apiPost(page.request, "/tickets", {
    nature_code: "correctif_securite", criticite: "moyenne", titre: "Multiples vulnérabilités dans Logiciel Fictif",
  });
  return `/tickets/${ticketCorrectifCree.id}`;
}

export async function feuilleImportAvis(page) {
  await page.getByRole("button", { name: "Importer un avis CERT-FR" }).click();
  const feuille = page.getByRole("dialog", { name: "Ticket de correctif depuis un avis" });
  await feuille.getByLabel("Référence ou lien CERT-FR").fill(REFERENCE_FICTIVE);
  await feuille.getByRole("button", { name: "Voir l'aperçu" }).click();
  await feuille.getByRole("heading", { name: "Aperçu avant création" }).waitFor();
}

export async function relireAvis(page) {
  await page.getByRole("button", { name: "Actualiser" }).click();
  await page.getByRole("heading", { name: "L'avis a changé" }).waitFor();
}

export const ficheSuspecte = (prenom) => async (page) => `/tickets/${(await creerTicketsSuspects(page))[prenom].id}`;
export const listeSuspecte = async (page) => { await creerTicketsSuspects(page); return "/tickets"; };
// Filtre « Suspicion » de la liste : choisit la valeur (et un niveau de securite) puis attend la liste rechargee.
export const filtrerSuspicion = (valeur, securite) => async (page) => {
  const recharge = () => page.waitForResponse((r) => r.url().endsWith("/api/tickets/recherche") && r.request().method() === "POST");
  if (securite) {
    const reponse = recharge();
    await page.getByRole("combobox", { name: "Sécurité", exact: true }).selectOption(securite);
    await reponse;
  }
  const reponse = recharge();
  await page.getByRole("combobox", { name: "Suspicion", exact: true }).selectOption(valeur);
  await reponse;
};
export const ouvrirConfirmationSuspicion = async (page) => {
  await page.getByRole("button", { name: "Écarter la suspicion" }).click();
  await page.getByRole("dialog", { name: /Écarter la suspicion/ }).waitFor();
};

// Cycle de vie (lot 5) : premiers elements du jeu de demonstration dans l'etat voulu. Un salarie en depart qui detient
// encore du materiel (le constat de non-restitution est alors propose), une remise non signee, un salarie qui a des
// besoins ouverts (proposes a la remise).
export async function departEnCours(page) {
  const enDepart = (await apiGet(page.request, "/users")).filter((u) => u.statut === "en_depart");
  for (const u of enDepart) {
    if ((await apiGet(page.request, `/lifecycle/holdings/${u.id}`)).length > 0) return `/depart/${u.id}`;
  }
  throw new Error("aucun salarie en depart avec du materiel dans le jeu de demonstration");
}

export async function remiseNonSignee(page) {
  const cible = (await apiGet(page.request, "/assignments")).find((a) => !a.date_signature && a.type !== "echange");
  if (!cible) throw new Error("aucune remise non signee dans le jeu de demonstration");
  return `/signer/remise/${cible.id}`;
}

async function remiseAvecBesoins(page) {
  const besoins = await apiGet(page.request, "/besoins");
  const liste = Array.isArray(besoins) ? besoins : besoins.items || [];
  const ouvert = liste.find((b) => b.statut === "demande" || b.statut === "en_preparation");
  if (!ouvert) throw new Error("aucun besoin ouvert dans le jeu de demonstration");
  return `/remises?user=${ouvert.user_id}`;
}

// Charte fictive deposee une fois (le jeu de demonstration n'en contient pas), pour montrer la liste des chartes.
const CHARTE_FICTIVE = "# Charte informatique (exemple fictif)\n\nCe texte sert uniquement aux captures d'écran de la documentation.\n\n"
  + "## Usage du matériel\n\nLe matériel remis reste la propriété de l'entreprise.\n";

async function chartesAvecUneCharte(page) {
  if ((await apiGet(page.request, "/policies")).length === 0) {
    const r = await page.request.post("/api/policies", {
      headers: { "X-Kikan-Request": "1" },
      multipart: { titre: "Charte informatique", file: { name: "charte-fictive.md", mimeType: "text/markdown", buffer: Buffer.from(CHARTE_FICTIVE) } },
    });
    if (!r.ok()) throw new Error(`depot de la charte fictive : ${r.status()}`);
  }
  return "/chartes";
}

// Ouvre l'aperçu de la première charte puis le bloc repliable du texte (au clavier : Entrée sur le résumé).
async function ouvrirTexteDeLaCharte(page) {
  await page.getByRole("button", { name: /^Aperçu de la charte/ }).first().click();
  await page.locator(".k-visionneuse img").first().waitFor();
  const resume = page.locator("details.k-charte-texte-bloc > summary");
  await resume.focus();
  await page.keyboard.press("Enter");
  await page.getByRole("region", { name: /^Texte de la charte, page 1$/ }).waitFor();
  await page.waitForTimeout(300);
}

// Confirmation prouvee (lot 0c-2) : un assistant fictif, une delegation de la session admin, puis des demandes preparees
// comme le ferait l'assistant (jeton + delegation). Donnees fictives ; le jeton n'est jamais ecrit dans une capture.
let assistantDemo = null;
let demandes = 0;

async function garantirAssistantDemo(page) {
  if (!assistantDemo) {
    const jeton = await apiPost(page.request, "/integrations/tokens", {
      nom: "Assistant RH fictif", source: "assistant-rh", droits: ["users_lecture", "users_ecriture", "referentiels_lecture"],
      portee_globale: true, mode_strict: true, jours: 90, usage: "assistant", roles_delegants: ["informatique", "rh"],
    });
    const delegation = await apiPost(page.request, "/delegations", { token_id: jeton.id });
    const entite = (await apiGet(page.request, "/entites")).find((e) => e.code.startsWith("DEMO-") && e.code_parent);
    assistantDemo = { jeton: jeton.jeton, delegation: delegation.delegation, entite: entite.code };
  }
  return assistantDemo;
}

async function garantirJetonVisible(page) {
  const existant = (await apiGet(page.request, "/integrations/tokens")).find(
    (t) => t.nom === "Assistant RH fictif" && !t.revoque_le,
  );
  if (!existant) await garantirAssistantDemo(page);
  return "/parametres?onglet=integrations";
}

async function demandeAssistant(page, prenom, complement = {}, numero = null) {
  const demo = await garantirAssistantDemo(page);
  const n = numero ?? (demandes += 1);
  const r = await page.request.put(`/api/v1/users/capture-cf-${n}?dry_run=true`, {
    headers: { Authorization: `Bearer ${demo.jeton}`, "X-Kikan-Delegation": demo.delegation },
    data: { nom: "Fictif", prenom, matricule: `DEMO-CF-${n}`, date_arrivee: "2027-01-04",
            entite_code: demo.entite, ...complement },
  });
  if (r.status() !== 200) throw new Error(`simulation de l'assistant : ${r.status()}`);
  const corps = await r.json();
  if (!corps.confirmation?.id) throw new Error(`confirmation absente : ${JSON.stringify(corps)}`);
  return { ...corps.confirmation, numeroDemo: n };
}

async function carteEnAttente(page, prenom = "Lea") {
  return `/confirmations/${(await demandeAssistant(page, prenom)).id}`;
}

// Carte de modification : un salarie fictif cree par une premiere validation, puis l'assistant propose de completer sa fiche.
async function carteModification(page) {
  const creation = await demandeAssistant(page, "Marc");
  const r = await page.request.post(`/api/confirmations/${creation.id}/valider`, {
    headers: { "X-Kikan-Request": "1" }, data: { empreinte: creation.empreinte },
  });
  if (r.status() !== 200) throw new Error(`validation de la creation : ${r.status()}`);
  const n = creation.numeroDemo;
  const modification = await demandeAssistant(page, "Marc", { email: `marc.fictif${n}@exemple.test` }, n);
  return `/confirmations/${modification.id}`;
}

async function listeAValider(page) {
  await demandeAssistant(page, "Hugo");
  await demandeAssistant(page, "Nina");
  return "/a-valider";
}

// Journal d'audit filtre sur les ecritures confirmees : garantit au moins une validation et un refus signale (badge Alerte).
async function journalConfirme(page) {
  const entetes = { "X-Kikan-Request": "1" };
  const validee = await demandeAssistant(page, "Paul");
  const r1 = await page.request.post(`/api/confirmations/${validee.id}/valider`, {
    headers: entetes, data: { empreinte: validee.empreinte },
  });
  if (r1.status() !== 200) throw new Error(`validation journal : ${r1.status()}`);
  const signalee = await demandeAssistant(page, "Claire");
  const r2 = await page.request.post(`/api/confirmations/${signalee.id}/refuser`, {
    headers: entetes, data: { signaler: true },
  });
  if (r2.status() !== 200) throw new Error(`signalement journal : ${r2.status()}`);
  return "/journal?confirmees=1";
}

async function journalRecus(page) {
  // Recus des demandes d'assistant (lot E3) : une demande validee et une demande encore en attente donnent des recus lisibles.
  // Prenoms propres a cette capture : le jeu de demonstration refuse les homonymes.
  const validee = await demandeAssistant(page, "Ulysse");
  const r = await page.request.post(`/api/confirmations/${validee.id}/valider`, {
    headers: { "X-Kikan-Request": "1" }, data: { empreinte: validee.empreinte },
  });
  if (r.status() !== 200) throw new Error(`validation du recu : ${r.status()}`);
  await demandeAssistant(page, "Zelie");
  return "/journal";
}

async function ouvrirFormulaireTicket(page) {
  await page.getByRole("button", { name: "Ouvrir un ticket…" }).click();
  await page.getByRole("dialog", { name: "Ouvrir un ticket" }).waitFor();
  await page.waitForTimeout(400);  // fin de l'animation d'ouverture de la feuille
}

// Support (lot 5) : feuille « Nouveau ticket » avec un salarie choisi (le materiel propose se limite au sien), et fiche d'un
// ticket du salarie du portail (session demandeur : GET /tickets ne renvoie que ses tickets).
async function feuilleTicketAvecSalarie(page) {
  await page.getByRole("button", { name: "Nouveau ticket…" }).click();
  const feuille = page.getByRole("dialog", { name: "Nouveau ticket" });
  await feuille.waitFor();
  // Salarie d'un ticket du jeu de demonstration qui porte sur du materiel : la liste proposee se limite au sien.
  const { items } = await apiGet(page.request, "/tickets");
  const avecMateriel = items.find((t) => t.user_id && t.materiel_modele);
  if (!avecMateriel) throw new Error("aucun ticket sur du materiel dans le jeu de demonstration");
  const salarie = feuille.getByRole("combobox", { name: /^Salarié/ });
  await salarie.fill(avecMateriel.user_nom);
  await feuille.getByRole("option").first().click();
  const materiel = feuille.getByRole("combobox", { name: /^Matériel concerné/ });
  await materiel.locator("option").nth(1).waitFor({ state: "attached" });
  await materiel.selectOption({ index: 1 });
  await page.waitForTimeout(400);  // fin de l'animation d'ouverture de la feuille
}

async function ticketDuPortail(page) {
  const { items } = await apiGet(page.request, "/tickets");
  if (!items?.length) throw new Error("aucun ticket pour le salarie du portail dans le jeu de demonstration");
  return `/mes-tickets/${items[0].id}`;
}

// Pilotage et administration (lot 5) : inspecteur d'un compte du jeu de demonstration (premiere ligne de la liste).
async function compteOuvert(page) {
  await page.getByRole("table", { name: "Comptes" }).getByRole("row").nth(1).click();
  await page.getByRole("button", { name: "Modifier…", exact: true }).waitFor();
}

// Renouvellement / echange : premier salarie actif detenant du materiel.
async function echangeSalarie(page) {
  const actifs = (await apiGet(page.request, "/users")).filter((u) => u.statut === "actif");
  for (const u of actifs) {
    if ((await apiGet(page.request, `/lifecycle/holdings/${u.id}`)).length > 0) return `/renouveler?user=${u.id}`;
  }
  throw new Error("aucun salarie actif avec du materiel dans le jeu de demonstration");
}

async function preparerEchange(page) {
  const recuperer = page.locator('section[aria-labelledby="titre-a-recuperer"] input[type="checkbox"]').first();
  await recuperer.waitFor();
  await recuperer.check();
  await page.locator('select[aria-label^="Devenir :"]').first().selectOption("stock");
  await page.locator('section[aria-labelledby="titre-a-remettre"] input[type="checkbox"]').first().check();
  await page.getByLabel("Motif du renouvellement (facultatif)").fill("fin de garantie");
}

async function signerALaSouris(page) {
  const zone = page.getByLabel("Zone de signature");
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

// Simulation d'import CSV de postes : rien n'est ecrit en base (mode simulation uniquement).
const CSV_POSTES_FICTIFS = "code;libelle;alias\n"
  + "SOUDEUR;Soudeur;Soudeur TIG\n"
  + "COMPTABLE;Comptable;Comptable general\n"
  + "AGENT-DE-SILO;Agent de silo;Operateur silo\n"
  + "chef equipe;Chef d'équipe;\n";

async function importPostesSimule(page) {
  const groupe = page.locator('.k-groupe:has(h3:text-is("Importer une liste de postes (CSV)"))');
  await groupe.locator('input[type="file"]').setInputFiles({
    name: "postes-fictifs.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(CSV_POSTES_FICTIFS, "utf8"),
  });
  await groupe.getByRole("button", { name: "Simuler" }).click();
  await groupe.getByRole("table", { name: "Résultat ligne par ligne" }).waitFor();
}

export const CAPTURES = [
  // Portail salarie (guide utilisateur, section 5.9), en theme sombre comme les captures d'origine
  { nom: "tickets-portail-demandeur", chemin: "/mes-tickets", session: "demandeur", theme: "dark", hauteur: 960 },
  { nom: "tickets-portail-nouveau", chemin: "/mes-tickets", session: "demandeur", theme: "dark", hauteur: 960, preparer: ouvrirFormulaireTicket },
  { nom: "tickets-portail-materiel", chemin: "/mon-materiel", session: "demandeur", theme: "dark", hauteur: 960 },
  // Guide utilisateur
  { nom: "guide-connexion", chemin: "/", sansSession: true, cadre: ".login-wrap .card" },
  { nom: "icone-connexion", chemin: "/", sansSession: true, cadre: ".login-wrap .card" },
  { nom: "interface-tableau-de-bord", chemin: "/", hauteur: 1296 },
  { nom: "guide-tableau-de-bord", chemin: "/", cadre: "contenu" },
  { nom: "guide-utilisateurs", chemin: "/utilisateurs", cadre: "contenu" },
  { nom: "guide-materiel", chemin: "/materiel", cadre: "contenu" },
  { nom: "guide-remises", chemin: "/remises", cadre: "contenu" },
  { nom: "guide-sorties", chemin: "/sorties", cadre: "contenu" },
  // Domaine Cycle de vie (lot 5) : remise dans une feuille, signature, parcours en frise, chartes
  {
    nom: "besoins-remise-solde", chemin: remiseAvecBesoins, hauteur: 1100,
    preparer: async (page) => {
      await page.getByRole("dialog", { name: "Nouvelle remise" }).waitFor();
      await page.waitForTimeout(400);  // fin de l'animation d'ouverture de la feuille
    },
  },
  { nom: "guide-signature", chemin: remiseNonSignee, cadre: "contenu", hauteur: 1400 },
  { nom: "interface-signature-tablette", chemin: remiseNonSignee, largeur: 1024, hauteur: 1366 },
  { nom: "interface-parcours-arrivee", chemin: async (page) => {
    const prevu = (await apiGet(page.request, "/users")).find((u) => u.statut === "prevu");
    if (!prevu) throw new Error("aucun salarie prevu dans le jeu de demonstration");
    return `/arrivee/${prevu.id}`;
  }, cadre: "contenu", hauteur: 1200 },
  { nom: "cycle-parcours-depart", chemin: departEnCours, cadre: "contenu", hauteur: 1200 },
  {
    nom: "cycle-parcours-depart-constat", chemin: departEnCours, hauteur: 1100,
    preparer: async (page) => {
      // Ouvre seulement la feuille : le contexte est ferme sans valider, rien n'est modifie.
      await page.getByRole("button", { name: "Constater une non-restitution…" }).click();
      await page.getByRole("dialog", { name: "Constater une non-restitution" }).waitFor();
      await page.waitForTimeout(400);
    },
  },
  { nom: "cycle-parcours-depart-mobile", chemin: departEnCours, largeur: 390, hauteur: 1400 },
  { nom: "cycle-sorties-sombre", chemin: "/sorties", theme: "dark", hauteur: 900 },
  { nom: "cycle-chartes", chemin: chartesAvecUneCharte, cadre: "contenu" },
  // Texte de la charte (lot P5-1) : aperçu d'une charte fictive, bloc « Texte de la charte » ouvert, thèmes clair et nuit.
  { nom: "cycle-chartes-texte", chemin: chartesAvecUneCharte, cadre: "contenu", hauteur: 1500, preparer: ouvrirTexteDeLaCharte },
  { nom: "cycle-chartes-texte-sombre", chemin: chartesAvecUneCharte, cadre: "contenu", theme: "dark", hauteur: 1500, preparer: ouvrirTexteDeLaCharte },
  { nom: "besoins-file-informatique", chemin: "/besoins", cadre: "contenu" },
  { nom: "tickets-liste", chemin: "/tickets", hauteur: 1296 },
  { nom: "tickets-detail-securite", chemin: ticketIncident, hauteur: 1650 },
  { nom: "tickets-correctif-appareils", chemin: ticketAppareils, hauteur: 1900 },
  { nom: "tickets-detail-campagne", chemin: ticketCampagne, hauteur: 1650 },
  { nom: "tickets-detail-campagne-sombre", chemin: ticketCampagne, theme: "dark", hauteur: 1650 },
  // Domaine Support et portail (lot 5) : creation dans une feuille, fiche en sombre, portail sur telephone
  { nom: "tickets-creation-materiel", chemin: "/tickets", hauteur: 1100, preparer: feuilleTicketAvecSalarie },
  { nom: "support-ticket-sombre", chemin: ticketIncident, theme: "dark", hauteur: 1650 },
  { nom: "support-portail-mobile", chemin: "/mes-tickets", session: "demandeur", largeur: 390, hauteur: 1100 },
  { nom: "support-portail-ticket", chemin: ticketDuPortail, session: "demandeur", hauteur: 1100 },
  { nom: "revue-anomalies", chemin: "/acces?vue=revues", cadre: "contenu" },
  // Domaine Personnes (lot 5) : fiche dans une feuille, inspecteur, revue des acces, catalogue des applications
  {
    nom: "fiche-salarie-poste", chemin: "/utilisateurs", hauteur: 1100,
    preparer: async (page) => {
      await page.getByRole("button", { name: "Ajouter un salarié…" }).click();
      await page.getByRole("dialog", { name: "Ajouter un salarié" }).waitFor();
      await page.waitForTimeout(400);  // fin de l'animation d'ouverture de la feuille
    },
  },
  {
    nom: "personnes-utilisateurs-inspecteur", chemin: "/utilisateurs", hauteur: 1100,
    preparer: async (page) => {
      await page.getByRole("table", { name: /Salariés, page affichée/ }).locator("tbody tr").first().click();
      await page.getByRole("button", { name: "Fermer le panneau" }).waitFor();
      await page.waitForTimeout(300);  // fin de l'animation d'ouverture du panneau
    },
  },
  {
    nom: "personnes-premiere-connexion", chemin: "/utilisateurs", hauteur: 1500, simuler: simulerPremiereConnexion,
    preparer: async (page) => {
      await page.getByRole("button", { name: /^Filtres/ }).click();
      await page.getByLabel("Première connexion à valider").check();
      await page.getByRole("table", { name: /Salariés, page affichée/ }).locator("tbody tr").first().click();
      await page.getByRole("button", { name: "Autoriser la première connexion…" }).waitFor();
      await page.waitForTimeout(300);  // fin de l'animation d'ouverture du panneau
    },
  },
  { nom: "personnes-utilisateurs-sombre", chemin: "/utilisateurs", theme: "dark", hauteur: 1100 },
  { nom: "personnes-utilisateurs-mobile", chemin: "/utilisateurs", largeur: 390, hauteur: 1200 },
  { nom: "personnes-entites", chemin: "/entites", cadre: "contenu" },
  { nom: "revue-periodique", chemin: "/acces?vue=revues", onglet: "Revues", cadre: "contenu" },
  {
    nom: "revue-campagne", chemin: "/acces?vue=revues", onglet: "Revues", cadre: "contenu", simuler: simulerRevueEnCours,
    preparer: async (page) => {
      await page.getByRole("button", { name: "Ouvrir", exact: true }).first().click();
      await page.getByRole("heading", { name: /Revue fictive/ }).waitFor();
    },
  },
  { nom: "acces-catalogue-periode-revue", chemin: "/acces", cadre: "contenu" },
  {
    nom: "acces-periode-revue-confirmation", chemin: "/acces",
    preparer: async (page) => {
      // Ouvre seulement la fenetre de confirmation : le contexte est ferme sans confirmer, rien n'est modifie.
      await page.getByRole("combobox", { name: /^Période de revue de / }).first().selectOption("3");
      await page.getByRole("button", { name: /^Appliquer la période de revue de / }).first().click();
      await page.getByRole("dialog", { name: /^Période de revue de / }).waitFor();
      await page.waitForTimeout(300);
    },
  },
  { nom: "previsions", chemin: "/materiel?vue=previsions", cadre: "contenu" },
  { nom: "renouvellements", chemin: "/materiel?vue=renouvellements", cadre: "contenu" },
  { nom: "statistiques-filtres", chemin: "/statistiques", cadre: "contenu" },
  { nom: "tickets-statistiques", chemin: "/statistiques", onglet: "Tickets", cadre: "contenu" },
  {
    // Lot F : la bascule montre le tableau, equivalent accessible complet de la courbe.
    nom: "tickets-statistiques-tableau", chemin: "/statistiques", onglet: "Tickets", cadre: "contenu",
    preparer: async (page) => {
      await page.getByRole("group", { name: "Affichage de l'évolution mensuelle" }).getByRole("button", { name: "Tableau" }).click();
      await page.getByRole("table", { name: "Évolution mensuelle des tickets" }).waitFor();
    },
  },
  {
    nom: "parametrage-postes", chemin: "/parametres?onglet=postes", cadre: "contenu",
    preparer: async (page) => {
      await page.getByLabel("Afficher les postes désactivés").check();  // le jeu de demonstration en compte un
    },
  },
  { nom: "couts-remplacement", chemin: "/parametres?onglet=couts", cadre: "contenu" },
  { nom: "a-propos", chemin: "/a-propos", cadre: "contenu" },
  { nom: "import-annulation", chemin: "/import", cadre: "contenu" },
  { nom: "import-edr", chemin: "/import?source=edr", cadre: "contenu" },
  { nom: "rgpd-purge", chemin: "/rgpd", hauteur: 1500 },
  { nom: "emails-reglages", chemin: "/parametres?onglet=mail", cadre: "contenu" },
  { nom: "icone-apparence", chemin: "/parametres?onglet=apparence", cadre: "contenu" },
  { nom: "parametrage-tickets", chemin: "/parametres?onglet=tickets", hauteur: 1400 },
  { nom: "parametrage-ad-ldap", chemin: "/parametres?onglet=auth", cadre: "contenu" },
  { nom: "parametrage-integrations", chemin: "/parametres?onglet=integrations", cadre: "contenu" },

  // README et documents techniques
  { nom: "interface-theme-sombre", chemin: "/", theme: "dark" },
  { nom: "interface-materiel-filtres", chemin: "/materiel?statut=stock", cadre: "contenu" },
  { nom: "interface-mobile", chemin: "/materiel", largeur: 390, hauteur: 844 },
  {
    nom: "interface-recherche-globale", chemin: "/",
    preparer: async (page) => {
      await page.keyboard.press("Control+k");
      await page.keyboard.type("Martin");
      await page.waitForTimeout(400);  // resultats de la recherche (requete differee a la frappe)
    },
  },
  // Socle de la charte « Clarte » (lot 4) : ecrans temoins
  { nom: "charte-mon-compte", chemin: "/compte", hauteur: 1100 },
  {
    nom: "charte-feuille", chemin: "/compte",
    preparer: async (page) => {
      await page.getByRole("button", { name: "Changer le mot de passe…" }).click();
      await page.getByRole("dialog", { name: "Changer le mot de passe" }).waitFor();
      await page.waitForTimeout(400);  // fin de l'animation d'ouverture de la feuille
    },
  },
  {
    nom: "charte-panneau-detail", chemin: "/", hauteur: 1296,
    preparer: async (page) => {
      await page.getByRole("table", { name: /Salariés en départ/ }).locator("tbody tr").first().click();
      await page.getByRole("button", { name: "Fermer le panneau" }).waitFor();
      await page.waitForTimeout(300);
    },
  },
  { nom: "charte-tableau-de-bord-sombre", chemin: "/", theme: "dark", hauteur: 1296 },
  // Domaine Parc (lot 5) : inspecteur d'un materiel, feuille d'ajout, report d'echeance, Materiel en sombre
  {
    nom: "parc-materiel-inspecteur", chemin: "/materiel", hauteur: 1100,
    preparer: async (page) => {
      await page.getByRole("table", { name: /Matériel, page affichée/ }).locator("tbody tr").first().click();
      await page.getByRole("button", { name: "Fermer le panneau" }).waitFor();
      await page.waitForTimeout(300);  // fin de l'animation d'ouverture du panneau
    },
  },
  {
    nom: "parc-materiel-feuille", chemin: "/materiel", hauteur: 1000,
    preparer: async (page) => {
      await page.getByRole("button", { name: "Ajouter du matériel…" }).click();
      await page.getByRole("dialog", { name: "Ajouter du matériel" }).waitFor();
      await page.keyboard.press("Tab");  // quitte le champ Type : ferme sa liste de suggestions
      await page.waitForTimeout(400);
    },
  },
  {
    nom: "parc-renouvellements-report", chemin: "/materiel?vue=renouvellements", hauteur: 1000,
    preparer: async (page) => {
      await page.getByRole("button", { name: "12 mois" }).click();
      await page.getByRole("button", { name: "Reporter…" }).first().click();
      await page.getByRole("dialog", { name: /Reporter l'échéance/ }).waitFor();
      await page.waitForTimeout(400);
    },
  },
  { nom: "parc-materiel-sombre", chemin: "/materiel", theme: "dark", hauteur: 1100 },
  // Confirmation prouvee (lot 0c-2)
  { nom: "confirmation-carte", chemin: carteEnAttente, cadre: "contenu" },
  {
    nom: "confirmation-recu", chemin: carteEnAttente, cadre: "contenu",
    preparer: async (page) => {
      await page.getByRole("button", { name: "Valider et créer le salarié" }).click();
      await page.locator("section.carte-kikan[data-statut=validee]").waitFor();
      const fermer = page.getByRole("button", { name: "Fermer la notification" });
      while (await fermer.count()) await fermer.first().click();
    },
  },
  { nom: "confirmation-modification", chemin: carteModification, cadre: "contenu" },
  {
    nom: "confirmation-refus", chemin: (page) => carteEnAttente(page, "Solene"),
    preparer: async (page) => {
      await page.getByRole("button", { name: "Refuser" }).click();
      const fenetre = page.getByRole("alertdialog", { name: "Refuser cette demande ?" });
      await fenetre.waitFor();
      await fenetre.getByLabel("Je n'ai pas demandé cette action").check();
      await page.waitForTimeout(300);  // fin de l'animation d'ouverture du dialogue
    },
  },
  { nom: "confirmation-a-valider", chemin: listeAValider, cadre: "contenu" },
  // Confier la conversation a un assistant (#486) : reponses simulees, le code montre est fictif (aucun vrai code n'est genere)
  { nom: "delegation-assistant-aucune", chemin: "/a-valider", cadre: "contenu", simuler: simulerDelegationAucune },
  { nom: "delegation-assistant-choix", chemin: "/a-valider", cadre: "contenu", simuler: simulerDelegationAucune, preparer: delegationChoix },
  { nom: "delegation-assistant-code", chemin: "/a-valider", cadre: "contenu", simuler: simulerDelegationAucune, preparer: delegationCode },
  { nom: "delegation-assistant-active", chemin: "/a-valider", cadre: "contenu", simuler: simulerDelegationActive },
  { nom: "delegation-assistant-proche", chemin: "/a-valider", cadre: "contenu", simuler: simulerDelegationProche },
  { nom: "delegation-assistant-terminee", chemin: "/a-valider", cadre: "contenu", simuler: simulerDelegationActive, preparer: delegationTerminee },
  { nom: "delegation-assistant-coupee", chemin: "/a-valider", cadre: "contenu", simuler: simulerDelegationActive, preparer: delegationCoupee },
  { nom: "delegation-assistant-aucun-assistant", chemin: "/a-valider", cadre: "contenu", simuler: simulerDelegationAucunAssistant },
  { nom: "delegation-assistant-code-sombre", chemin: "/a-valider", cadre: "contenu", theme: "dark", simuler: simulerDelegationAucune, preparer: delegationCode },
  { nom: "delegation-assistant-active-sombre", chemin: "/a-valider", cadre: "contenu", theme: "dark", simuler: simulerDelegationActive },
  {
    nom: "confirmation-menu-a-valider",
    chemin: async (page) => { await listeAValider(page); return "/"; },
    cadre: "aside.k-laterale",
    preparer: async (page) => {
      await page.getByRole("navigation", { name: "Navigation principale" })
        .getByRole("link", { name: /À valider/ }).locator(".k-nb-menu.alerte").waitFor();
    },
  },
  {
    nom: "confirmation-journal", chemin: journalConfirme, cadre: "contenu",
    preparer: async (page) => {
      const tableau = page.getByRole("table", { name: "Journal d'audit, page affichée" });
      await tableau.getByText("confirmation_validee").first().waitFor();
      await tableau.getByText("confirmation_signalee").first().waitFor();
    },
  },
  {
    nom: "recus-assistant", chemin: journalRecus, cadre: "contenu",
    preparer: async (page) => {
      const tableau = page.getByRole("table", { name: "Reçus des demandes d'assistant, page affichée" });
      await tableau.getByText("Demande confirmée").first().waitFor();
      await page.getByRole("button", { name: "Vérifier la chaîne" }).click();
      await page.locator(".k-recu-chaine").getByText("Chaîne vérifiée").waitFor();
    },
  },
  {
    nom: "parametrage-jeton-assistant", chemin: "/parametres?onglet=integrations", hauteur: 1180,
    preparer: async (page) => {
      await page.getByRole("button", { name: "Nouveau jeton…" }).click();
      const feuille = page.getByRole("dialog", { name: "Nouveau jeton" });
      await feuille.waitFor();
      await feuille.getByLabel("Nom du jeton").fill("Assistant parc - atelier");
      await feuille.getByLabel("Système d'origine (identifiant court)").fill("ia-locale");
      await feuille.getByRole("button", { name: "Suivant" }).click();
      await feuille.getByLabel("Toute l'organisation").check();
      await feuille.getByRole("button", { name: "Suivant" }).click();
      await feuille.getByRole("heading", { name: "3. Que peut-il faire ?" }).waitFor();
      await page.waitForTimeout(300);  // fin de l'animation d'ouverture de la feuille
    },
  },
  {
    nom: "parametrage-jetons-existants",
    chemin: garantirJetonVisible,
    largeur: 1920,
    style: "main.main { max-width: none !important; }",
    cadre: ".k-groupe:has(h3:text-is(\"Jetons existants\"))",
    preparer: async (page) => {
      await page.getByRole("row", { name: /Assistant RH fictif/ }).first().waitFor();
      if (await page.locator(".k-carte-secret, .k-secret-affiche").count()) throw new Error("un secret de jeton est affiche a l'ecran");
    },
  },
  {
    nom: "parametrage-jeton-revocation",
    chemin: garantirJetonVisible,
    largeur: 1760,
    style: "main.main { max-width: none !important; }",
    preparer: async (page) => {
      const ligne = page.getByRole("row", { name: /Assistant RH fictif/ }).first();
      await ligne.waitFor();
      if (await page.locator(".k-carte-secret, .k-secret-affiche").count()) throw new Error("un secret de jeton est affiche a l'ecran");
      await ligne.getByRole("button", { name: /Révoquer le jeton Assistant RH fictif/ }).click();
      await page.getByRole("alertdialog", { name: /Révoquer le jeton/ }).waitFor();
      await page.locator(".k-defile").evaluate((el) => el.scrollTo(0, 0));
      await page.waitForTimeout(300);  // fin de l'animation d'ouverture du dialogue
    },
  },
  {
    nom: "parametrage-jeton-restreindre",
    chemin: garantirJetonVisible,
    largeur: 1920,
    style: "main.main { max-width: none !important; }",
    preparer: async (page) => {
      const ligne = page.getByRole("row", { name: /Assistant RH fictif/ }).first();
      await ligne.waitFor();
      if (await page.locator(".k-carte-secret, .k-secret-affiche").count()) throw new Error("un secret de jeton est affiche a l'ecran");
      await ligne.getByRole("button", { name: "Restreindre…" }).click();
      const fenetre = page.getByRole("dialog", { name: /Restreindre l'accès réseau du jeton/ });
      await fenetre.waitFor();
      await fenetre.getByRole("radio", { name: /^En local/ }).check();
      await fenetre.getByLabel("Adresses autorisées").fill("192.0.2.10, 192.0.2.0/28");
      await page.locator(".k-defile").evaluate((el) => el.scrollTo(0, 0));
      await page.waitForTimeout(300);  // fin de l'animation d'ouverture du dialogue
    },
  },
  { nom: "comptes-liste-perimetres", chemin: "/comptes", cadre: "contenu" },
  { nom: "sauvegarde-etat", chemin: "/stockage?vue=sauvegarde", cadre: "contenu" },
  // Domaine Pilotage et administration (lot 5) : inspecteur d'un compte, statistiques en sombre, journal sur telephone
  { nom: "pilotage-comptes-inspecteur", chemin: "/comptes", cadre: "contenu", preparer: compteOuvert },
  { nom: "pilotage-statistiques-sombre", chemin: "/statistiques", theme: "dark", hauteur: 1400 },
  { nom: "pilotage-journal-mobile", chemin: "/journal", largeur: 390, hauteur: 1100 },

  // Issue #165 : automatisation des 29 captures restantes de la documentation
  {
    nom: "api-jetons",
    chemin: "/parametres?onglet=integrations",
    theme: "dark",
    hauteur: 1220,
    preparer: async (page) => {
      await page.getByRole("button", { name: "Nouveau jeton…" }).click();
      const feuille = page.getByRole("dialog", { name: "Nouveau jeton" });
      await feuille.waitFor();
      await feuille.getByLabel("Nom du jeton").fill("Inventaire GLPI");
      await feuille.getByLabel("Système d'origine (identifiant court)").fill("glpi");
      await feuille.getByRole("button", { name: "Suivant" }).click();
      await feuille.getByLabel("Exemple Nord").check();
      await feuille.getByLabel("Exemple Ouest").check();
      await feuille.getByRole("button", { name: "Suivant" }).click();
      await feuille.getByRole("button", { name: "Suivant" }).click();
      await feuille.getByLabel("Adresses autorisées (CIDR, obligatoire)").fill("192.0.2.10");
      await feuille.getByRole("button", { name: "Suivant" }).click();
      await feuille.getByRole("button", { name: "Vérifier" }).click();
      await feuille.getByRole("button", { name: /Simuler une action permise/ }).click();
      await feuille.getByRole("region", { name: "Résultat de la simulation" }).waitFor();
      await page.waitForTimeout(300);
    },
  },
  {
    nom: "besoins-gammes",
    chemin: "/parametres?onglet=categories-besoin",
    cadre: ".k-groupe:has(h3:text-is(\"Gammes proposées aux RH\"))",
    preparer: async (page) => {
      const champs = page.locator('input[aria-label^="Gammes pour "]');
      await champs.first().waitFor();
      const nb = await champs.count();
      for (let i = 0; i < nb; i += 1) {
        const ch = champs.nth(i);
        if (await ch.inputValue()) continue;
        const label = await ch.getAttribute("aria-label");
        if (/PC portable/i.test(label || "")) await ch.fill("Standard, Haut de gamme");
        else if (/Apple/i.test(label || "")) await ch.fill("Normal, Pro, XL");
      }
    },
  },
  { nom: "besoins-rh", chemin: cheminEtSimulationBesoinsRh, cadre: "contenu", hauteur: 1100 },
  {
    nom: "besoins-saisie-rh",
    simuler: simulerRhGlobal,
    chemin: "/utilisateurs",
    hauteur: 1200,
    preparer: async (page) => {
      await page.getByRole("button", { name: "Ajouter un salarié…" }).click();
      const feuille = page.getByRole("dialog", { name: "Ajouter un salarié" });
      await feuille.waitFor();
      await feuille.getByLabel("Nom", { exact: true }).fill("Martin");
      await feuille.getByLabel("Prénom", { exact: true }).fill("Julie");
      const besoins = feuille.locator("fieldset.k-groupe-cases");
      const cases = besoins.locator('input[type="checkbox"]');
      const n = await cases.count();
      if (n >= 1) {
        await cases.nth(0).check();
        const s0 = besoins.locator("select").first();
        if (await s0.count()) await s0.selectOption({ index: 1 });
      }
      if (n >= 4) {
        await cases.nth(n - 1).check();
        const s1 = besoins.locator("select").last();
        if (await s1.count()) await s1.selectOption({ index: 1 });
      }
      await besoins.scrollIntoViewIfNeeded();
      await page.waitForTimeout(400);
    },
  },
  { nom: "besoins-tableau-de-bord", chemin: "/", cadre: "ul.k-attention" },
  { nom: "compte-sans-perimetre", simuler: simulerSansPerimetre, chemin: "/utilisateurs", hauteur: 900 },
  {
    nom: "comptes-perimetre-creation",
    chemin: "/comptes",
    hauteur: 1100,
    preparer: async (page) => {
      await page.getByRole("button", { name: "Nouveau compte…" }).click();
      const feuille = page.getByRole("dialog", { name: "Nouveau compte" });
      await feuille.waitFor();
      await feuille.getByLabel("Identifiant").fill("claire.bernard");
      await feuille.getByLabel("Nom de la personne").fill("Claire Bernard");
      await feuille.getByLabel("E-mail").fill("claire.bernard@exemple.test");
      await feuille.getByLabel("Exemple Ouest").check();
      await feuille.getByLabel("Exemple Services").check();
      await page.waitForTimeout(400);
    },
  },
  {
    nom: "demande-poste",
    simuler: simulerRhGlobal,
    chemin: "/utilisateurs",
    hauteur: 900,
    preparer: async (page) => {
      await page.getByRole("button", { name: "Ajouter un salarié…" }).click();
      const feuille = page.getByRole("dialog", { name: "Ajouter un salarié" });
      await feuille.waitFor();
      await feuille.getByRole("button", { name: "Demander un nouveau poste" }).click();
      const fenetre = page.locator("dialog.confirm[open]");
      await fenetre.waitFor();
      await fenetre.getByLabel("Libellé proposé").fill("Chauffeur poids lourd");
      await fenetre.getByLabel(/Motif/).fill("Nouveau site de stockage, recrutements prévus");
      await page.waitForTimeout(300);
    },
  },
  { nom: "echange-preparation", chemin: echangeSalarie, cadre: "contenu", hauteur: 1200, preparer: preparerEchange },
  {
    nom: "echange-signature",
    chemin: echangeSalarie,
    cadre: "contenu",
    hauteur: 1150,
    preparer: async (page) => {
      await preparerEchange(page);
      await page.getByRole("button", { name: "Continuer vers la signature" }).click();
      await page.getByLabel("Zone de signature").waitFor();
      await page.getByRole("checkbox", { name: /Je reconnais avoir reçu le matériel remis/ }).check();
      await signerALaSouris(page);
    },
  },
  {
    nom: "emails-apercu",
    simuler: simulerMailApercu,
    chemin: "/parametres?onglet=mail",
    hauteur: 1500,
    cadre: ".k-groupe:has(h3:text-is(\"Aperçu des envois\"))",
    preparer: async (page) => {
      await page.getByRole("button", { name: "Voir ce qui serait envoyé" }).click();
      await page.getByRole("heading", { name: "Aperçu des envois" }).waitFor();
    },
  },
  {
    nom: "glpi-reglages",
    simuler: simulerGlpiCapture,
    chemin: "/parametres?onglet=integrations",
    hauteur: 1500,
    cadre: ".k-groupe:has(h3:text-is(\"GLPI\"))",
  },
  {
    nom: "glpi-import",
    simuler: simulerGlpiCapture,
    chemin: "/parametres?onglet=integrations",
    largeur: 1760,
    hauteur: 1900,
    style: "main.main { max-width: none !important; }",
    cadre: ".k-groupe:has(h3:text-is(\"Importer depuis GLPI\"))",
    preparer: async (page) => {
      await page.getByRole("button", { name: "Lire GLPI" }).click();
      await page.getByRole("table", { name: "Matériel GLPI proposé à l'import" }).waitFor();
    },
  },
  {
    nom: "glpi-export",
    simuler: simulerGlpiCapture,
    chemin: "/parametres?onglet=integrations",
    hauteur: 1400,
    cadre: ".k-groupe:has(h3:text-is(\"Exporter vers GLPI\"))",
    preparer: async (page) => {
      await page.getByRole("button", { name: "Préparer l'export" }).click();
      await page.getByRole("table", { name: "Salariés proposés à l'export vers GLPI" }).waitFor();
    },
  },
  {
    nom: "interface-confirmation",
    chemin: "/utilisateurs",
    hauteur: 900,
    cadre: "dialog.confirm[open]",
    preparer: async (page) => {
      await page.getByRole("button", { name: "Ajouter un salarié…" }).click();
      const feuille = page.getByRole("dialog", { name: "Ajouter un salarié" });
      await feuille.waitFor();
      await feuille.getByLabel("Nom", { exact: true }).fill("Martin");
      await feuille.getByLabel("Prénom", { exact: true }).fill("Camille");
      await feuille.getByRole("button", { name: "Ajouter", exact: true }).click();
      await page.getByRole("dialog", { name: "Un salarié du même nom existe déjà" }).waitFor();
      await page.waitForTimeout(300);
    },
  },
  {
    nom: "interface-notification-erreur",
    chemin: "/materiel?asset=999999",
    cadre: ".toast.err",
    preparer: async (page) => {
      await page.locator(".toast.err").waitFor();
      await page.waitForTimeout(200);
    },
  },
  {
    nom: "notification-demande-poste",
    simuler: simulerNotificationDemandePoste,
    chemin: "/",
    hauteur: 900,
    preparer: async (page) => {
      await page.locator(".toast.info").waitFor();
      await page.waitForTimeout(200);
    },
  },
  {
    nom: "parametrage-etat-scellement",
    simuler: simulerEtatScellement,
    chemin: "/parametres?onglet=etat",
    cadre: "contenu",
    hauteur: 1100,
  },
  {
    nom: "parametrage-postes-changement-code",
    chemin: "/parametres?onglet=postes",
    hauteur: 900,
    preparer: async (page) => {
      await page.getByRole("button", { name: /^Changer le code du poste / }).first().click();
      const feuille = page.getByRole("dialog", { name: /^Changer le code du poste / });
      await feuille.waitFor();
      await feuille.getByLabel("Nouveau code").fill("SILO");
      await feuille.getByRole("button", { name: "Changer le code…" }).click();
      await page.getByRole("alertdialog", { name: /^Changer le code du poste / }).waitFor();
      await page.waitForTimeout(300);
    },
  },
  {
    nom: "parametrage-postes-demandes",
    simuler: simulerPostesDemandes,
    chemin: "/parametres?onglet=postes",
    largeur: 1760,
    hauteur: 1000,
    style: "main.main { max-width: none !important; }",
    preparer: async (page) => {
      await page.getByRole("table", { name: "Demandes d'ajout en attente" }).waitFor();
      await page.getByRole("heading", { name: /^Demandes d'ajout/ }).scrollIntoViewIfNeeded();
      await page.getByRole("button", { name: "Accepter la demande Chauffeur poids lourd" }).click();
      const feuille = page.getByRole("dialog", { name: /Accepter la demande/ });
      await feuille.waitFor();
      await feuille.getByLabel("Alias (séparés par des virgules)").fill("Conducteur PL");
      await page.waitForTimeout(400);
    },
  },
  {
    nom: "parametrage-postes-import",
    chemin: "/parametres?onglet=postes",
    hauteur: 1300,
    cadre: ".k-groupe:has(h3:text-is(\"Importer une liste de postes (CSV)\"))",
    preparer: importPostesSimule,
  },
  {
    nom: "parametrage-postes-vide",
    simuler: simulerPostesVides,
    chemin: "/parametres?onglet=postes",
    cadre: ".k-groupe:has(h3:text-is(\"Référentiel des postes\"))",
  },
  {
    nom: "parametrage-revue-acces",
    simuler: simulerRevueAccesParametres,
    chemin: "/parametres?onglet=revue-acces",
    cadre: "contenu",
    hauteur: 1100,
  },
  {
    nom: "parametrage-revue-acces-confirmation",
    simuler: simulerRevueAccesParametres,
    chemin: "/parametres?onglet=revue-acces",
    hauteur: 1000,
    preparer: async (page) => {
      await page.getByRole("radio", { name: /^3 mois/ }).check();
      await page.getByRole("button", { name: "Enregistrer…" }).click();
      const fenetre = page.getByRole("dialog", { name: /Raccourcir la période de revue/ });
      await fenetre.waitFor();
      await fenetre.getByLabel(/Référence de la décision SMSI/).fill("PSSI v4, section 5.18");
      await page.waitForTimeout(300);
    },
  },
  {
    nom: "revue-echeances-applications",
    simuler: simulerRevueEcheancesApps,
    chemin: "/acces?vue=revues",
    onglet: "Revues",
    cadre: "contenu",
    hauteur: 1200,
  },
  { nom: "rh-perimetre-limite", simuler: simulerRhLimite, chemin: "/utilisateurs", hauteur: 1000 },
  { nom: "sauvegarde-alerte", simuler: simulerBackupAlerte, chemin: "/", cadre: "contenu", hauteur: 1100 },
  {
    nom: "stockage-docuware",
    simuler: simulerStockage("docuware"),
    chemin: "/stockage",
    cadre: "contenu",
    hauteur: 1200,
    preparer: async (page) => {
      await page.getByRole("button", { name: "Tester la connexion", exact: true }).click();
      await page.locator('[role="status"]').first().waitFor();
    },
  },
  {
    nom: "stockage-sharepoint",
    simuler: simulerStockage("sharepoint"),
    chemin: "/stockage",
    cadre: "contenu",
    hauteur: 1200,
    preparer: async (page) => {
      await page.getByRole("button", { name: "Tester la connexion", exact: true }).click();
      await page.locator('[role="status"]').first().waitFor();
    },
  },
  // Avertissement avant la fin de session (lot P5-e) : boite modale a 2 minutes de la fin, clair puis Nuit
  ...["light", "dark"].map((theme) => ({
    nom: theme === "dark" ? "session-fin-avertissement-nuit" : "session-fin-avertissement", chemin: "/", theme, hauteur: 700,
    simuler: simulerFinDeSession,
    preparer: async (page) => {
      await page.getByRole("alertdialog", { name: "Votre session va se terminer" }).waitFor();
    },
  })),
  // Evenements sortants (lot P16b) : les quatre etats de l'envoi, en lecture seule (reponses simulees fictives)
  { nom: "webhooks-etat-normal", chemin: "/parametres?onglet=evenements-sortants", cadre: "contenu", hauteur: 1100, simuler: simulerWebhooks("normal") },
  { nom: "webhooks-etat-en-echec", chemin: "/parametres?onglet=evenements-sortants", cadre: "contenu", hauteur: 1100, simuler: simulerWebhooks("en_echec") },
  { nom: "webhooks-etat-desactive", chemin: "/parametres?onglet=evenements-sortants", cadre: "contenu", hauteur: 1100, simuler: simulerWebhooks("desactive") },
  { nom: "webhooks-configuration-refusee", chemin: "/parametres?onglet=evenements-sortants", cadre: "contenu", hauteur: 1100, simuler: simulerWebhooks("configuration_refusee") },
  // Marqueur de suspicion de securite : en dernier, car il ajoute des tickets au jeu de demonstration
  ...["light", "dark"].flatMap((theme) => {
    const sombre = theme === "dark" ? "-sombre" : "";
    return [
      { nom: `suspicion-liste${sombre}`, chemin: listeSuspecte, theme, hauteur: 1400 },
      { nom: `suspicion-fiche${sombre}`, chemin: ficheSuspecte("anna"), theme, hauteur: 1100 },
      { nom: `suspicion-ecartee${sombre}`, chemin: ficheSuspecte("marc"), theme, hauteur: 1100 },
    ];
  }),
  { nom: "suspicion-confirmation", chemin: ficheSuspecte("lucas"), hauteur: 1100, preparer: ouvrirConfirmationSuspicion },
  // Filtre « Suspicion » : « Active » ne garde que le hameconnage et le vol ; avec Incident ou Sans suite, la liste est toujours vide et le dit
  { nom: "suspicion-filtre", chemin: listeSuspecte, hauteur: 1000, preparer: filtrerSuspicion("active") },
  { nom: "suspicion-filtre-vide", chemin: listeSuspecte, hauteur: 1000, preparer: filtrerSuspicion("active", "incident") },
  // Correctifs de securite : avis fictif, aucun appel au CERT-FR.
  { nom: "tickets-correctif-apercu", chemin: "/vulnerabilites", simuler: simulerApercuCertFr, preparer: feuilleImportAvis, hauteur: 1100 },
  { nom: "tickets-correctif-avis", chemin: ticketCorrectif, simuler: simulerAvisImporte, cadre: "contenu", hauteur: 1400 },
  { nom: "tickets-avis-a-valider", chemin: "/vulnerabilites", simuler: simulerVeille, hauteur: 1000 },
  // Changements EDR et encart Vu par l'EDR (PR 3, PR 4 et PR 5/10) : donnees fictives ZZ-TEST-* / DEMO-*.
  { nom: "edr-changements-a-valider", chemin: "/materiel?vue=changements-edr", simuler: simulerChangementsEdrFiches, cadre: "contenu", hauteur: 1400 },
  {
    nom: "edr-changements-confirm-marque",
    chemin: "/materiel?vue=changements-edr",
    simuler: simulerChangementsEdrBilanConflit,
    hauteur: 900,
    preparer: async (page) => {
      await page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-PC-001" }).check();
      await page.getByLabel("Type pour la sélection").selectOption({ index: 1 });
      await page.getByLabel("Entité").selectOption({ label: "ZZ-TEST-Entité A" });
      await page.getByRole("button", { name: "Accepter la sélection..." }).click();
      const dlg = page.getByRole("dialog");
      await dlg.waitFor();
      await dlg.getByRole("checkbox", { name: /Compléter marque et modèle/ }).check();
    },
  },
  {
    nom: "edr-changements-bilan-conflit",
    chemin: "/materiel?vue=changements-edr",
    simuler: simulerChangementsEdrBilanConflit,
    cadre: "contenu",
    hauteur: 900,
    preparer: async (page) => {
      await page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-PC-001" }).check();
      await page.getByRole("checkbox", { name: "Sélectionner ZZ-TEST-SRV-001" }).check();
      await page.getByLabel("Type pour la sélection").selectOption({ index: 1 });
      await page.getByLabel("Entité").selectOption({ label: "ZZ-TEST-Entité A" });
      await page.getByRole("button", { name: "Accepter la sélection..." }).click();
      await page.getByRole("button", { name: "Créer les fiches" }).click();
      await page.getByRole("table", { name: "Bilan de l'import" }).waitFor();
      await page.getByRole("button", { name: "À valider (7)" }).waitFor();
    },
  },
  {
    nom: "edr-vu-par-edr",
    chemin: "/materiel",
    simuler: simulerVuParEdrPcDemo,
    cadre: "contenu",
    hauteur: 1000,
    preparer: async (page) => {
      await page.getByRole("row").filter({ hasText: "DEMO-PC-0400" }).first().click();
      await page.getByRole("heading", { name: "Vu par l'EDR" }).waitFor();
    },
  },
];
