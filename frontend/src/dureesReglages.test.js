/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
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

// Lot 6 : reglages des durees de previsions, statistiques et renouvellements cote ecran.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { LANGUE_DEFAUT, definirLangue, t } from "./i18n.js";
import { horizonsRenouvellement } from "./parc.js";
import { SECTIONS_PAR_THEME } from "./parametrageThemes.js";

const ICI = dirname(fileURLToPath(import.meta.url));
const lit = (chemin) => readFileSync(join(ICI, chemin), "utf-8");

test("lot 6 : section Parametrage, cles FR/EN et textes dynamiques sans nombre en dur", () => {
  assert.ok(SECTIONS_PAR_THEME.support.includes("previsions"));
  const cles = [
    "parametrage.section.previsions",
    "parametrage.previsions.titre",
    "parametrage.previsions.max_mois",
    "parametrage.previsions.max_mois_aide",
    "parametrage.previsions.fenetre_defaut",
    "parametrage.previsions.fenetre_defaut_aide",
    "parametrage.previsions.msg_enregistres",
    "parametrage.renouvellements.titre",
    "parametrage.renouvellements.echeance_max",
    "parametrage.renouvellements.echeance_max_aide",
    "parametrage.renouvellements.horizon_defaut",
    "parametrage.renouvellements.horizon_defaut_aide",
    "parametrage.renouvellements.horizon_max",
    "parametrage.renouvellements.horizon_max_aide",
    "parametrage.renouvellements.msg_enregistres",
  ];
  for (const cle of cles) {
    definirLangue("fr");
    assert.ok(t(cle).length > 0, `FR ${cle}`);
    definirLangue("en");
    assert.ok(t(cle).length > 0 && t(cle) !== cle, `EN ${cle}`);
  }
  definirLangue("fr");
  assert.equal(t("parametrage.section.previsions"), "Prévisions et renouvellements");
  for (const cle of [
    "parametrage.previsions.max_mois_aide",
    "parametrage.previsions.fenetre_defaut_aide",
    "parametrage.renouvellements.echeance_max_aide",
    "parametrage.renouvellements.horizon_defaut_aide",
    "parametrage.renouvellements.horizon_max_aide",
  ]) {
    assert.match(t(cle), /\{(min|max|defaut)\}/, cle);
  }
  for (const cle of [
    "accueil.previsions.revenir_12_mois",
    "accueil.previsions.aide_budget",
    "accueil.stats.aide_parc",
    "materiel.renouvellements.horizon_aide",
    "materiel.renouvellements.echeance_max_aide",
  ]) {
    assert.match(t(cle), /\{(mois|defaut|max)\}/, cle);
    assert.doesNotMatch(t(cle), /\b12 mois\b|\b60 mois\b|\b24 mois\b/, cle);
  }
  definirLangue(LANGUE_DEFAUT);
  definirLangue("en");
  assert.equal(t("parametrage.section.previsions"), "Forecasts and renewals");
  definirLangue(LANGUE_DEFAUT);

  const theme = lit("pages/parametres/ThemeSupport.jsx");
  assert.match(theme, /\/parametres\/previsions/);
  assert.match(theme, /\/parametres\/renouvellements/);
  assert.match(theme, /case "previsions":/);
  const previsions = lit("pages/Previsions.jsx");
  assert.match(previsions, /revenir_12_mois", \{ mois:/);
  assert.match(previsions, /reglages\.fenetre_defaut_mois/);
  const stats = lit("pages/Stats.jsx");
  assert.match(stats, /aide_parc", \{ mois:/);
  assert.match(stats, /reglages\.fenetre_defaut_mois/);
  const renouvellements = lit("pages/Renouvellements.jsx");
  assert.match(renouvellements, /horizon_aide/);
  assert.match(renouvellements, /echeance_max_aide/);
  assert.match(renouvellements, /const \[horizon, setHorizon\] = useState\(null\)/);
  assert.match(renouvellements, /valeur=\{horizon \?\? data\?\.horizon_mois\}/);
  assert.doesNotMatch(renouvellements, /setHorizon\(d\.horizon_mois\)/);
  assert.match(renouvellements, /useEffect\(\(\) => \{ setErr\(null\); charger\(\); \}, \[horizon, entiteId\]\)/);
});

test("lot 6 : horizons des renouvellements gardent le defaut actuel et suivent defaut/max regles", () => {
  definirLangue("fr");
  const defaut = horizonsRenouvellement().map(([m]) => m);
  assert.deepEqual(defaut, [0, 1, 3, 6, 12]);
  const regle = horizonsRenouvellement({ defaut: 8, max: 36 }).map(([m]) => m);
  assert.ok(regle.includes(0) && regle.includes(8) && regle.includes(36));
  assert.deepEqual([...regle].sort((a, b) => a - b), regle);
  definirLangue(LANGUE_DEFAUT);
});
