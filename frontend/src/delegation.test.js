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

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { aValiderVisible, instantUtc, secondesRestantes } from "./confirmations.js";
import {
  choixApresRelecture, creerGardeLectures, finsAuRechargement, genreDeFin, limiteeParLaSession, messageFin, partRestante, phraseSeuil, rapprocher, seuilFranchi, tempsRestant,
} from "./delegation.js";

const T0 = Date.parse("2026-12-11T10:00:00Z");
const apres = (secondes) => new Date(T0 + secondes * 1000).toISOString().slice(0, 19);   // heure du serveur : UTC sans fuseau
const delegation = (id, secondes, nom = "DEMO-ASSIST-RH") => ({ id, assistant: { id: 1, nom }, expire_le: apres(secondes) });

describe("seuilFranchi (critere 13 : annonces a 10, 5 et 1 minute, jamais a chaque seconde)", () => {
  it("annonce une fois au franchissement de chaque seuil", () => {
    assert.equal(seuilFranchi(601, 600), 10);
    assert.equal(seuilFranchi(301, 300), 5);
    assert.equal(seuilFranchi(61, 60), 1);
  });
  it("ne dit rien entre deux seuils ni apres l'annonce", () => {
    for (let s = 1500; s > 601; s--) assert.equal(seuilFranchi(s, s - 1), null);
    assert.equal(seuilFranchi(600, 599), null);
    assert.equal(seuilFranchi(299, 298), null);
    assert.equal(seuilFranchi(59, 58), null);
  });
  it("sur 30 minutes, exactement trois annonces", () => {
    let annonces = 0;
    for (let s = 1800; s > 0; s--) if (seuilFranchi(s, s - 1) !== null) annonces += 1;
    assert.equal(annonces, 3);
  });
  it("ne dit rien a la premiere lecture, meme sous un seuil (le message ecrit suffit)", () => {
    assert.equal(seuilFranchi(null, 200), null);
  });
  it("garde le seuil le plus urgent quand la page etait en veille", () => {
    assert.equal(seuilFranchi(700, 100), 5);
    assert.equal(seuilFranchi(700, 30), 1);
  });
  it("phrase courte, au singulier a une minute, avec le nom de l'assistant et sans code", () => {
    assert.equal(phraseSeuil(10, "DEMO-ASSIST-RH"), "Il reste 10 minutes avant la fin de la délégation de DEMO-ASSIST-RH.");
    assert.equal(phraseSeuil(1, "DEMO-ASSIST-RH"), "Il reste 1 minute avant la fin de la délégation de DEMO-ASSIST-RH.");
  });
});

describe("temps restant", () => {
  it("se lit en minutes et secondes, puis en secondes seules", () => {
    assert.equal(tempsRestant(1450), "24 min 10 s");
    assert.equal(tempsRestant(1800), "30 min 00 s");
    assert.equal(tempsRestant(45), "45 s");
    assert.equal(tempsRestant(-3), "0 s");
  });
  it("la barre suit la part des 30 minutes, bornee", () => {
    assert.equal(partRestante(1800), 100);
    assert.equal(partRestante(900), 50);
    assert.equal(partRestante(0), 0);
    assert.equal(partRestante(5000), 100);
  });
  it("une fin avant les 30 minutes pleines vient de la session", () => {
    assert.equal(limiteeParLaSession(apres(1800), T0), false);
    assert.equal(limiteeParLaSession(apres(1795), T0), false);
    assert.equal(limiteeParLaSession(apres(450), T0), true);
  });
});

describe("rapprocher (criteres 14, 15 et 16 : fin demandee, coupee par Kikan, echeance)", () => {
  it("une delegation encore lue ne produit aucune fin", () => {
    const d = delegation(1, 900);
    assert.deepEqual(rapprocher([d], [d], new Set(), T0), []);
  });
  it("fin demandee par la personne : terminee", () => {
    assert.deepEqual(rapprocher([delegation(1, 900)], [], new Set([1]), T0), [{ cle: 1, genre: "terminee", nom: "DEMO-ASSIST-RH" }]);
  });
  it("heure de fin atteinte : a pris fin, sans action de la personne", () => {
    assert.equal(genreDeFin(delegation(1, 0), false, T0), "expiree");
    assert.equal(genreDeFin(delegation(1, 10), false, T0), "expiree");   // horloge du poste en avance de quelques secondes
  });
  it("disparue avant l'heure de fin : coupee (session fermee, compte desactive, jeton revoque)", () => {
    assert.equal(genreDeFin(delegation(1, 900), false, T0), "coupee");
    assert.equal(genreDeFin(delegation(1, 60), false, T0), "coupee");
  });
  it("une fin sur deux delegations ne touche pas l'autre", () => {
    const a = delegation(1, 900, "DEMO-ASSIST-A");
    const b = delegation(2, 900, "DEMO-ASSIST-B");
    assert.deepEqual(rapprocher([a, b], [b], new Set(), T0), [{ cle: 1, genre: "coupee", nom: "DEMO-ASSIST-A" }]);
  });
});

describe("messages de fin : une phrase, jamais de nom de personne ni de contenu de demande", () => {
  it("chaque motif a un titre qui nomme l'assistant et un texte sans secret", () => {
    for (const genre of ["expiree", "coupee", "terminee"]) {
      const m = messageFin({ cle: 1, genre, nom: "DEMO-ASSIST-RH" });
      assert.match(m.titre, /DEMO-ASSIST-RH/);
      assert.doesNotMatch(`${m.titre} ${m.texte}`, /kdg_|@/);
    }
    assert.equal(messageFin({ genre: "coupee", nom: "x" }).attention, true);
    assert.match(messageFin({ genre: "coupee", nom: "x" }).titre, /a été coupée/);
    assert.match(messageFin({ genre: "expiree", nom: "x" }).titre, /a pris fin/);
  });
});

describe("entree du menu (critere 17)", () => {
  it("visible des qu'un assistant est disponible, sans demande ni delegation", () => {
    assert.equal(aValiderVisible({ en_attente: 0, delegations_actives: 0, assistants_disponibles: 1 }), true);
  });
  it("cachee sans assistant, sans demande et sans delegation", () => {
    assert.equal(aValiderVisible({ en_attente: 0, delegations_actives: 0, assistants_disponibles: 0 }), false);
    assert.equal(aValiderVisible({ en_attente: 0, delegations_actives: 0 }), false);
    assert.equal(aValiderVisible(undefined), false);
  });
});

describe("fuseau de expire_le (le serveur envoie l'heure UTC sans suffixe)", () => {
  it("une heure sans fuseau est lue en UTC, avec ou sans suffixe Z, quel que soit le fuseau du poste", () => {
    assert.equal(instantUtc("2026-12-11T10:30:00"), Date.parse("2026-12-11T10:30:00Z"));
    assert.equal(instantUtc("2026-12-11T10:30:00.250000"), Date.parse("2026-12-11T10:30:00.250Z"));
    assert.equal(instantUtc("2026-12-11T10:30:00Z"), Date.parse("2026-12-11T10:30:00Z"));
    assert.equal(secondesRestantes("2026-12-11T10:30:00", T0), 1800);
    assert.equal(secondesRestantes("2026-12-11T11:30:00+01:00", T0), 1800);
  });
  it("le temps restant ne depend pas du fuseau : le delai est une difference entre deux instants", () => {
    assert.equal(secondesRestantes(apres(1450), T0), 1450);
    assert.equal(secondesRestantes(apres(-5), T0), 0);
  });
});

describe("ecart d'horloge entre le poste et le serveur (revue de la PR 544)", () => {
  it("horloge du poste en avance de 2 minutes : pas de fausse fin de session", () => {
    assert.equal(limiteeParLaSession(apres(1800), T0 + 120 * 1000), false);
  });
  it("horloge du poste en retard de 30 s : une echeance normale reste une fin, pas une coupure", () => {
    assert.equal(genreDeFin(delegation(1, 0), false, T0 - 30 * 1000), "expiree");
  });
});

describe("choixApresRelecture (revue de la PR 544 : assistant revoque toujours selectionne)", () => {
  const liste = [{ id: 1, nom: "DEMO-A" }, { id: 2, nom: "DEMO-B" }];
  it("garde le choix s'il figure encore dans la liste", () => {
    assert.equal(choixApresRelecture(2, liste), 2);
  });
  it("oublie un assistant qui n'y figure plus, sans en choisir un autre a la place", () => {
    assert.equal(choixApresRelecture(3, liste), null);
    assert.equal(choixApresRelecture(1, []), null);
  });
});

describe("creerGardeLectures (revue de la PR 544 : reponse perimee prise pour une coupure)", () => {
  it("une reponse plus ancienne que la derniere appliquee est ignoree", () => {
    const garde = creerGardeLectures();
    const ancienne = garde.debut();
    const recente = garde.debut();
    assert.equal(garde.accepter(recente), true);
    assert.equal(garde.accepter(ancienne), false);
  });
  it("une lecture depassee par une autre encore en cours reste acceptee (serveur lent)", () => {
    const garde = creerGardeLectures();
    const premiere = garde.debut();
    garde.debut();   // la suivante est lancee avant que la premiere reponde
    assert.equal(garde.accepter(premiere), true);
  });
  it("une lecture lancee avant ou pendant une ecriture ne s'applique jamais", async () => {
    const garde = creerGardeLectures();
    const avant = garde.debut();
    let pendantLecture;
    await garde.pendant(async () => {
      pendantLecture = garde.debut();
      assert.equal(garde.accepter(pendantLecture), false);
    });
    assert.equal(garde.accepter(avant), false);
    assert.equal(garde.accepter(pendantLecture), false);
    assert.equal(garde.accepter(garde.debut()), true);
  });
  it("l'erreur d'une lecture perimee n'est pas a montrer, celle de la plus recente oui (avis Gemini)", () => {
    const garde = creerGardeLectures();
    const ancienne = garde.debut();
    const recente = garde.debut();
    garde.accepter(recente);
    assert.equal(garde.perimee(ancienne), true);
    assert.equal(garde.perimee(garde.debut()), false);
  });
  it("une ecriture en echec libere quand meme les lectures suivantes", async () => {
    const garde = creerGardeLectures();
    await assert.rejects(garde.pendant(async () => { throw new Error("refus"); }));
    assert.equal(garde.accepter(garde.debut()), true);
  });
});

describe("finsAuRechargement (critere 16 : un rechargement montre la meme fin que la page avant)", () => {
  const fin = (id, motif, secondes, assistantId = 1, nom = "DEMO-ASSIST-RH") =>
    ({ id, assistant: { id: assistantId, nom }, motif, fin_le: apres(secondes) });

  it("reprend le motif donne par le serveur, sans deviner d'apres l'horloge du poste", () => {
    assert.deepEqual(finsAuRechargement([fin(7, "expiree", -60)], []), [{ cle: 7, genre: "expiree", nom: "DEMO-ASSIST-RH" }]);
    assert.deepEqual(finsAuRechargement([fin(8, "terminee", -60)], []), [{ cle: 8, genre: "terminee", nom: "DEMO-ASSIST-RH" }]);
    assert.deepEqual(finsAuRechargement([fin(9, "coupee", -60)], []), [{ cle: 9, genre: "coupee", nom: "DEMO-ASSIST-RH" }]);
  });
  it("un motif inconnu se lit coupee (le plus prudent), jamais un texte du serveur affiche tel quel", () => {
    assert.equal(finsAuRechargement([fin(1, "<b>x</b>", -60)], [])[0].genre, "coupee");
  });
  it("ne garde que la fin la plus recente de chaque assistant", () => {
    const vues = finsAuRechargement([fin(1, "terminee", -600), fin(2, "expiree", -60), fin(3, "coupee", -300, 2, "DEMO-ASSIST-B")], []);
    assert.deepEqual(vues.map((f) => f.cle).sort(), [2, 3]);
  });
  it("rien a dire d'un assistant qui a de nouveau une delegation en cours", () => {
    const encours = { id: 9, assistant: { id: 1, nom: "DEMO-ASSIST-RH" }, expire_le: apres(900) };
    assert.deepEqual(finsAuRechargement([fin(2, "expiree", -60)], [encours]), []);
  });
  it("aucune fin recente : rien", () => {
    assert.deepEqual(finsAuRechargement([], []), []);
    assert.deepEqual(finsAuRechargement(undefined, []), []);
  });
});
