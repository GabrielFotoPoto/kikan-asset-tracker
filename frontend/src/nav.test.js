/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 * Licence GPLv3 (voir LICENSE).
 */

import { test } from "node:test";
import assert from "node:assert/strict";
import { SECTIONS, routeVisible, titreDocument, titreEcran } from "./nav.js";

test("titre de l'onglet : page puis Kikan", () => {
  assert.equal(titreDocument("/"), "Tableau de bord - Kikan");
  assert.equal(titreDocument("/materiel"), "Matériel - Kikan");
  assert.equal(titreDocument("/parametres"), "Paramétrage - Kikan");
  assert.equal(titreDocument("/journal"), "Journal d'audit - Kikan");
});

test("pages hors menu et fiches", () => {
  assert.equal(titreDocument("/renouveler"), "Renouveler - Kikan");
  assert.equal(titreDocument("/arrivee/12"), "Parcours d'arrivée - Kikan");
  assert.equal(titreDocument("/signer/remise/3"), "Signature - Kikan");
  assert.equal(titreDocument("/tickets/42"), "Fiche ticket - Kikan");
  assert.equal(titreDocument("/compte"), "Mon compte - Kikan");
  assert.equal(titreDocument("/a-valider"), "À valider - Kikan");
  assert.equal(titreDocument("/confirmations/9"), "Confirmation - Kikan");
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

test("routes réservées à l'informatique, y compris les fiches hors menu", () => {
  for (const chemin of ["/tickets", "/tickets/:id", "/renouveler", "/renouvellements", "/rgpd", "/import", "/parametres", "/comptes", "/stockage", "/sauvegarde", "/journal"]) {
    assert.equal(routeVisible(chemin, "informatique"), true, chemin);
    for (const role of ["rh", "lecture"]) assert.equal(routeVisible(chemin, role), false, chemin);
  }
  assert.equal(routeVisible("/rapports", "lecture"), true);
});
