/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 * Licence GPLv3 (voir LICENSE).
 */

import { test } from "node:test";
import assert from "node:assert/strict";
import { ACCUEIL, SECTIONS, badgeSection, fil, routeVisible, sectionDe, titreDocument, titreEcran, TITRE_INTROUVABLE } from "./nav.js";

test("titre de l'onglet : page puis Kikan", () => {
  assert.equal(titreDocument("/"), "Aujourd'hui - Kikan");
  assert.equal(titreDocument("/materiel"), "Matériel - Kikan");
  assert.equal(titreDocument("/utilisateurs"), "Salariés - Kikan");
  assert.equal(titreDocument("/sorties"), "Départs - Kikan");
  assert.equal(titreDocument("/parametres"), "Paramétrage - Kikan");
  assert.equal(titreDocument("/journal"), "Journal d'audit - Kikan");
});

test("menu en 6 espaces : Aujourd'hui + Parc, Personnes, Support, Cybersécurité, Administration", () => {
  assert.equal(ACCUEIL.label, "Aujourd'hui");
  assert.deepEqual(SECTIONS.map((s) => s.label), ["Parc", "Personnes", "Support", "Cybersécurité", "Administration"]);
  assert.equal(SECTIONS.find((s) => s.id === "support").direct, true);
  assert.equal(SECTIONS.find((s) => s.id === "admin").replie, true);
  const cyber = SECTIONS.find((s) => s.id === "cyber");
  assert.equal(cyber.direct, undefined);
  assert.deepEqual(cyber.items.map((i) => i.to), ["/vulnerabilites", "/fuites-fournisseurs", "/correctifs"]);
  assert.equal(cyber.items[0].badge, "avis_a_valider");
  assert.equal(cyber.items[0].alerte, true);
  assert.equal(cyber.items[1].badge, "fuites_a_valider");
  assert.equal(cyber.items[1].alerte, true);
  assert.equal(cyber.items[2].badge, undefined);
  assert.deepEqual(badgeSection(cyber.items, { avis_a_valider: 3, fuites_a_valider: 2 }), { total: 5, alerte: true });
  for (const p of ["/vulnerabilites", "/fuites-fournisseurs", "/correctifs"]) {
    assert.equal(routeVisible(p, "informatique"), true);
    assert.equal(routeVisible(p, "rh"), false);
    assert.equal(routeVisible(p, "lecture"), false);
  }
});

test("badgeSection : somme les compteurs positifs presents et propage l'alerte sans inventer de cles absentes", () => {
  const parc = SECTIONS.find((s) => s.id === "parc").items;
  const personnes = SECTIONS.find((s) => s.id === "personnes").items;
  assert.equal(badgeSection(parc, {}), null);
  assert.equal(badgeSection(parc, { besoins: 0, retard: 0 }), null);
  assert.deepEqual(badgeSection(parc, { besoins: 4 }), { total: 4, alerte: false });
  assert.deepEqual(badgeSection(parc, { besoins: 4, retard: 2 }), { total: 6, alerte: true });
  // Role lecture : arrivees et departs absents, seule anomalies compte
  assert.deepEqual(badgeSection(personnes, { anomalies: 3 }), { total: 3, alerte: true });
  // Role rh : arrivees et departs presents sans alerte
  assert.deepEqual(badgeSection(personnes, { arrivees: 2, departs: 1 }), { total: 3, alerte: false });
  assert.deepEqual(badgeSection(personnes, { arrivees: 2, departs: 1, anomalies: 4 }), { total: 7, alerte: true });
});

test("pages hors menu et fiches", () => {
  assert.equal(titreDocument("/renouveler"), "Renouveler - Kikan");
  assert.equal(titreDocument("/arrivee/12"), "Parcours d'arrivée - Kikan");
  assert.equal(titreDocument("/signer/remise/3"), "Signature - Kikan");
  assert.equal(titreDocument("/tickets/42"), "Fiche ticket - Kikan");
  assert.equal(titreDocument("/compte"), "Mon compte - Kikan");
  assert.equal(titreDocument("/a-valider"), "À valider - Kikan");
  assert.equal(titreDocument("/confirmations/9"), "Confirmation - Kikan");
  assert.deepEqual(fil("/signer/remise/3"), [
    { label: "Parc" },
    { label: "Remises", to: "/remises" },
    { label: "Signature" },
  ]);
});

test("portail salarie", () => {
  assert.equal(titreDocument("/mes-tickets"), "Mes tickets - Kikan");
  assert.equal(titreDocument("/mes-tickets/7"), "Mon ticket - Kikan");
  assert.equal(titreDocument("/mon-materiel"), "Mon matériel - Kikan");
});

test("chaque entree du menu a un titre distinct", () => {
  const titres = SECTIONS.flatMap((s) => s.items.map((i) => titreDocument(i.to)));
  assert.equal(new Set(titres).size, titres.length);
  assert.ok(titres.every((t) => t.endsWith(" - Kikan") && t !== " - Kikan"));
});

test("chemin inconnu : Kikan seul", () => {
  assert.equal(titreDocument("/inconnu"), "Kikan");
});

test("ecrans d'authentification et mot de passe provisoire : titres distincts", () => {
  assert.equal(titreEcran("/", null), "Connexion - Kikan");
  assert.equal(titreEcran("/materiel", null), "Connexion - Kikan");
  assert.equal(titreEcran("/reinitialisation", null), "Réinitialisation du mot de passe - Kikan");
  assert.equal(titreEcran("/sso", null), "Connexion Microsoft 365 - Kikan");
  assert.equal(titreEcran("/", { username: "a", role: "informatique", mustChange: true }), "Changement de mot de passe - Kikan");
  assert.equal(titreEcran("/materiel", { username: "a", role: "informatique", mustChange: false }), "Matériel - Kikan");
});

test("pages jumelles fusionnees en vues (lot B2) : /renouvellements et /previsions ouvrent la destination Matériel", () => {
  const trouve = sectionDe("/renouvellements");
  assert.equal(trouve.section.label, "Parc");
  assert.equal(trouve.item.label, "Matériel");
  assert.equal(trouve.item.to, "/materiel");
  // Fil d'Ariane et titre de la destination, pour les anciennes adresses comme pour la nouvelle.
  assert.deepEqual(fil("/materiel"), [{ label: "Parc" }, { label: "Matériel" }]);
  assert.deepEqual(fil("/renouvellements"), [{ label: "Parc" }, { label: "Matériel" }]);
  assert.deepEqual(fil("/previsions"), [{ label: "Parc" }, { label: "Matériel" }]);
  assert.equal(titreDocument("/materiel"), "Matériel - Kikan");
  // Une seule destination dans le menu Parc pour les trois anciennes adresses.
  const parc = SECTIONS.find((s) => s.id === "parc").items;
  assert.equal(parc.filter((i) => i.to === "/materiel" || (i.vues || []).includes("/renouvellements") || (i.vues || []).includes("/previsions")).length, 1);
  // Droits des vues : /renouvellements reste reserve a l'informatique, /previsions reste ouvert a tous.
  assert.equal(routeVisible("/renouvellements", "informatique"), true);
  for (const role of ["rh", "lecture"]) assert.equal(routeVisible("/renouvellements", role), false);
  assert.equal(routeVisible("/previsions", "lecture"), true);
  assert.equal(routeVisible("/renouveler", "lecture"), false);
});

test("pages jumelles fusionnees en vues (lot B5) : /sauvegarde ouvre la destination Stockage et sauvegarde", () => {
  const trouve = sectionDe("/sauvegarde");
  assert.equal(trouve.section.label, "Administration");
  assert.equal(trouve.item.label, "Stockage et sauvegarde");
  assert.equal(trouve.item.to, "/stockage");
  // Fil d'Ariane et titre de la destination, pour l'ancienne adresse comme pour la nouvelle.
  assert.deepEqual(fil("/stockage"), [{ label: "Administration" }, { label: "Stockage et sauvegarde" }]);
  assert.deepEqual(fil("/sauvegarde"), [{ label: "Administration" }, { label: "Stockage et sauvegarde" }]);
  assert.equal(titreDocument("/stockage"), "Stockage et sauvegarde - Kikan");
  // Une seule destination dans le menu Administration.
  const admin = SECTIONS.find((s) => s.id === "admin").items;
  assert.equal(admin.filter((i) => i.to === "/stockage" || (i.vues || []).includes("/sauvegarde")).length, 1);
});

test("routes réservées à l'informatique, y compris les fiches hors menu", () => {
  for (const chemin of ["/tickets", "/tickets/:id", "/renouveler", "/renouvellements", "/rgpd", "/import", "/parametres", "/comptes", "/stockage", "/sauvegarde", "/journal"]) {
    assert.equal(routeVisible(chemin, "informatique"), true, chemin);
    for (const role of ["rh", "lecture"]) assert.equal(routeVisible(chemin, role), false, chemin);
  }
  assert.equal(routeVisible("/rapports", "lecture"), true);
});

test("pages jumelles fusionnees en vues (lot B4) : /revues ouvre la destination Accès et revues", () => {
  const trouve = sectionDe("/revues");
  assert.equal(trouve.section.label, "Personnes");
  assert.equal(trouve.item.label, "Accès et revues");
  assert.equal(trouve.item.to, "/acces");
  // Fil d'Ariane et titre de la destination, pour l'ancienne adresse comme pour la nouvelle.
  assert.deepEqual(fil("/acces"), [{ label: "Personnes" }, { label: "Accès et revues" }]);
  assert.deepEqual(fil("/revues"), [{ label: "Personnes" }, { label: "Accès et revues" }]);
  assert.equal(titreDocument("/acces"), "Accès et revues - Kikan");
  // Une seule destination dans le menu Personnes, et les deux vues gardent les memes droits (tous les roles de gestion).
  const personnes = SECTIONS.find((s) => s.id === "personnes").items;
  assert.equal(personnes.filter((i) => i.to === "/acces" || (i.vues || []).includes("/revues")).length, 1);
  for (const role of ["informatique", "rh", "lecture"]) {
    assert.equal(routeVisible("/acces", role), true, role);
    assert.equal(routeVisible("/revues", role), true, role);
  }
});

test("pages jumelles fusionnees en vues (lot B3) : /rapports ouvre la destination Rapports et statistiques", () => {
  const trouve = sectionDe("/rapports");
  assert.equal(trouve.section.label, "Parc");
  assert.equal(trouve.item.label, "Rapports et statistiques");
  assert.equal(trouve.item.to, "/statistiques");
  // Fil d'Ariane et titre de la destination, pour l'ancienne adresse comme pour la nouvelle.
  assert.deepEqual(fil("/statistiques"), [{ label: "Parc" }, { label: "Rapports et statistiques" }]);
  assert.deepEqual(fil("/rapports"), [{ label: "Parc" }, { label: "Rapports et statistiques" }]);
  assert.equal(titreDocument("/statistiques"), "Rapports et statistiques - Kikan");
  // Une seule destination dans le menu Parc, et les droits des deux pages restent ceux d'aujourd'hui.
  const parc = SECTIONS.find((s) => s.id === "parc").items;
  assert.equal(parc.filter((i) => i.to === "/statistiques" || (i.vues || []).includes("/rapports")).length, 1);
  for (const role of ["informatique", "rh", "lecture"]) {
    assert.equal(routeVisible("/rapports", role), true, role);
    assert.equal(routeVisible("/statistiques", role), true, role);
  }
});


test("page introuvable : titre de document unique, pose par la page elle-meme apres celui de l'application (RGAA 8.6, S27)", async () => {
  const { readFileSync } = await import("node:fs");
  assert.equal(TITRE_INTROUVABLE, "Page introuvable - Kikan");
  assert.equal(titreEcran("/inconnu", { role: "informatique" }, true), TITRE_INTROUVABLE);
  const page = readFileSync(new URL("./components/PageIntrouvable.jsx", import.meta.url), "utf8");
  assert.match(page, /document\.title = titreIntrouvable\(\)/);
  const app = readFileSync(new URL("./App.jsx", import.meta.url), "utf8");
  assert.match(app, /useLayoutEffect\(\(\) => \{\s*document\.title = titreEcran/);
});
