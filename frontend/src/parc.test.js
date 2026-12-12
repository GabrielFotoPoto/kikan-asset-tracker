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

// Domaine Parc (lot 5 de la charte) : libelles et mises en forme, et absence de style en ligne dans ses ecrans
// (preparation du retrait de 'unsafe-inline' de la CSP).
import { afterEach, test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { LANGUE_DEFAUT, definirLangue } from "./i18n.js";
import {
  choixStatutMateriel, HORIZONS, horizonsRenouvellement, identifiantMateriel, largeurBarre, mentionRetour, nomMateriel, situationEcheance, statutFige,
} from "./parc.js";
import { codesStatut, statut } from "./statuts.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

test("statut du formulaire : stock et réformé à la saisie, rendu gardé, affecté et non restitué figés", () => {
  assert.deepEqual(choixStatutMateriel(null), [["stock", "En stock"], ["reforme", "Réformé"]]);
  assert.deepEqual(choixStatutMateriel("stock").map(([c]) => c), ["stock", "reforme"]);
  assert.deepEqual(choixStatutMateriel("rendu").map(([c]) => c), ["rendu", "stock", "reforme"]);
  assert.deepEqual(choixStatutMateriel("affecte"), [["affecte", "Affecté"]]);
  assert.deepEqual(choixStatutMateriel("non_restitue"), [["non_restitue", "Non restitué"]]);
  assert.ok(statutFige("affecte") && statutFige("non_restitue"));
  assert.ok(!statutFige("stock") && !statutFige("rendu") && !statutFige(undefined));
});

test("nom et identifiant d'un matériel : du plus parlant au plus technique", () => {
  assert.equal(nomMateriel({ marque: "Dell", modele: "Latitude 5550", type: "PC portable" }), "Dell Latitude 5550");
  assert.equal(nomMateriel({ type: "Écran" }), "Écran");
  assert.equal(nomMateriel({}), "Matériel");
  assert.equal(identifiantMateriel({ id: 7, identifiant_interne: "PC-0001", numero_serie: "SN-1" }), "PC-0001");
  assert.equal(identifiantMateriel({ id: 7, numero_serie: "SN-1" }), "SN-1");
  assert.equal(identifiantMateriel({ id: 7 }), "n° 7");
});

test("retour en stock : date au format français, rien sans date", () => {
  assert.equal(mentionRetour("2026-03-12T09:30:00"), "Déjà remis, retour du 12/03/2026");
  assert.equal(mentionRetour("2026-03-12"), "Déjà remis, retour du 12/03/2026");
  assert.equal(mentionRetour(null), null);
  assert.equal(mentionRetour(undefined), null);
});

test("situation d'une échéance : le texte dit l'écart, le ton le renforce", () => {
  assert.deepEqual(situationEcheance({ jours: -12, situation: "en_retard" }), { libelle: "Dépassée de 12 j", ton: "danger" });
  assert.deepEqual(situationEcheance({ jours: 0, situation: "ce_mois" }), { libelle: "Aujourd'hui", ton: "attention" });
  assert.deepEqual(situationEcheance({ jours: 40, situation: "a_venir" }), { libelle: "Dans 40 j", ton: "info" });
  assert.equal(situationEcheance({ jours: 3, situation: "inconnue" }).ton, "neutre");
});

test("horizons : 5 choix au plus (contrôle segmenté), dépassées d'abord, mois croissants", () => {
  assert.ok(HORIZONS.length >= 2 && HORIZONS.length <= 5);
  const mois = HORIZONS.map(([m]) => m);
  assert.equal(mois[0], 0);
  assert.deepEqual([...mois].sort((a, b) => a - b), mois);
});

test("barre du graphique par mois : bornée entre 0 et 100, visible dès qu'un montant existe", () => {
  assert.equal(largeurBarre(500, 1000), 50);
  assert.equal(largeurBarre(1000, 1000), 100);
  assert.equal(largeurBarre(2000, 1000), 100);
  assert.equal(largeurBarre(1, 100000), 1);
  assert.equal(largeurBarre(0, 1000), 0);
  assert.equal(largeurBarre(-5, 1000), 0);
  assert.equal(largeurBarre(10, 0), 0);
  assert.equal(largeurBarre(Number.NaN, 10), 0);
});

test("statuts des besoins : libellé et ton pour chaque code, dans l'ordre du parcours", () => {
  assert.deepEqual(codesStatut("besoin"), ["demande", "en_preparation", "satisfait", "annule"]);
  assert.deepEqual(statut("besoin", "en_preparation"), { libelle: "En préparation", ton: "attention" });
  assert.deepEqual(statut("besoin", "annule"), { libelle: "Annulé", ton: "neutre" });
  assert.deepEqual(codesStatut("inconnu"), []);
});

test("en anglais, statuts, identifiants, retours, echeances et horizons passent en en-GB", () => {
  definirLangue("en");
  assert.deepEqual(choixStatutMateriel(null), [["stock", "In stock"], ["reforme", "Decommissioned"]]);
  assert.equal(nomMateriel({}), "Equipment");
  assert.equal(identifiantMateriel({ id: 7 }), "no. 7");
  assert.equal(mentionRetour("2026-03-12"), "Previously assigned, returned on 12/03/2026");
  assert.deepEqual(situationEcheance({ jours: -5, situation: "en_retard" }), { libelle: "Overdue by 5 d", ton: "danger" });
  assert.deepEqual(situationEcheance({ jours: 0, situation: "ce_mois" }), { libelle: "Today", ton: "attention" });
  assert.equal(horizonsRenouvellement()[0][1], "Overdue");
  assert.equal(statut("besoin", "annule").libelle, "Cancelled");
});

// Ecrans et composants du domaine Parc migres a la charte : aucun style en ligne (attribut style de React) ni classe
// d'avant (bouton .ghost, .danger, tuiles .tiles), pour pouvoir retirer 'unsafe-inline' de style-src a la fin du lot 5.
const ECRANS_PARC = [
  "pages/Assets.jsx", "pages/Besoins.jsx", "pages/Renouvellements.jsx", "pages/Renouveler.jsx", "pages/Previsions.jsx",
  "components/SelectionMateriel.jsx", "components/Pagination.jsx", "components/charte/Tableau.jsx",
];
const ici = dirname(fileURLToPath(import.meta.url));

for (const fichier of ECRANS_PARC) {
  test(`${fichier} : ni style en ligne ni classe d'avant`, () => {
    const source = readFileSync(join(ici, fichier), "utf-8");
    assert.ok(!/\bstyle=\{/.test(source), "attribut style={...} trouvé");
    assert.ok(!/className="[^"]*\b(ghost|danger|tiles|tile|row|check|grid)\b/.test(source), "classe d'avant trouvée");
    assert.ok(!/<button\b/.test(source), "bouton natif : utiliser le composant Bouton");
  });
}
