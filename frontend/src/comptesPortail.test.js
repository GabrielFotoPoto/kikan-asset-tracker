/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */
import { afterEach, test } from "node:test";
import assert from "node:assert/strict";

import { raisonIgnore, trierIgnores } from "./comptesPortail.js";
import { LANGUE_DEFAUT, definirLangue, t, tn } from "./i18n.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

const conflit = { user_id: 1, raison: "Une autre modification était en cours, réessayez", code: "modification_concurrente" };
const existant = { user_id: 2, raison: "Ce salarié possède déjà un compte" };

test("lot portail : seuls les conflits d'ecriture sont a renvoyer, les autres gardent le texte actuel", () => {
  assert.deepEqual(trierIgnores([existant, conflit]), { aRenvoyer: [conflit], autres: [existant] });
  assert.deepEqual(trierIgnores([existant]), { aRenvoyer: [], autres: [existant] });
  assert.deepEqual(trierIgnores(), { aRenvoyer: [], autres: [] });
  assert.equal(tn("comptes.users.portail_ignores", 1), "1 salarié ignoré : compte déjà existant ou salarié non actif.");
});

test("lot portail : un journal occupe n'est pas un refus, ces salaries restent a renvoyer", () => {
  const occupe = { user_id: 3, raison: "Journal d'audit occupe", code: "journal_occupe" };
  assert.deepEqual(trierIgnores([existant, occupe, conflit]), { aRenvoyer: [occupe, conflit], autres: [existant] });
});

test("lot portail : la raison de l'API est affichee telle quelle en francais, traduite par son code en anglais", () => {
  assert.equal(raisonIgnore(conflit), conflit.raison);
  assert.equal(tn("comptes.users.portail_a_renvoyer", 1, { raison: raisonIgnore(conflit) }),
    "1 salarié non traité : Une autre modification était en cours, réessayez. Il reste coché : relancez la création des comptes.");
  assert.match(tn("comptes.users.portail_a_renvoyer", 2, { raison: conflit.raison }), /^2 salariés non traités .*Ils restent cochés/);

  definirLangue("en");
  assert.equal(raisonIgnore(conflit), t("erreurs.code.modification_concurrente"));
  assert.notEqual(raisonIgnore(conflit), conflit.raison);
  assert.match(tn("comptes.users.portail_a_renvoyer", 1, { raison: raisonIgnore(conflit) }),
    /^1 employee not processed: Another change .* Still selected: run the account creation again\.$/);
});
