/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google).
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

import assert from "node:assert/strict";
import test from "node:test";
import { resumeIntegrite } from "./auditIntegrite.js";

test("resumeIntegrite : chaine integre avec historique et ancres", () => {
  const vue = resumeIntegrite({
    statut: "ok",
    total: 42,
    chainees: 30,
    non_chainees_avant: 12,
    ancres_purge: 2,
    premiere_rupture_id: null,
    motif_rupture: null,
    siem: { actif: true, protocole: "tls", envoyes: 30, abandonnes: 0, echecs: 0 },
  });
  assert.equal(vue.ton, "ok");
  assert.equal(vue.libelle, "Chaîne intègre");
  assert.equal(vue.alerte, false);
  assert.match(vue.detail, /30 entrée\(s\) vérifiée\(s\)/);
  assert.match(vue.detail, /12 antérieure\(s\) au démarrage/);
  assert.match(vue.detail, /2 ancre\(s\) de purge/);
  assert.equal(vue.siemTexte, "Export SIEM actif (TLS)");
});

test("resumeIntegrite : rupture detectee avec identifiant de ligne", () => {
  const vue = resumeIntegrite({
    statut: "rupture",
    total: 10,
    chainees: 4,
    non_chainees_avant: 0,
    ancres_purge: 0,
    premiere_rupture_id: 17,
    motif_rupture: "empreinte_invalide",
    siem: { actif: true, protocole: "udp", envoyes: 8, abandonnes: 2, echecs: 1 },
  });
  assert.equal(vue.ton, "danger");
  assert.equal(vue.libelle, "Rupture détectée");
  assert.equal(vue.alerte, true);
  assert.match(vue.detail, /#17/);
  assert.match(vue.detail, /empreinte non conforme/);
  assert.match(vue.siemTexte, /1 échec\(s\)/);
  assert.match(vue.siemTexte, /2 abandon\(s\)/);
});

test("resumeIntegrite : non chaine avant demarrage", () => {
  const vue = resumeIntegrite({
    statut: "non_chaine",
    total: 5,
    chainees: 0,
    non_chainees_avant: 5,
    ancres_purge: 0,
    premiere_rupture_id: null,
    motif_rupture: null,
    siem: { actif: false, protocole: null, envoyes: 0, abandonnes: 0, echecs: 0 },
  });
  assert.equal(vue.ton, "neutre");
  assert.equal(vue.libelle, "Non chaîné");
  assert.equal(vue.alerte, false);
  assert.match(vue.detail, /5 entrée\(s\) antérieure\(s\)/);
  assert.equal(vue.siemTexte, "");
});

test("resumeIntegrite : rupture sur ancre sans id de ligne", () => {
  const vue = resumeIntegrite({
    statut: "rupture",
    total: 0,
    chainees: 0,
    non_chainees_avant: 0,
    ancres_purge: 1,
    premiere_rupture_id: null,
    motif_rupture: "ancre_alteree",
    siem: { actif: false, protocole: null, envoyes: 0, abandonnes: 0, echecs: 0 },
  });
  assert.equal(vue.alerte, true);
  assert.match(vue.detail, /ancre de purge altérée/);
});
