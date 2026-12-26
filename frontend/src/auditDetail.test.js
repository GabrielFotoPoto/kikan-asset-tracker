/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Mistral, Mistral AI).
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

// Lot P5-14 (issue #166, critere RGAA 13.5, defaut S18) : la colonne « Détail » du journal d'audit affiche des
// libelles lisibles (formateur pur, exporte) sans changer le format stocke ni la chaine d'audit. Repli : une
// chaine non reconnue s'affiche telle quelle, jamais perdee ni tronquee ; les valeurs ne sont jamais
// interpretees comme du HTML.
import assert from "node:assert/strict";
import test from "node:test";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { detailAudit } from "./formatAudit.js";

const RACINE = dirname(fileURLToPath(import.meta.url));

function lit(cheminRelatif) {
  return readFileSync(join(RACINE, cheminRelatif), "utf8");
}

test("detailAudit : accès de 200 salariés, chaque identifiant reste affiché", () => {
  const detail = `cree, application 3, acces oui, salaries ${Array.from({ length: 200 }, (_, i) => 2147483000 + i).join(" ")}, acces precedent aucun`;
  assert.equal(detailAudit(detail), detail);
});

test("detailAudit : transition a->b affichée en phrase, codes conservés", () => {
  assert.equal(detailAudit("nouveau->en_cours"), "de nouveau à en cours");
  // Code statut réel écrit par le backend (tickets.py STATUTS) : « resolu » s'affiche « résolu ».
  assert.equal(detailAudit("panne -> resolu"), "de panne à résolu");
  // Élision de « de » devant une voyelle : « de en cours » s'écrit « d'en cours ».
  assert.equal(detailAudit("en_cours->resolu"), "d'en cours à résolu");
  assert.equal(detailAudit("0->1"), "de 0 à 1");
  assert.equal(detailAudit("2026-12-01 -> 2026-12-31"), "de 2026-12-01 à 2026-12-31");
  assert.equal(detailAudit("aucune -> 2026-12-31"), "d'aucune à 2026-12-31");
});

test("detailAudit : paires cle=valeur affichées en phrases avec libellé français si connu", () => {
  assert.equal(detailAudit("nature=panne_materiel criticite=faible"), "nature : panne_materiel criticité : faible");
  assert.equal(detailAudit("mime=application/pdf size=2048"), "type MIME : application/pdf taille : 2048");
  assert.equal(detailAudit("version=2 format=docx pages=3"), "version : 2 format : docx pages : 3");
  assert.equal(detailAudit("motif=refus_netguard"), "motif : refus_netguard");
  // Cle inconnue : le nom brut reste, la valeur n'est jamais perdue.
  assert.equal(detailAudit("inconnu=valeur"), "inconnu : valeur");
});

test("detailAudit : nombre max de pièces jointes par ticket (A25)", () => {
  assert.equal(detailAudit("pj_max_par_ticket=5->8"),
    "nombre max de pièces jointes par ticket : de 5 à 8");
});

test("detailAudit : paires imbriquées dans une phrase déjà lisible", () => {
  assert.equal(detailAudit("icone : 1920x1080 sha256=abcd1234ef56"), "icone : 1920x1080 empreinte SHA-256 : abcd1234ef56");
});

test("detailAudit : repli identique pour une chaîne non reconnue", () => {
  assert.equal(detailAudit("demande refusee"), "demande refusee");
  assert.equal(detailAudit("champs : nature, criticite"), "champs : nature, criticite");
  assert.equal(detailAudit("role : demandeur"), "role : demandeur");
  // Transition incomplète : repli brut.
  assert.equal(detailAudit("a ->"), "a ->");
  assert.equal(detailAudit("-> b"), "-> b");
});

test("detailAudit : chaîne vide ou absente", () => {
  assert.equal(detailAudit(""), "");
  assert.equal(detailAudit(null), "");
  assert.equal(detailAudit(undefined), "");
});

test("detailAudit : jamais d'interprétation HTML", () => {
  assert.equal(detailAudit("<b>gras</b>"), "<b>gras</b>");
  assert.equal(detailAudit("motif=<script>x</script>"), "motif : <script>x</script>");
});

test("Audit.jsx : la colonne Détail passe par le formateur, le format brut n'est plus affiché", () => {
  const source = lit("pages/Audit.jsx");
  assert.match(source, /import \{ detailAudit, libelleAction \} from "\.\.\/formatAudit\.js";/);
  // L'ancien rendu brut a disparu.
  assert.doesNotMatch(source, /\{r\.detail \|\| ""\}/);
  // La colonne Détail passe par le formateur (l'unicité de l'import est couverte par le test suivant,
  // qui vérifie que seul Audit.jsx importe formatAudit ; on ne compte pas les occurrences, un commentaire
  // sur detailAudit ferait échouer le test sans raison).
  const colonne = source.match(/cle: "detail"[^\n]*/);
  assert.ok(colonne, "colonne detail introuvable dans Audit.jsx");
  assert.match(colonne[0], /detailAudit\(r\.detail\)/);
});

test("formatAudit.js : importé seulement par Audit.jsx et PanneauRecus.jsx, l'export et l'intégrité gardent le format brut", () => {
  const importeurs = [];
  const parcourt = (dossier) => {
    for (const entree of readdirSync(dossier, { withFileTypes: true })) {
      const chemin = join(dossier, entree.name);
      if (entree.isDirectory()) { parcourt(chemin); continue; }
      if (!/\.jsx?$/.test(entree.name) || /\.test\.jsx?$/.test(entree.name)) continue;
      const contenu = readFileSync(chemin, "utf8");
      if (contenu.includes("formatAudit") && !chemin.endsWith("formatAudit.js")) importeurs.push(chemin);
    }
  };
  parcourt(RACINE);
  assert.deepEqual([...importeurs].sort(),
    [join(RACINE, "components", "PanneauRecus.jsx"), join(RACINE, "pages", "Audit.jsx")].sort());
  // Les reçus ne reformatent pas le détail : ils n'empruntent que les libellés d'action.
  assert.doesNotMatch(lit("components/PanneauRecus.jsx"), /detailAudit/);
});

test("detailAudit : transition d'un jeton /v1, en clair puis le jeton", () => {
  assert.equal(detailAudit("nouveau->resolu jeton=12"), "de nouveau à résolu jeton : 12");
  assert.equal(detailAudit("demande -> en_preparation jeton=12"), "de demande à en preparation jeton : 12");
  assert.equal(detailAudit("jeton=12"), "jeton : 12");
  // Sans jeton, ou suivie d'autre chose qu'un jeton : comme avant.
  assert.equal(detailAudit("nouveau->resolu"), "de nouveau à résolu");
  assert.equal(detailAudit("nouveau->resolu motif=x"), "nouveau->resolu motif : x");
});
