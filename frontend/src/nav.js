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

// Structure de navigation unique : la barre laterale et le fil d'Ariane s'y appuient. La palette Ctrl K recoit ses pages et
// actions du serveur (backend/app/palette_registre.py), aligne sur SECTIONS par un test de contrat (pytest).
// roles : seuls ces roles voient l'entree ; sauf : ces roles ne la voient pas ; badge : cle d'un compteur (NavPrincipale).
const IT = ["informatique"];

export const ACCUEIL = { to: "/", label: "Tableau de bord" };

// Confirmations proposees par un assistant (lot 0c-2) : entree en tete, seulement si le compte a une demande en attente ou
// une delegation active (voir aValiderVisible dans confirmations.js).
export const A_VALIDER = { to: "/a-valider", label: "À valider" };

export const SECTIONS = [
  { id: "support", label: "Support", items: [
    { to: "/tickets", label: "Tickets", roles: IT, badge: "tickets" },
  ] },
  { id: "parc", label: "Parc", items: [
    { to: "/materiel", label: "Matériel" },
    { to: "/besoins", label: "Besoins", badge: "besoins" },
    { to: "/renouvellements", label: "Renouvellements", roles: IT, badge: "retard", alerte: true },
    { to: "/previsions", label: "Prévisions" },
  ] },
  { id: "personnes", label: "Personnes", items: [
    { to: "/utilisateurs", label: "Utilisateurs" },
    { to: "/entites", label: "Entités" },
    { to: "/acces", label: "Accès applicatifs" },
    { to: "/revues", label: "Revue des accès", badge: "anomalies", alerte: true },
  ] },
  { id: "cycle", label: "Cycle de vie", items: [
    { to: "/remises", label: "Remises" },
    { to: "/sorties", label: "Sorties" },
    { to: "/chartes", label: "Chartes" },
  ] },
  { id: "pilotage", label: "Pilotage", items: [
    { to: "/rapports", label: "Rapports" },
    { to: "/statistiques", label: "Statistiques" },
  ] },
  { id: "admin", label: "Administration", replie: true, items: [
    { to: "/rgpd", label: "RGPD", roles: IT },
    { to: "/import", label: "Import", roles: IT },
    { to: "/parametres", label: "Paramétrage", roles: IT },
    { to: "/comptes", label: "Comptes", roles: IT },
    { to: "/stockage", label: "Stockage", roles: IT },
    { to: "/sauvegarde", label: "Sauvegarde", roles: IT },
    { to: "/journal", label: "Journal d'audit", roles: IT },
  ] },
];

export const visible = (item, role) =>
  (!item.roles || item.roles.includes(role)) && !(item.sauf && item.sauf.includes(role));

// Section d'une page (pour ouvrir la bonne section et construire le fil d'Ariane).
export function sectionDe(pathname) {
  for (const s of SECTIONS) {
    const it = s.items.find((i) => pathname === i.to || pathname.startsWith(i.to + "/"));
    if (it) return { section: s, item: it };
  }
  return null;
}

// Les fiches héritent des droits de leur entrée de menu.
export function routeVisible(path, role) {
  const parent = path === "/renouveler" ? "/renouvellements" : path;
  const entree = sectionDe(parent);
  return !entree || visible(entree.item, role);
}

// Pages hors menu : chemin, puis fil d'Ariane (to absent = page courante ou section sans page).
const AUTRES = [
  ["/signer", [{ label: "Cycle de vie" }, { label: "Remises", to: "/remises" }, { label: "Signature" }]],
  ["/renouveler", [{ label: "Parc" }, { label: "Renouvellements", to: "/renouvellements" }, { label: "Renouveler" }]],
  ["/arrivee", [{ label: "Personnes" }, { label: "Utilisateurs", to: "/utilisateurs" }, { label: "Parcours d'arrivée" }]],
  ["/depart", [{ label: "Cycle de vie" }, { label: "Sorties", to: "/sorties" }, { label: "Parcours de départ" }]],
  ["/a-valider", [{ label: "À valider" }]],
  ["/confirmations", [{ label: "À valider", to: "/a-valider" }, { label: "Confirmation" }]],
  ["/compte", [{ label: "Mon compte" }]],
  ["/a-propos", [{ label: "À propos" }]],
];

export function fil(pathname) {
  if (pathname === "/") return [{ label: ACCUEIL.label }];
  const trouve = sectionDe(pathname);
  if (trouve) return [{ label: trouve.section.label }, { label: trouve.item.label }];
  const autre = AUTRES.find(([p]) => pathname === p || pathname.startsWith(p + "/"));
  return autre ? autre[1] : [];
}

// Titre de l'onglet du navigateur (WCAG 2.4.2) : « Page - Kikan », tire du fil d'Ariane ; fiches et portail salarie a part.
const TITRES_HORS_FIL = [
  ["/tickets/", "Fiche ticket"],
  ["/mes-tickets/", "Mon ticket"],
  ["/mes-tickets", "Mes tickets"],
  ["/mon-materiel", "Mon matériel"],
];

export function titreDocument(pathname) {
  const special = TITRES_HORS_FIL.find(([p]) => (p.endsWith("/") ? pathname.startsWith(p) : pathname === p));
  const libelle = special ? special[1] : fil(pathname).at(-1)?.label;
  return libelle ? `${libelle} - Kikan` : "Kikan";
}

export function titreEcran(pathname, user, introuvable = false) {
  if (!user) {
    if (pathname === "/sso") return "Connexion Microsoft 365 - Kikan";
    if (pathname === "/reinitialisation") return "Réinitialisation du mot de passe - Kikan";
    return "Connexion - Kikan";
  }
  if (user.mustChange) return "Changement de mot de passe - Kikan";
  return introuvable ? "Page introuvable - Kikan" : titreDocument(pathname);
}
