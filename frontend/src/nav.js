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

import { t } from "./i18n.js";

// Structure de navigation unique : la barre laterale et le fil d'Ariane s'y appuient. La palette Ctrl K recoit ses pages et
// actions du serveur (backend/app/palette_registre.py), aligne sur SECTIONS par un test de contrat (pytest).
// roles : seuls ces roles voient l'entree ; sauf : ces roles ne la voient pas ; badge : cle d'un compteur (NavPrincipale).
const IT = ["informatique"];

export const ACCUEIL = { to: "/", get label() { return t("cadre.nav.accueil"); } };

// Confirmations proposees par un assistant (lot 0c-2) : entree en tete, seulement si le compte a une demande en attente ou
// une delegation active (voir aValiderVisible dans confirmations.js).
export const A_VALIDER = { to: "/a-valider", get label() { return t("cadre.nav.a_valider"); } };

// 5 espaces (refonte Nuit, lot B1) : Aujourd'hui (ACCUEIL) + Parc, Personnes, Support (direct), Administration.
// Aucune page supprimee ni URL perdue : les pages jumelles fusionnent en vues d'une meme destination (lots B2 a B5 ;
// lot B2 : Matériel, Renouvellements et Prévisions ; lot B4 : Accès applicatifs et Revue des accès ; lot B3 :
// Rapports et Statistiques ; lot B5 : Stockage et Sauvegarde). `vues` liste les chemins jumeaux qui ouvrent la meme destination (rediriges vers la vue) ;
// ROLES_VUES donne les droits propres d'une vue (sinon la vue herite de la destination).
export const SECTIONS = [
  { id: "parc", label: "Parc", items: [
    { to: "/materiel", label: "Matériel", vues: ["/renouvellements", "/previsions", "/changements-edr"], badge: "retard", alerte: true },
    { to: "/machines-virtuelles", label: "Machines virtuelles", roles: IT },
    { to: "/besoins", label: "Besoins", badge: "besoins" },
    { to: "/remises", label: "Remises" },
    { to: "/statistiques", label: "Rapports et statistiques", vues: ["/rapports"] },
  ] },
  { id: "personnes", label: "Personnes", items: [
    { to: "/utilisateurs", label: "Salariés", badge: "arrivees" },
    { to: "/entites", label: "Entités" },
    { to: "/acces", label: "Accès et revues", vues: ["/revues"], badge: "anomalies", alerte: true },
    { to: "/sorties", label: "Départs", badge: "departs" },
    { to: "/chartes", label: "Chartes" },
  ] },
  { id: "support", label: "Support", direct: true, items: [
    { to: "/tickets", label: "Tickets", roles: IT, badge: "tickets" },
  ] },
  { id: "cyber", label: "Cybersécurité", items: [
    { to: "/vulnerabilites", label: "Vulnérabilités", roles: IT, badge: "avis_a_valider", alerte: true },
    { to: "/fuites-fournisseurs", label: "Fuites fournisseurs", roles: IT, badge: "fuites_a_valider", alerte: true },
    { to: "/correctifs", label: "Correctifs", roles: IT },
  ] },
  { id: "admin", label: "Administration", replie: true, items: [
    { to: "/parametres", label: "Paramétrage", roles: IT },
    { to: "/comptes", label: "Comptes", roles: IT },
    { to: "/rgpd", label: "RGPD", roles: IT },
    { to: "/import", label: "Import", roles: IT },
    { to: "/journal", label: "Journal d'audit", roles: IT },
    { to: "/stockage", label: "Stockage et sauvegarde", vues: ["/sauvegarde"], roles: IT },
  ] },
];

export const visible = (item, role) =>
  (!item.roles || item.roles.includes(role)) && !(item.sauf && item.sauf.includes(role));

// Droits propres d'un chemin jumeau (`vues`) : une vue peut etre plus restreinte que sa destination
// (ex : /renouvellements reste reserve a l'informatique ; la fiche /renouveler en herite).
export const ROLES_VUES = { "/renouvellements": IT, "/changements-edr": IT };

// Agrege les compteurs des entrees visibles d'un espace (affiche sur l'espace quand il est replie).
// Ne somme que les valeurs numeriques positives effectivement recues du serveur (aucune invention pour les cles absentes).
export function badgeSection(items, compteurs) {
  if (!Array.isArray(items) || !compteurs || typeof compteurs !== "object") return null;
  let total = 0;
  let alerte = false;
  for (const item of items) {
    if (!item.badge) continue;
    const n = compteurs[item.badge];
    if (typeof n === "number" && Number.isFinite(n) && n > 0) {
      total += Math.trunc(n);
      if (item.alerte) alerte = true;
    }
  }
  return total > 0 ? { total, alerte } : null;
}

// Section d'une page (pour ouvrir la bonne section et construire le fil d'Ariane). Les chemins jumeaux (`vues`)
// ouvrent la meme destination : une page fusionnee en vues redirige, mais garde ses droits et son fil d'Ariane.
export function sectionDe(pathname) {
  for (const s of SECTIONS) {
    const it = s.items.find((i) =>
      [i.to, ...(i.vues || [])].some((p) => pathname === p || pathname.startsWith(p + "/")));
    if (it) return { section: s, item: it };
  }
  return null;
}

// Les fiches héritent des droits de leur entrée de menu ; une vue jumeau porte ses droits propres quand elle en declare.
export function routeVisible(path, role) {
  const parent = path === "/renouveler" ? "/renouvellements" : path;
  const vue = Object.entries(ROLES_VUES).find(([p]) => parent === p || parent.startsWith(p + "/"));
  if (vue) return vue[1].includes(role);
  const entree = sectionDe(parent);
  return !entree || visible(entree.item, role);
}

const CLES_ENTREES = {
  "/materiel": "cadre.nav.item.materiel",
  "/besoins": "cadre.nav.item.besoins",
  "/machines-virtuelles": "cadre.nav.item.vm",
  "/remises": "cadre.nav.item.remises",
  "/statistiques": "cadre.nav.item.statistiques",
  "/utilisateurs": "cadre.nav.item.utilisateurs",
  "/entites": "cadre.nav.item.entites",
  "/acces": "cadre.nav.item.acces",
  "/sorties": "cadre.nav.item.sorties",
  "/chartes": "cadre.nav.item.chartes",
  "/tickets": "cadre.nav.item.tickets",
  "/vulnerabilites": "cadre.nav.item.vulnerabilites",
  "/fuites-fournisseurs": "cadre.nav.item.fuites_fournisseurs",
  "/correctifs": "cadre.nav.item.correctifs",
  "/parametres": "cadre.nav.item.parametres",
  "/comptes": "cadre.nav.item.comptes",
  "/rgpd": "cadre.nav.item.rgpd",
  "/import": "cadre.nav.item.import",
  "/journal": "cadre.nav.item.journal",
  "/stockage": "cadre.nav.item.stockage",
};

export const libelleSection = (s) => t(`cadre.nav.section.${s.id}`);
export const libelleEntree = (item) => (CLES_ENTREES[item.to] ? t(CLES_ENTREES[item.to]) : item.label);

// Pages hors menu : chemin, puis fil d'Ariane (to absent = page courante ou section sans page).
const AUTRES = [
  ["/signer", [{ cle: "cadre.nav.section.parc" }, { cle: "cadre.nav.item.remises", to: "/remises" }, { cle: "cadre.nav.signature" }]],
  ["/renouveler", [{ cle: "cadre.nav.section.parc" }, { cle: "cadre.nav.item.materiel", to: "/materiel" }, { cle: "cadre.nav.renouveler" }]],
  ["/arrivee", [{ cle: "cadre.nav.section.personnes" }, { cle: "cadre.nav.item.utilisateurs", to: "/utilisateurs" }, { cle: "cadre.nav.parcours_arrivee" }]],
  ["/depart", [{ cle: "cadre.nav.section.personnes" }, { cle: "cadre.nav.item.sorties", to: "/sorties" }, { cle: "cadre.nav.parcours_depart" }]],
  ["/a-valider", [{ cle: "cadre.nav.a_valider" }]],
  ["/confirmations", [{ cle: "cadre.nav.a_valider", to: "/a-valider" }, { cle: "cadre.nav.confirmation" }]],
  ["/compte", [{ cle: "cadre.nav.mon_compte" }]],
  ["/a-propos", [{ cle: "cadre.app.a_propos" }]],
];

export function fil(pathname) {
  if (pathname === "/") return [{ label: ACCUEIL.label }];
  const trouve = sectionDe(pathname);
  if (trouve) return [{ label: libelleSection(trouve.section) }, { label: libelleEntree(trouve.item) }];
  const autre = AUTRES.find(([p]) => pathname === p || pathname.startsWith(p + "/"));
  return autre ? autre[1].map(({ cle, to }) => (to ? { label: t(cle), to } : { label: t(cle) })) : [];
}

// Titre de l'onglet du navigateur (WCAG 2.4.2) : « Page - Kikan », tire du fil d'Ariane ; fiches et portail salarie a part.
const TITRES_HORS_FIL = [
  ["/tickets/", "cadre.nav.fiche_ticket"],
  ["/mes-tickets/", "cadre.nav.mon_ticket"],
  ["/mes-tickets", "cadre.nav.mes_tickets"],
  ["/mon-materiel", "cadre.nav.mon_materiel"],
];

export function titreDocument(pathname) {
  const special = TITRES_HORS_FIL.find(([p]) => (p.endsWith("/") ? pathname.startsWith(p) : pathname === p));
  const libelle = special ? t(special[1]) : fil(pathname).at(-1)?.label;
  return libelle ? `${libelle} - Kikan` : "Kikan";
}

export const TITRE_INTROUVABLE = "Page introuvable - Kikan";
export const titreIntrouvable = () => t("cadre.titre.introuvable");

export function titreEcran(pathname, user, introuvable = false) {
  if (!user) {
    if (pathname === "/sso") return t("cadre.titre.sso");
    if (pathname === "/reinitialisation") return t("cadre.titre.reinitialisation");
    return t("cadre.titre.connexion");
  }
  if (user.mustChange) return t("cadre.titre.changement_mdp");
  return introuvable ? titreIntrouvable() : titreDocument(pathname);
}
