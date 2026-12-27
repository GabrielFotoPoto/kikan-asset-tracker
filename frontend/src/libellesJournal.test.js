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

// Lot T1 - libelles d'action du journal d'audit et du panneau des recus.
// Le code stocke, le filtre, le tri et les exports restent inchanges ; le libelle est calcule a l'affichage.
import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { libelleAction } from "./formatAudit.js";

const RACINE = dirname(fileURLToPath(import.meta.url));
const lit = (cheminRelatif) => readFileSync(join(RACINE, cheminRelatif), "utf8");

test("action connue : libelle francais et code technique visibles au journal et dans les recus", () => {
  assert.equal(libelleAction("ticket_creation"), "Ticket créé");
  assert.equal(libelleAction("acces_applicatif_retrait"), "Accès applicatif retiré");

  const audit = lit("pages/Audit.jsx");
  assert.match(audit, /libelleAction\(r\.action\)/);
  assert.match(audit, /k-action-code[^>]*>\{r\.action\}/);

  const recus = lit("components/PanneauRecus.jsx");
  assert.match(recus, /libelleAction\(r\.action\)/);
  assert.match(recus, /k-action-code[^>]*>\{r\.action\}/);
});

test("action inconnue ou vide : le code brut est rendu tel quel, sans erreur", () => {
  for (const action of ["action_inconnue", "", "api_inventee_xyz", "ACTION INCONNUE"]) {
    assert.equal(libelleAction(action), action);
  }
  assert.equal(libelleAction(null), null);
  assert.equal(libelleAction(undefined), undefined);
});

test("codes hérités de Object.prototype : rendus tels quels, sans héritage", () => {
  for (const action of ["constructor", "__proto__", "toString", "hasOwnProperty", "valueOf"]) {
    assert.equal(libelleAction(action), action);
  }
});

test("echec, refus, simulation et apercu : le libelle le dit, jamais une reussite", () => {
  assert.match(libelleAction("login_echec"), /échec/i);
  assert.match(libelleAction("portail_mail_activation_echec"), /échec/i);
  assert.match(libelleAction("import_refuse"), /refus/i);
  assert.match(libelleAction("ticket_creation_plafond_refusee"), /refus/i);
  assert.match(libelleAction("api_besoin_simulation"), /simulation/i);
  assert.match(libelleAction("api_import_annulation_simulee"), /simulation/i);
  assert.match(libelleAction("glpi_import_apercu"), /aperçu/i);
  assert.match(libelleAction("api_glpi_import_apercu"), /aperçu/i);
  assert.doesNotMatch(libelleAction("api_besoin_simulation"), /^Besoin (créé|enregistré)/i);
});

test("filtre par code : la requete envoyee garde le code brut, jamais le libelle", () => {
  const audit = lit("pages/Audit.jsx");
  assert.match(audit, /saisieAction\.trim\(\)/);
  assert.match(audit, /p\.set\("action", a\)/);
  assert.doesNotMatch(audit, /p\.set\("action",[^)]*libelleAction/);
});

test("familles dynamiques : referentiels, apercus GLPI et requetes HTTP", () => {
  assert.match(libelleAction("api_parametrage_types_creation"), /type de matériel|type/i);
  assert.match(libelleAction("api_parametrage_types_modification_simulation"), /simulation/i);
  assert.match(libelleAction("api_glpi_export_apercu"), /aperçu/i);
  assert.equal(libelleAction("POST /api/users"), "Requête POST sur /api/users");
  assert.equal(libelleAction("DELETE /api/assets/12"), "Requête DELETE sur /api/assets/12");
});

test("codes prepares par S7 : libelles exacts", () => {
  assert.equal(libelleAction("salarie_creation"), "Salarié créé");
  assert.equal(libelleAction("materiel_creation"), "Matériel créé");
  assert.equal(libelleAction("application_creation"), "Application créée");
  assert.equal(libelleAction("remise_creation"), "Remise créée");
  assert.equal(libelleAction("remise_signee"), "Remise signée");
  assert.equal(libelleAction("logout"), "Déconnexion");
  assert.equal(libelleAction("api_vm_liste_lue"), "Liste des machines virtuelles lue");
  assert.equal(libelleAction("api_vm_sources_lues"), "Sources de machines virtuelles lues");
  assert.equal(libelleAction("api_vm_reglages_lus"), "Réglages de conservation des machines virtuelles lus");
});

test("lot 7 : duree des sortis recents en clair, simulation derivee comme les tickets", () => {
  assert.equal(libelleAction("api_parametres_accueil"), "Durée des sortis récents modifiée");
  assert.equal(libelleAction("api_parametres_accueil_simulation"), "Simulation : Durée des sortis récents modifiée");
  assert.equal(libelleAction("api_parametres_tickets"), "Paramètres des tickets modifiés");
  assert.equal(libelleAction("api_parametres_tickets_simulation"), "Simulation : Paramètres des tickets modifiés");
});

test("lot 6 : durees de previsions et de renouvellement en clair, simulation derivee", () => {
  assert.equal(libelleAction("api_parametres_previsions"), "Durées de prévisions et de statistiques modifiées");
  assert.equal(libelleAction("api_parametres_previsions_simulation"), "Simulation : Durées de prévisions et de statistiques modifiées");
  assert.equal(libelleAction("api_parametres_renouvellements"), "Durées de renouvellement modifiées");
  assert.equal(libelleAction("api_parametres_renouvellements_simulation"), "Simulation : Durées de renouvellement modifiées");
  assert.equal(libelleAction("previsions_parametres_maj"), "Durées de prévisions et de statistiques modifiées");
  assert.equal(libelleAction("renouvellements_parametres_maj"), "Durées de renouvellement modifiées");
});
