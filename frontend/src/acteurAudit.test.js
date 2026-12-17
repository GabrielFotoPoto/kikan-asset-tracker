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

import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { acteurAudit, filtreActeurAudit } from "./acteurAudit.js";
import { definirLangue } from "./i18n.js";

const RACINE = dirname(fileURLToPath(import.meta.url));

test("acteurAudit : affiche 'non connecté' en francais et 'not signed in' en anglais pour 'anonyme'", () => {
  definirLangue("fr");
  assert.equal(acteurAudit("anonyme"), "non connecté");
  assert.equal(acteurAudit("systeme"), "systeme");
  assert.equal(acteurAudit("admin"), "admin");

  definirLangue("en");
  assert.equal(acteurAudit("anonyme"), "not signed in");
  assert.equal(acteurAudit("admin"), "admin");

  definirLangue("fr");
});

test("filtreActeurAudit : traduit les saisies humaines vers la valeur stockee 'anonyme'", () => {
  assert.equal(filtreActeurAudit("non connecté"), "anonyme");
  assert.equal(filtreActeurAudit("  non   connecté  "), "anonyme");
  assert.equal(filtreActeurAudit("Non Connecte"), "anonyme");
  assert.equal(filtreActeurAudit("not   signed   in"), "anonyme");
  assert.equal(filtreActeurAudit("not signed in"), "anonyme");
  assert.equal(filtreActeurAudit("anonyme"), "anonyme");
  assert.equal(filtreActeurAudit("admin"), "admin");
  assert.equal(filtreActeurAudit("  "), "");
});

test("Audit.jsx et recus.js utilisent acteurAudit sans afficher r.actor brut", () => {
  const auditSrc = readFileSync(join(RACINE, "pages/Audit.jsx"), "utf8");
  assert.match(auditSrc, /acteurAudit\(r\.actor\)/);
  assert.match(auditSrc, /filtreActeurAudit\(compte\)/);
  const recusSrc = readFileSync(join(RACINE, "recus.js"), "utf8");
  assert.match(recusSrc, /acteurAudit\(ligne\.actor\)/);
});
