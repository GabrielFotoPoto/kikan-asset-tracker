/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini).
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

// Source d'inventaire et de vulnerabilites EDR (lot E2b) : validation des bornes, import CSV,
// fraicheur du dernier import, parite FR/EN et garde contre l'ecrasement de saisie. Donnees fictives.
import { afterEach, test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { LANGUE_DEFAUT, definirLangue } from "./i18n.js";
import {
  BORNES_REGLAGES_EDR,
  NOUVELLE_SOURCE,
  champsImportEdr,
  derniereLectureSources,
  estImportAncien,
  peutValiderImportEdr,
  totauxSources,
  validerReglagesEdr,
} from "./edrSource.js";

const ici = dirname(fileURLToPath(import.meta.url));
afterEach(() => definirLangue(LANGUE_DEFAUT));

test("validation des reglages EDR : valeurs dans les bornes acceptees et converties en entiers", () => {
  const res = validerReglagesEdr({
    seuil_obsolescence_jours: "7",
    seuil_alerte_heures: "48",
    conservation_jours: "30",
  });
  assert.equal(res.valide, true);
  assert.deepEqual(res.erreurs, {});
  assert.deepEqual(res.valeurs, {
    seuil_obsolescence_jours: 7,
    seuil_alerte_heures: 48,
    conservation_jours: 30,
  });
});

test("validation des reglages EDR : hors bornes, vide ou non entier refuse avec erreur par champ (FR et EN)", () => {
  const resFr = validerReglagesEdr({
    seuil_obsolescence_jours: "0",
    seuil_alerte_heures: "500",
    conservation_jours: "12.5",
  });
  assert.equal(resFr.valide, false);
  assert.ok(resFr.erreurs.seuil_obsolescence_jours.includes("1"));
  assert.ok(resFr.erreurs.seuil_obsolescence_jours.includes("90"));
  assert.ok(resFr.erreurs.seuil_alerte_heures.includes("6"));
  assert.ok(resFr.erreurs.seuil_alerte_heures.includes("168"));
  assert.ok(resFr.erreurs.conservation_jours.length > 0);

  definirLangue("en");
  const resEn = validerReglagesEdr({
    seuil_obsolescence_jours: "",
    seuil_alerte_heures: "48",
    conservation_jours: "3",
  });
  assert.equal(resEn.valide, false);
  assert.ok(resEn.erreurs.seuil_obsolescence_jours.length > 0);
  assert.equal(resEn.erreurs.seuil_alerte_heures, undefined);
  assert.ok(resEn.erreurs.conservation_jours.includes("7"));
  assert.ok(resEn.erreurs.conservation_jours.includes("365"));
});

test("bornes EDR alignees sur edr_socle.py", () => {
  assert.deepEqual(BORNES_REGLAGES_EDR.seuil_obsolescence_jours, { defaut: 7, min: 1, max: 90 });
  assert.deepEqual(BORNES_REGLAGES_EDR.seuil_alerte_heures, { defaut: 48, min: 6, max: 168 });
  assert.deepEqual(BORNES_REGLAGES_EDR.conservation_jours, { defaut: 30, min: 7, max: 365 });
});

test("champsImportEdr : source existante, nouvelle source, confirmation et empreinte", () => {
  assert.deepEqual(
    champsImportEdr({ source: "42", nom: "ignore", confirmer: false }),
    { source_id: "42", confirmer_disparitions: "false" },
  );
  assert.deepEqual(
    champsImportEdr({ source: NOUVELLE_SOURCE, nom: "  ZZ-TEST-SRC  ", confirmer: true }, "abc123"),
    { source_nom: "ZZ-TEST-SRC", confirmer_disparitions: "true", attendu: "abc123" },
  );
  assert.deepEqual(
    champsImportEdr({ source: NOUVELLE_SOURCE, nom: "   ", confirmer: false }),
    { confirmer_disparitions: "false" },
  );
});

test("peutValiderImportEdr : exige empreinte, source valide et confirmation si reduction", () => {
  const base = { empreinte: "sha256hex", confirmation_requise: false, source: { id: 1, nom: "ZZ-TEST-SRC" } };
  assert.equal(peutValiderImportEdr(null, { source: "1", nom: "", confirmer: false }), false);
  assert.equal(peutValiderImportEdr({ ...base, empreinte: null }, { source: "1", nom: "", confirmer: false }), false);
  assert.equal(peutValiderImportEdr(base, { source: "1", nom: "", confirmer: false }), true);
  assert.equal(
    peutValiderImportEdr({ ...base, source: { id: null, nom: "" } }, { source: NOUVELLE_SOURCE, nom: "", confirmer: false }),
    false,
  );
  assert.equal(
    peutValiderImportEdr({ ...base, source: { id: null, nom: "ZZ-TEST-NEW" } }, { source: NOUVELLE_SOURCE, nom: "ZZ-TEST-NEW", confirmer: false }),
    true,
  );
  assert.equal(
    peutValiderImportEdr({ ...base, confirmation_requise: true }, { source: "1", nom: "", confirmer: false }),
    false,
  );
  assert.equal(
    peutValiderImportEdr({ ...base, confirmation_requise: true }, { source: "1", nom: "", confirmer: true }),
    true,
  );
});

test("derniereLectureSources et estImportAncien : detection de fraicheur selon le seuil", () => {
  const sources = [
    { id: 1, derniere_lecture_le: "2026-12-20T06:00:00Z", nb_machines: 5, nb_disparues: 1, nb_cves: 10, nb_logiciels: 20 },
    { id: 2, derniere_lecture_le: "2026-12-25T10:00:00Z", nb_machines: 3, nb_disparues: 0, nb_cves: 4, nb_logiciels: 8 },
    { id: 3, derniere_lecture_le: null, nb_machines: 0, nb_disparues: 0, nb_cves: 0, nb_logiciels: 0 },
  ];
  assert.equal(derniereLectureSources(sources), "2026-12-25T10:00:00Z");
  assert.equal(derniereLectureSources([]), null);

  const maintenant = Date.parse("2026-12-26T12:00:00Z"); // 26h apres 2026-12-25T10:00:00Z
  assert.equal(estImportAncien("2026-12-25T10:00:00Z", 48, maintenant), false);
  assert.equal(estImportAncien("2026-12-25T10:00:00Z", 24, maintenant), true);
  assert.equal(estImportAncien(null, 48, maintenant), false);
  assert.equal(estImportAncien("date-invalide", 48, maintenant), false);

  assert.deepEqual(totauxSources(sources), { nb_machines: 8, nb_disparues: 1, nb_cves: 14, nb_logiciels: 28 });
});

test("SourceEdr.jsx : chargement protege, saisie preservee, pas de mode API et garde informatique", () => {
  const source = readFileSync(join(ici, "pages/SourceEdr.jsx"), "utf-8");
  assert.match(source, /user\?\.role === "informatique"/);
  assert.match(source, /if \(!autorise\) return null;/);
  assert.match(source, /<Loading/);
  assert.match(source, /<MessageErreur/);
  assert.match(source, /if \(!charge\) return;/);
  assert.doesNotMatch(source, /option value="api"/, "ne pas proposer le mode API tant qu'E4 n'existe pas");
});

test("modele-source-edr.csv : BOM UTF-8, separateur point-virgule, donnees fictives ZZ-TEST uniquement", () => {
  const raw = readFileSync(join(ici, "../public/modele-source-edr.csv"));
  assert.equal(raw[0], 0xef);
  assert.equal(raw[1], 0xbb);
  assert.equal(raw[2], 0xbf);
  const texte = raw.subarray(3).toString("utf-8");
  const lignes = texte.trim().split(/\r?\n/);
  assert.ok(lignes.length >= 2);
  assert.ok(lignes[0].includes("id_edr;nom_hote;"));
  assert.ok(lignes[1].includes("ZZ-TEST-"));
});
