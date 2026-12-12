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

// Domaine Cycle de vie (lot 5 de la charte) : libelles et mises en forme, et absence de style en ligne dans ses ecrans
// (preparation du retrait de 'unsafe-inline' de la CSP). Donnees fictives.
import { afterEach, test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { LANGUE_DEFAUT, definirLangue } from "./i18n.js";
import {
  avancementParcours, champsCharte, declarationSignature, descriptionMateriel, documentRemise, etapesArrivee, libelleBesoin,
  libelleCharte, peutSigner, recapConstat, salariePreselectionne, texteAvancement,
} from "./cycle.js";
import { statut } from "./statuts.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

test("avancement d'un parcours : une étape sans objet ne compte pas", () => {
  const etapes = [
    { cle: "a", etat: "fait" }, { cle: "b", etat: "fait" }, { cle: "c", etat: "a_venir" }, { cle: "d", etat: "sans_objet" },
  ];
  assert.deepEqual(avancementParcours(etapes), { faites: 2, total: 3, part: 2 / 3 });
  assert.deepEqual(avancementParcours([]), { faites: 0, total: 0, part: 0 });
  assert.deepEqual(avancementParcours(null), { faites: 0, total: 0, part: 0 });
});

test("phrase d'avancement : singulier, pluriel, parcours vide", () => {
  assert.equal(texteAvancement({ faites: 0, total: 5 }), "0 étape sur 5 est faite.");
  assert.equal(texteAvancement({ faites: 1, total: 5 }), "1 étape sur 5 est faite.");
  assert.equal(texteAvancement({ faites: 4, total: 9 }), "4 étapes sur 9 sont faites.");
  assert.equal(texteAvancement({ faites: 0, total: 0 }), "Aucune étape à suivre.");
});

test("charte jointe : les champs envoyés au serveur ne changent pas", () => {
  assert.deepEqual(champsCharte("auto"), {});
  assert.deepEqual(champsCharte(""), {});
  assert.deepEqual(champsCharte("none"), { sans_charte: true });
  assert.deepEqual(champsCharte("12"), { policy_id: 12 });
  assert.equal(libelleCharte({ titre: "Charte fictive", version: "v2", portee: "globale" }), "Charte fictive v2 (globale)");
  assert.equal(libelleCharte(null), null);
});

test("besoin ouvert : quantité, type, gamme, précision et date en clair", () => {
  assert.equal(libelleBesoin({ quantite: 1, type: "PC portable" }), "1 x PC portable");
  assert.equal(
    libelleBesoin({ quantite: 2, type: "Écran", gamme: "Standard", commentaire: "bureau fictif", date_souhaitee: "2027-01-04" }),
    "2 x Écran - gamme Standard (bureau fictif) - souhaité le 04/01/2027",
  );
});

test("PDF scellé : remise et échange gardent leur adresse et leur nom de fichier", () => {
  assert.deepEqual(documentRemise({ id: 7, type: "remise" }), { chemin: "/assignments/7/document", fichier: "remise_7.pdf" });
  assert.deepEqual(documentRemise({ id: 8, type: "echange" }), { chemin: "/assignments/8/document?type=echange", fichier: "echange_8.pdf" });
});

test("Signer : seulement une remise non signée, par un rôle qui écrit, jamais un échange", () => {
  assert.equal(peutSigner({ type: "remise", date_signature: null }, true), true);
  assert.equal(peutSigner({ type: "remise", date_signature: "2026-11-30T10:00:00" }, true), false);
  assert.equal(peutSigner({ type: "echange", date_signature: null }, true), false);
  assert.equal(peutSigner({ type: "remise", date_signature: null }, false), false);
});

test("déclaration signée : restitution, remise, accès et charte", () => {
  assert.equal(declarationSignature(true, {}), "Je reconnais avoir restitué le matériel ci-dessus.");
  assert.equal(declarationSignature(false, {}), "Je reconnais avoir reçu le matériel ci-dessus.");
  assert.equal(declarationSignature(false, { charte: { id: 1 } }),
    "Je reconnais avoir reçu le matériel ci-dessus et j'accepte la charte informatique ci-dessus.");
  assert.equal(declarationSignature(false, { charte: { id: 1 }, acces_remise: { liste: [] } }),
    "Je reconnais avoir reçu le matériel ci-dessus et avoir pris connaissance des accès applicatifs qui m'ont été accordés,"
    + " et j'accepte la charte informatique ci-dessus.");
  assert.equal(declarationSignature(false, { acces_remise: { liste: [] } }),
    "Je reconnais avoir reçu le matériel ci-dessus et avoir pris connaissance des accès applicatifs qui m'ont été accordés.");
});

test("lien ?user= de la page Remises : un entier, parmi les salariés visibles, sinon ignoré", () => {
  const visibles = [{ id: 4, nom: "Fictif" }, { id: 12, nom: "Exemple" }];
  assert.equal(salariePreselectionne("12", visibles), "12");
  assert.equal(salariePreselectionne("4", visibles), "4");
  // Hors de la portee de l'appelant (absent de GET /users) : ignore.
  assert.equal(salariePreselectionne("99", visibles), null);
  // Pas un entier positif ecrit simplement : ignore, meme si la conversion retrouverait un salarie visible.
  for (const p of ["", "abc", "4.0", "04", " 4", "4 ", "-4", "0", "1e1", "0x4", "4;12", "12345678901234567"]) {
    assert.equal(salariePreselectionne(p, visibles), null, p);
  }
  assert.equal(salariePreselectionne(null, visibles), null);
  assert.equal(salariePreselectionne(undefined, visibles), null);
  assert.equal(salariePreselectionne("4", null), null);
  assert.equal(salariePreselectionne("4", []), null);
});

test("parcours d'arrivée : l'étape « Fiche créée » montre le libellé du statut, pas son code", () => {
  const etapes = [
    { cle: "fiche", titre: "Fiche créée", etat: "fait", detail: "prevu" },
    { cle: "besoins", titre: "Besoins saisis", etat: "a_faire", detail: "Aucun besoin saisi" },
  ];
  const affichees = etapesArrivee(etapes);
  assert.equal(affichees[0].detail, "Prévu");
  assert.equal(affichees[1], etapes[1]);
  assert.equal(etapes[0].detail, "prevu", "les données reçues ne sont pas modifiées");
  assert.equal(etapesArrivee([{ cle: "fiche", detail: "actif" }])[0].detail, "Actif");
  assert.equal(etapesArrivee([{ cle: "fiche", detail: "en_depart" }])[0].detail, "En départ");
  assert.equal(etapesArrivee([{ cle: "fiche", detail: "inconnu" }])[0].detail, "inconnu");
  assert.deepEqual(etapesArrivee(null), []);
});

test("constat de non-restitution : récapitulatif selon la sélection", () => {
  assert.match(recapConstat(0, 2), /^Cochez au moins un matériel/);
  assert.match(recapConstat(1, 2), /^Il restera du matériel/);
  assert.match(recapConstat(2, 2), /statut Sorti avec réserve/);
});

test("description d'un matériel et statuts du cycle de vie en libellés", () => {
  assert.equal(descriptionMateriel({ type: "PC portable", marque: "Marque fictive", modele: "M1" }), "PC portable Marque fictive M1");
  assert.equal(descriptionMateriel({}), "Matériel");
  assert.deepEqual(statut("remise", "en_cours"), { libelle: "En cours", ton: "info" });
  assert.deepEqual(statut("remise", "restitue"), { libelle: "Restituée", ton: "neutre" });
  assert.deepEqual(statut("charte", "active"), { libelle: "Active", ton: "ok" });
  assert.deepEqual(statut("charte", "archivee"), { libelle: "Archivée", ton: "neutre" });
});

test("en anglais, les libelles du cycle de vie et le pluriel 0/1 passent en en-GB", () => {
  definirLangue("en");
  assert.equal(texteAvancement({ faites: 0, total: 5 }), "0 of 5 steps are done.");
  assert.equal(texteAvancement({ faites: 1, total: 5 }), "1 of 5 step is done.");
  assert.equal(texteAvancement({ faites: 0, total: 0 }), "No steps to track.");
  assert.equal(descriptionMateriel({}), "Equipment");
  assert.equal(etapesArrivee([{ cle: "fiche", detail: "prevu" }])[0].detail, "Planned");
  assert.equal(libelleBesoin({ quantite: 1, type: "Laptop", gamme: "Standard", date_souhaitee: "2027-01-04" }),
    "1 x Laptop - Standard range - requested for 04/01/2027");
  assert.equal(declarationSignature(true, {}), "I confirm that I have returned the equipment listed above.");
  assert.equal(recapConstat(0, 2), "Select at least one item to record as unreturned.");
});

// Ecrans du domaine Cycle de vie migres a la charte : aucun style en ligne (attribut style de React) ni classe d'avant
// (bouton .ghost, .danger, mise en page .row, .grid, .check, badges .badge), pour pouvoir retirer 'unsafe-inline' de
// style-src a la fin du lot 5. Les composants partages qu'ils utilisent sont verifies aussi.
const ECRANS_CYCLE = [
  "pages/Assignments.jsx", "pages/Departures.jsx", "pages/Policies.jsx", "pages/Sign.jsx", "pages/Arrivant.jsx",
  "pages/DepartParcours.jsx", "components/EtapesParcours.jsx", "components/PolicyViewer.jsx", "components/SelectionMateriel.jsx",
];
const ici = dirname(fileURLToPath(import.meta.url));

for (const fichier of ECRANS_CYCLE) {
  test(`${fichier} : ni style en ligne ni classe d'avant`, () => {
    const source = readFileSync(join(ici, fichier), "utf-8");
    assert.ok(!/\bstyle=\{/.test(source), "attribut style={...} trouvé");
    // Classe d'avant : mot entier entre guillemets ou espaces (k-badge, k-btn-danger ne comptent pas), gabarits compris.
    assert.ok(!/className=[{`"][^"`]*(?<=["`\s])(ghost|danger|tiles|tile|row|check|grid|badge|warn|pastille|etapes|liste-simple)(?=["`\s])/.test(source),
      "classe d'avant trouvée");
    assert.ok(!/<button\b/.test(source), "bouton natif : utiliser le composant Bouton");
    assert.ok(!/ConfirmButton/.test(source), "ConfirmButton : utiliser le dialogue de suppression ou la confirmation commune");
  });
}
