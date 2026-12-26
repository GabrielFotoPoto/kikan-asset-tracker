/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { LANGUE_DEFAUT, definirLangue, t } from "./i18n.js";
import fr from "./i18n/fr.js";
import en from "./i18n/en.js";
import {
  actionsFrequentesAccueil,
  cartesAttentionAccueil,
  listerEnFrancais,
  phraseResumeAccueil,
  texteToutEstAJour,
  titreAccueil,
  titreDocumentAccueil,
  titreSectionAttention,
} from "./accueil.js";
import {
  aTraiterRgpd,
  actionLigneImport,
  avertissementSauvegarde,
  etatSauvegarde,
  formatFichierImport,
  horodatage,
  libelleMois,
  libellePerimetre,
  libelleRole,
  resultatTest,
  typeDocumentRgpd,
} from "./pilotage.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

describe("i18n accueil et pilotage (lot L5)", () => {
  it("accueil : titres, actions, cartes d'attention et resume en anglais", () => {
    assert.equal(titreAccueil(), "Aujourd'hui");
    assert.equal(titreDocumentAccueil(), "Aujourd'hui - Kikan");

    definirLangue("en");
    assert.equal(titreAccueil(), "Today");
    assert.equal(titreDocumentAccueil(), "Today - Kikan");
    assert.deepEqual(actionsFrequentesAccueil("informatique").map((a) => a.libelle), [
      "Prepare an arrival",
      "Open a ticket",
      "Hand over equipment",
      "Report a departure",
    ]);
    assert.deepEqual(actionsFrequentesAccueil("lecture"), []);

    const cartes = cartesAttentionAccueil("informatique", { validations: 1, tickets: 2, besoins: 1, retard: 3, anomalies: 2 });
    assert.equal(cartes[0].court, "1 approval");
    assert.equal(cartes[1].court, "2 new tickets");
    assert.equal(cartes[2].court, "1 need to prepare");
    assert.equal(cartes[3].court, "3 overdue renewals");
    assert.equal(cartes[4].court, "2 access anomalies");

    assert.equal(listerEnFrancais(["a", "b", "c"]), "a, b and c");
    assert.equal(
      phraseResumeAccueil("informatique", [cartes[0]]),
      "One item needs your attention: 1 approval.",
    );
    assert.equal(
      phraseResumeAccueil("informatique", [cartes[0], cartes[1]]),
      "2 items need your attention: 1 approval and 2 new tickets.",
    );
    assert.equal(
      phraseResumeAccueil("lecture", []),
      "You are viewing Kikan in read-only mode: everything is up to date in your scope.",
    );
    assert.equal(titreSectionAttention("informatique"), "To review");
    assert.equal(titreSectionAttention("lecture"), "For reference");
    assert.equal(texteToutEstAJour("informatique").titre, "Everything is up to date");
  });

  it("pilotage : mois, pluriels tn() et libelles en anglais", () => {
    assert.equal(libelleMois("2026-12"), "déc. 26");
    assert.equal(horodatage(null), "jamais");

    definirLangue("en");
    assert.equal(libelleMois("2026-12"), "Dec 26");
    assert.equal(libelleMois("2026-01"), "Jan 26");
    assert.equal(horodatage(null), "never");
    assert.deepEqual(etatSauvegarde({ alerte: true }), { libelle: "Check required", ton: "danger" });
    assert.deepEqual(etatSauvegarde({ alerte: false }), { libelle: "Up to date", ton: "ok" });
    assert.equal(libelleRole("lecture"), "Read-only");
    assert.equal(libellePerimetre({ role: "informatique" }), "Whole organisation");
    assert.equal(actionLigneImport("creer", true), "Created");
    assert.equal(formatFichierImport({ feuille: "Employees", feuilles_ignorees: 1 }), 'Excel workbook, sheet "Employees" (1 other sheet ignored).');
    assert.equal(formatFichierImport({ feuille: "Employees", feuilles_ignorees: 2 }), 'Excel workbook, sheet "Employees" (2 other sheets ignored).');
    assert.deepEqual(aTraiterRgpd({ candidats: 1, tickets_clos: 2, audit: 1 }, 1), [
      "1 employee to purge.",
      "2 closed tickets to anonymise.",
      "1 audit log entry to purge.",
      "1 quarantined document past the grace period.",
    ]);
    assert.equal(typeDocumentRgpd({ type_doc: "piece_jointe" }), "Attachment");
    assert.equal(resultatTest({ ok: false, backend: "smb", detail: "timeout", latency_ms: 12 }), "Failed - Network drive (SMB): timeout (12 ms)");
  });
});

describe("avertissement de sauvegarde : ancienne cle de scellement en clair", () => {
  it("seul le code connu declenche l'avertissement", () => {
    assert.equal(avertissementSauvegarde({ avertissement: "cle_en_clair" }), "cle_en_clair");
    assert.equal(avertissementSauvegarde({ avertissement: null }), null);
    assert.equal(avertissementSauvegarde({ avertissement: "autre chose" }), null);
    assert.equal(avertissementSauvegarde(undefined), null);
  });

  it("les messages existent dans les deux langues et citent la commande de suppression", () => {
    for (const langue of ["fr", "en"]) {
      definirLangue(langue);
      assert.match(t("exploitation.sauvegarde.avertissement_cle_en_clair"), /supprimer-clair/);
      assert.match(t("exploitation.sauvegarde.avertissement_cle_en_clair"), /kikan-key\.pem/);
      assert.notEqual(t("accueil.dashboard.sauvegarde_cle_en_clair"), "accueil.dashboard.sauvegarde_cle_en_clair");
    }
  });
});

describe("duree reglable des sortis recents : textes dynamiques FR/EN", () => {
  it("les deux textes affichent la valeur du serveur, jamais 90 en dur", () => {
    for (const langue of ["fr", "en"]) {
      definirLangue(langue);
      const legende = t("accueil.dashboard.legende_sortis", { jours: 45 });
      const vide = t("accueil.dashboard.vide_sortis", { jours: 45 });
      assert.match(legende, /45/);
      assert.match(vide, /45/);
      assert.doesNotMatch(legende, /90/);
      assert.doesNotMatch(vide, /90/);
      const dictionnaire = langue === "fr" ? fr : en;
      assert.match(dictionnaire["accueil.dashboard.legende_sortis"], /\{jours\}/);
      assert.match(dictionnaire["accueil.dashboard.vide_sortis"], /\{jours\}/);
    }
  });
});
