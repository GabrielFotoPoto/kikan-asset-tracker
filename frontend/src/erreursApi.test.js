/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 * Licence GPLv3 (voir LICENSE).
 */

// Erreurs 422 rendues lisibles et reliees au champ (lot P5-c, fiche P5-7 #166, RGAA 11.11) :
// errorText transforme une liste d'erreurs Pydantic en phrases en francais nommant le champ,
// sans jamais relire l'entree "input" (donnee saisie, mot de passe) ; champErreur renvoie le
// premier champ identifiable pour le focus. Aucun objet n'est jamais retourne tel quel.
import { afterEach, test } from "node:test";
import assert from "node:assert/strict";

import { LIBELLES_CHAMPS, champErreur, errorText } from "./api.js";
import { LANGUE_DEFAUT, definirLangue } from "./i18n.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

const exJson = (detail, extra = {}) => new Error(JSON.stringify({ detail, ...extra }));

test("un detail chaine (message serveur en francais) est repris tel quel", () => {
  assert.equal(errorText(exJson("Session expirée, reconnectez-vous.")), "Session expirée, reconnectez-vous.");
  assert.equal(errorText(new Error("Erreur 500")), "Erreur 500");
});

test("un 422 value_error perd son préfixe anglais ; le libelle du champ n'est pas double", () => {
  const ex = exJson([{
    loc: ["body", "username"],
    msg: "Value error, Identifiant invalide : 3 à 64 caractères, minuscules, chiffres et . _ - @",
    type: "value_error",
  }]);
  const m = errorText(ex);
  // Le message serveur commence deja par « Identifiant » : le libelle n'est pas prefixe une seconde fois.
  assert.equal(m, "Identifiant invalide : 3 à 64 caractères, minuscules, chiffres et . _ - @.");
  assert.doesNotMatch(m, /Identifiant : Identifiant/);
  assert.doesNotMatch(m, /Value error/);
  assert.doesNotMatch(m, /[{}]/);
});

test("les types Pydantic courants sont traduits avec leur contexte numérique", () => {
  assert.equal(
    errorText(exJson([{ loc: ["body", "username"], msg: "Field required", type: "missing" }])),
    "Identifiant : champ obligatoire.",
  );
  assert.equal(
    errorText(exJson([{ loc: ["body", "password"], msg: "String should have at least 12 characters", type: "string_too_short", ctx: { min_length: 12 } }])),
    "Mot de passe : doit contenir au moins 12 caractères.",
  );
  assert.equal(
    errorText(exJson([{ loc: ["body", "nom_affiche"], msg: "String should have at most 120 characters", type: "string_too_long", ctx: { max_length: 120 } }])),
    "Nom de la personne : doit contenir au plus 120 caractères.",
  );
  assert.equal(
    errorText(exJson([{ loc: ["body", "email"], msg: "String should match pattern", type: "string_pattern_mismatch", ctx: { pattern: "^[^@]+@[^@]+$" } }])),
    "E-mail : n'est pas au format attendu.",
  );
  assert.equal(
    errorText(exJson([{ loc: ["body", "limit"], msg: "Input should be a valid integer", type: "int_parsing" }])),
    "Doit être un nombre entier.",
  );
  assert.equal(
    errorText(exJson([{ loc: ["body", "limit"], msg: "Input should be greater than or equal to 1", type: "greater_than_equal", ctx: { ge: 1 } }])),
    "Doit être supérieur ou égal à 1.",
  );
});

test("un ctx absent ou incomplet ne produit jamais « undefined » dans la phrase", () => {
  // Sans ctx (ou ctx non numérique), la phrase reste lisible : jamais « au moins undefined caractères ».
  for (const [type, attendu] of [
    ["string_too_short", "Mot de passe : est trop court."],
    ["string_too_long", "Mot de passe : est trop long."],
    ["greater_than_equal", "Mot de passe : doit être supérieur ou égal à un nombre."],
    ["greater_than", "Mot de passe : doit être supérieur à un nombre."],
    ["less_than_equal", "Mot de passe : doit être inférieur ou égal à un nombre."],
    ["less_than", "Mot de passe : doit être inférieur à un nombre."],
  ]) {
    const sansCtx = errorText(exJson([{ loc: ["body", "password"], msg: "x", type }]));
    assert.equal(sansCtx, attendu);
    assert.doesNotMatch(sansCtx, /undefined/);
    const ctxInerte = errorText(exJson([{ loc: ["body", "password"], msg: "x", type, ctx: { min_length: "12" } }]));
    assert.doesNotMatch(ctxInerte, /undefined/);
  }
});

test("la valeur saisie (input) n'est jamais restituee, meme avec un faux mot de passe", () => {
  const ex = exJson([{
    loc: ["body", "password"],
    msg: "Value error, Mot de passe trop faible",
    type: "value_error",
    input: "FAUX-MOT-DE-PASSE-123",
  }]);
  const m = errorText(ex);
  assert.doesNotMatch(m, /FAUX-MOT-DE-PASSE-123/);
  // Le message serveur nomme deja le champ : pas de double « Mot de passe : Mot de passe ... ».
  assert.equal(m, "Mot de passe trop faible.");
});

test("un detail ni chaine ni liste connue donne le message générique, jamais un objet", () => {
  for (const detail of [{ code: "interne" }, 42, null, [{ loc: ["body"], msg: "?", type: "type_inconnu_xyz" }]]) {
    const m = errorText(exJson(detail));
    assert.equal(typeof m, "string");
    assert.equal(m, "La saisie est refusée, vérifiez les champs.");
  }
});

test("champErreur renvoie le premier champ identifiable de la liste", () => {
  assert.equal(champErreur(exJson([{ loc: ["body", "username"], msg: "x", type: "value_error" }])), "username");
  assert.equal(champErreur(exJson([{ loc: ["body"], msg: "x", type: "value_error" }, { loc: ["body", "email"], msg: "y", type: "missing" }])), "email");
  assert.equal(champErreur(exJson("texte")), null);
  assert.equal(champErreur(exJson([{ loc: ["body"], msg: "x", type: "value_error" }])), null);
  assert.equal(champErreur(new Error("pas du JSON")), null);
});

test("critere 11 : en anglais, un code enregistre affiche sa traduction anglaise", () => {
  const ex = exJson("Droits insuffisants", { code: "droits_insuffisants" });
  // En francais, le detail serveur reste inchange octet pour octet.
  assert.equal(errorText(ex), "Droits insuffisants");
  definirLangue("en");
  assert.equal(errorText(ex), "Insufficient permissions");
});

test("critere 13 : un code absent du dictionnaire ou herite d'Object retombe sur le detail francais", () => {
  definirLangue("en");
  for (const code of ["code_inexistant_xyz", "", "constructor", "__proto__", "toString"]) {
    assert.equal(
      errorText(exJson("Message français du serveur", { code })),
      "Message français du serveur",
      `code=${code}`,
    );
  }
});

test("422 Pydantic et LIBELLES_CHAMPS sont traduits en anglais britannique (en-GB)", () => {
  definirLangue("en");
  assert.equal(LIBELLES_CHAMPS.matricule, "Employee ID");
  assert.equal(LIBELLES_CHAMPS.service, "Department");
  assert.equal(LIBELLES_CHAMPS.marque, "Make");
  assert.equal(
    errorText(exJson([{ loc: ["body", "username"], msg: "Field required", type: "missing" }])),
    "Username: required field.",
  );
  assert.equal(
    errorText(exJson([{ loc: ["body", "password"], msg: "String should have at least 12 characters", type: "string_too_short", ctx: { min_length: 12 } }])),
    "Password: must contain at least 12 characters.",
  );
  assert.equal(
    errorText(exJson([{ loc: ["body", "email"], msg: "String should match pattern", type: "string_pattern_mismatch" }])),
    "Email: is not in the expected format.",
  );
  assert.equal(
    errorText(exJson([{ loc: ["body", "limit"], msg: "Input should be greater than or equal to 1", type: "greater_than_equal", ctx: { ge: 1 } }])),
    "Must be greater than or equal to 1.",
  );
  assert.equal(
    errorText(exJson({ inconnu: true })),
    "The input was rejected. Check the fields.",
  );
});

test("lot L15 : codes authentification, droits, confirmations et RGPD en fr et en-GB", () => {
  const cas = [
    ["Identifiants invalides", "identifiants_invalides", "Invalid credentials"],
    [
      "Lien invalide ou expiré : refaites une demande de réinitialisation",
      "lien_reinitialisation_invalide",
      "Invalid or expired link: request a new password reset",
    ],
    ["Entité hors de votre périmètre", "entite_hors_perimetre", "Entity outside your scope"],
    [
      "Cette demande a expiré : demandez à l'assistant de la préparer à nouveau",
      "confirmation_expiree",
      "This request has expired: ask the assistant to prepare it again",
    ],
    [
      "Les pièces jointes en quarantaine ne peuvent pas être restaurées",
      "rgpd_quarantaine_non_restaurable",
      "Quarantined attachments cannot be restored",
    ],
  ];
  for (const [fr, code] of cas) {
    assert.equal(errorText(exJson(fr, { code })), fr);
  }
  definirLangue("en");
  for (const [fr, code, en] of cas) {
    assert.equal(errorText(exJson(fr, { code })), en);
  }
});

test("sprint S6 : 503 lecture_non_tracee (dossier securite) en fr et en-GB", () => {
  const fr = "Journal d'audit occupé : la donnée n'a pas été rendue, réessayez dans quelques instants";
  const en = "The audit log is busy: the data was not returned, try again in a few moments";
  assert.equal(errorText(exJson(fr, { code: "lecture_non_tracee" })), fr);
  definirLangue("en");
  assert.equal(errorText(exJson(fr, { code: "lecture_non_tracee" })), en);
});

