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
import {
  aValiderVisible, compteARebours, empreinteLisible, estModification, etatCarte, instantUtc, libelleBouton, libelleOuvrir,
  lienReference, ligneAuditAlerte, listeADiminue, secondesRestantes, separerChamps, statutAffiche, texteRecu, titreIgnorees, valeurAffichee,
} from "./confirmations.js";

const T0 = Date.parse("2026-11-29T13:02:11Z");

describe("libelleBouton", () => {
  it("le libelle dit l'effet, jamais OK", () => {
    assert.equal(libelleBouton("users.creer"), "Valider et creer le salarie");
    assert.equal(libelleBouton("users.completer"), "Valider et completer la fiche");
    assert.equal(libelleBouton("assets.creer"), "Valider et creer le materiel");
    assert.equal(libelleBouton("assets.modifier"), "Valider et modifier le materiel");
    assert.equal(libelleBouton("users.lier"), "Valider et lier la fiche salarie");
    assert.equal(libelleBouton("assets.lier"), "Valider et lier le materiel");
    assert.equal(libelleBouton("inconnue"), "Valider et enregistrer");
  });
});

describe("etatCarte", () => {
  it("tout etat termine dit que rien n'a ete ecrit, sauf la validation", () => {
    for (const s of ["refusee", "expiree", "annulee"]) assert.match(etatCarte(s).texte, /Rien n'a ete ecrit/);
    assert.doesNotMatch(etatCarte("validee").texte, /Rien n'a ete ecrit/);
  });
  it("annulee : message selon le motif, avec l'action suivante", () => {
    assert.match(etatCarte("annulee", "empreinte_differente").texte, /contenu a change/);
    assert.match(etatCarte("annulee", "remplacee").texte, /remplacee par une demande corrigee/);
    assert.match(etatCarte("annulee", "droit_retire").texte, /plus le droit/);
    assert.match(etatCarte("annulee", "motif_inconnu").texte, /annulee/);
  });
  it("aucun jargon technique dans les titres", () => {
    for (const s of ["en_attente", "validee", "refusee", "expiree", "annulee"]) {
      assert.doesNotMatch(etatCarte(s).titre, /empreinte|409|410|jti/i);
    }
  });
});

describe("compte a rebours", () => {
  it("secondes restantes depuis un horodatage UTC sans fuseau", () => {
    assert.equal(secondesRestantes("2026-11-29T13:07:11", T0), 300);
    assert.equal(secondesRestantes("2026-11-29 13:07:11.5", T0), 300);
    assert.equal(secondesRestantes("2026-11-29T13:00:00", T0), 0);
    assert.equal(secondesRestantes(null, T0), 0);
  });
  it("format M:SS", () => {
    assert.equal(compteARebours(300), "5:00");
    assert.equal(compteARebours(59), "0:59");
    assert.equal(compteARebours(-3), "0:00");
  });
  it("une demande en attente arrivee a echeance est montree expiree, les autres statuts ne changent pas", () => {
    assert.equal(statutAffiche("en_attente", "2026-11-29T13:07:11", T0), "en_attente");
    assert.equal(statutAffiche("en_attente", "2026-11-29T13:07:11", T0 + 300000), "expiree");
    assert.equal(statutAffiche("validee", "2026-11-29T13:07:11", T0 + 999999), "validee");
  });
  it("instantUtc accepte un fuseau explicite", () => {
    assert.equal(instantUtc("2026-11-29T13:02:11+00:00"), T0);
    assert.ok(Number.isNaN(instantUtc("")));
  });
});

describe("recapitulatif", () => {
  const creation = [{ champ: "nom", libelle: "Nom", valeur: "Fictif" }, { champ: "email", libelle: "E-mail", valeur: null }];
  const modif = [
    { champ: "nom", libelle: "Nom", valeur: "Fictif", avant: "Fictif" },
    { champ: "service", libelle: "Service", valeur: "Logistique", avant: null },
    { champ: "email", libelle: "E-mail", valeur: null, avant: null },
  ];
  it("creation : pas de colonne avant ; modification : colonne avant", () => {
    assert.equal(estModification(creation), false);
    assert.equal(estModification(modif), true);
    assert.equal(estModification(null), false);
  });
  it("modification : champs changes d'un cote, inchanges de l'autre", () => {
    const { changes, inchanges } = separerChamps(modif);
    assert.deepEqual(changes.map((l) => l.champ), ["service"]);
    assert.deepEqual(inchanges.map((l) => l.champ), ["nom", "email"]);
  });
  it("modification : une valeur proposee non ecrite (deja renseignee) n'est ni un changement ni un inchange muet", () => {
    const lier = [
      { champ: "id_externe", libelle: "Identifiant externe", valeur: "E1", avant: null },
      { champ: "email", libelle: "E-mail", valeur: "lea@exemple.test", avant: "lea@exemple.test", ignoree: true, propose: "autre@exemple.test" },
      { champ: "nom", libelle: "Nom", valeur: "Fictif", avant: "Fictif" },
    ];
    const { changes, ignorees, inchanges } = separerChamps(lier);
    assert.deepEqual(changes.map((l) => l.champ), ["id_externe"]);
    assert.deepEqual(ignorees.map((l) => l.champ), ["email"]);
    assert.deepEqual(inchanges.map((l) => l.champ), ["nom"]);
  });
  it("motif d'une valeur ignoree selon l'operation", () => {
    assert.match(titreIgnorees("assets.lier"), /lie sans modification/);
    assert.match(titreIgnorees("users.lier"), /deja renseigne/);
    assert.match(titreIgnorees("users.completer"), /deja renseigne/);
  });
});

describe("recu", () => {
  it("texte et lien sans donnee personnelle dans l'adresse", () => {
    assert.equal(texteRecu("users.creer", "cree", "417"), "Salarie cree : reference Kikan 417.");
    assert.deepEqual(lienReference("users.creer", "417"), { to: "/arrivee/417", texte: "Ouvrir le parcours d'arrivee" });
    assert.deepEqual(lienReference("assets.modifier", "12"), { to: "/materiel?asset=12", texte: "Ouvrir la fiche du materiel" });
    assert.equal(lienReference("users.completer", "417").to, "/utilisateurs");
    assert.equal(lienReference("users.creer", null), null);
  });
  it("empreinte complete groupee par 4", () => {
    assert.equal(empreinteLisible("3f9a1c427be0"), "3f9a 1c42 7be0");
  });
});

describe("menu et journal", () => {
  it("entree A valider : seulement avec une demande en attente ou une delegation active", () => {
    assert.equal(aValiderVisible({ en_attente: 0, delegations_actives: 0 }), false);
    assert.equal(aValiderVisible({ en_attente: 2, delegations_actives: 0 }), true);
    assert.equal(aValiderVisible({ en_attente: 0, delegations_actives: 1 }), true);
    assert.equal(aValiderVisible(undefined), false);
  });
  it("ligne rouge : tentative refusee ou demande signalee", () => {
    assert.equal(ligneAuditAlerte({ status: 404, action: "confirmation_acces_refuse" }), true);
    assert.equal(ligneAuditAlerte({ status: 200, action: "confirmation_signalee" }), true);
    assert.equal(ligneAuditAlerte({ status: 200, action: "confirmation_validee" }), false);
    assert.equal(ligneAuditAlerte({ status: null, action: "login" }), false);
  });
});

describe("etatCarte : classes du bandeau (contraste, relecture 0c-2)", () => {
  it("jamais un badge generique, une classe distincte par etat (refusee comprise)", () => {
    const etats = ["en_attente", "validee", "refusee", "expiree", "annulee"];
    const classes = etats.map((s) => etatCarte(s).classe);
    for (const c of classes) {
      assert.match(c, /^etat-carte /);
      assert.doesNotMatch(c, /\bbadge\b/);
    }
    assert.equal(new Set(classes).size, etats.length);
    assert.equal(etatCarte("refusee").classe, "etat-carte refusee");
    assert.equal(etatCarte("bizarre").classe, "etat-carte");
  });
});

describe("listeADiminue (compteur A valider)", () => {
  it("relire le compteur quand une demande quitte la liste, pas au premier affichage ni si elle grandit", () => {
    assert.equal(listeADiminue(null, 0), false);
    assert.equal(listeADiminue(undefined, 2), false);
    assert.equal(listeADiminue(2, 1), true);
    assert.equal(listeADiminue(1, 0), true);
    assert.equal(listeADiminue(1, 1), false);
    assert.equal(listeADiminue(1, 2), false);
  });
});

describe("libelleOuvrir", () => {
  it("numero et operation, commence par le texte visible (WCAG 2.5.3), sans donnee du salarie", () => {
    const l = libelleOuvrir({ numero: "CF-12", libelle: "Creation d'un salarie", recapitulatif: [{ valeur: "Dupont" }] });
    assert.equal(l, "Ouvrir la demande CF-12 : Creation d'un salarie");
    assert.doesNotMatch(l, /Dupont/);
  });
});

describe("valeurAffichee (isolation BiDi, relecture Gemini-Neon de 0c-1)", () => {
  it("un forcage droite-a-gauche (U+202E) devient visible : l'adresse ne peut pas etre retournee a l'ecran", () => {
    const piege = "lea@exemple.test\u202Etset.elpmexe@ael";
    const v = valeurAffichee(piege);
    assert.equal(v, "lea@exemple.test[U+202E]tset.elpmexe@ael");
    assert.doesNotMatch(v, /\u202E/);
  });
  it("sauts de ligne, tabulation et controles : aucune fausse ligne possible", () => {
    const v = valeurAffichee("SN-123\nNumero de serie\tSN-999\r\u0000\u0085\u2028");
    assert.equal(v, "SN-123[U+000A]Numero de serie[U+0009]SN-999[U+000D][U+0000][U+0085][U+2028]");
    assert.doesNotMatch(v, /[\n\r\t\u0000\u0085\u2028]/);
  });
  it("tous les controles de sens et caracteres sans chasse sont rendus visibles", () => {
    for (const c of ["\u200B", "\u200C", "\u200D", "\u200E", "\u200F", "\u061C", "\u202A", "\u202B", "\u202C", "\u202D",
      "\u2066", "\u2067", "\u2068", "\u2069", "\u2060", "\uFEFF", "\u2029"]) {
      assert.match(valeurAffichee(`a${c}b`), /^a\[U\+[0-9A-F]{4}\]b$/, c.codePointAt(0).toString(16));
    }
  });
  it("texte ordinaire inchange, accents et ecritures droite-a-gauche legitimes compris", () => {
    for (const t of ["Dupont", "Ecran 27 pouces", "Hélène Œuvre", "\u0645\u062D\u0645\u062F", "2027-01-04"]) assert.equal(valeurAffichee(t), t);
    assert.equal(valeurAffichee(42), "42");
  });
});
