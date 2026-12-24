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
 */

import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
import { alertesAttente } from "./auditAttente.js";
import { LANGUE_DEFAUT, definirLangue } from "./i18n.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

const DATE = "2027-01-12T09:12:00Z";
const attente = (extra = {}) => ({ en_attente: 0, plus_ancienne: null, perdues: 0, derniere_perte: null, alterees: 0, ...extra });

test("C1 : rien a signaler, aucun bandeau", () => {
  assert.deepEqual(alertesAttente(attente()), []);
  assert.deepEqual(alertesAttente(undefined), []);
});

test("C2 : entrees en attente, bandeau d'information avec nombre, date UTC et conduite a tenir", () => {
  const [bandeau, ...autres] = alertesAttente(attente({ en_attente: 9, plus_ancienne: DATE }));
  assert.equal(autres.length, 0);
  assert.equal(bandeau.ton, "info");
  assert.equal(bandeau.role, "status");
  assert.equal(bandeau.titre, "9 entrées en attente d'écriture dans le journal");
  assert.equal(bandeau.texte, "La plus ancienne date du 12/01/2027 à 09:12 UTC. Ces entrées ne sont pas perdues : elles seront écrites avec leur date d'origine.");
  assert.equal(bandeau.aFaire, "À faire : cliquer sur «\u00a0Vérifier la chaîne\u00a0» dans une minute. Si le nombre ne baisse pas après 10 minutes, regarder les journaux du serveur (cause possible : un import, une purge ou une session de base restée ouverte).");
  assert.equal(bandeau.note, null);
});

test("C2 : au singulier, et sans phrase de date quand la date est illisible", () => {
  const [une] = alertesAttente(attente({ en_attente: 1, plus_ancienne: DATE }));
  assert.equal(une.titre, "1 entrée en attente d'écriture dans le journal");
  assert.equal(une.texte, "Elle date du 12/01/2027 à 09:12 UTC. Cette entrée n'est pas perdue : elle sera écrite avec sa date d'origine.");
  const [sansDate] = alertesAttente(attente({ en_attente: 2 }));
  assert.equal(sansDate.texte, "Ces entrées ne sont pas perdues : elles seront écrites avec leur date d'origine.");
});

test("C3 : entrees perdues, bandeau de danger avec nombre, derniere perte et file a zero", () => {
  const [bandeau] = alertesAttente(attente({ perdues: 2, derniere_perte: "2027-01-12T03:41:00Z" }));
  assert.equal(bandeau.ton, "danger");
  assert.equal(bandeau.role, "alert");
  assert.equal(bandeau.titre, "2 entrées du journal d'audit sont perdues");
  assert.equal(bandeau.texte, "Dernière perte le 12/01/2027 à 03:41 UTC : écriture impossible dans la base de données. Leur contenu ne peut pas être retrouvé. Compteur depuis le dernier démarrage de l'application.");
  assert.equal(bandeau.aFaire, "À faire : noter la période, vérifier la santé de la base et les journaux du serveur à cette heure, puis informer le responsable de la sécurité. Dès que l'écriture redevient possible, le journal reçoit une entrée «\u00a0audit_perte\u00a0» avec le nombre, sauf si l'application redémarre avant.");
  assert.equal(bandeau.note, "En attente d'écriture : 0.");
  const [une] = alertesAttente(attente({ perdues: 1, derniere_perte: DATE }));
  assert.equal(une.titre, "1 entrée du journal d'audit est perdue");
  assert.match(une.texte, /Son contenu ne peut pas être retrouvé\./);
});

test("C4 : lignes modifiees en base, bandeau de danger", () => {
  const [bandeau] = alertesAttente(attente({ alterees: 3 }));
  assert.equal(bandeau.role, "alert");
  assert.equal(bandeau.titre, "3 lignes en attente ont été modifiées en base");
  assert.equal(bandeau.texte, "Elles ne sont pas écrites dans le journal. Le journal garde une entrée «\u00a0audit_attente_alteree\u00a0» pour chacune.");
  assert.equal(bandeau.aFaire, "À faire : vérifier qui a accès à la base de données, puis prévenir le responsable de la sécurité.");
  const [une] = alertesAttente(attente({ alterees: 1 }));
  assert.equal(une.titre, "1 ligne en attente a été modifiée en base");
  assert.equal(une.texte, "Elle n'est pas écrite dans le journal. Le journal garde une entrée «\u00a0audit_attente_alteree\u00a0».");
});

test("C5 : un bandeau par cause, pertes puis lignes modifiees puis attente, et le nombre en attente une seule fois", () => {
  const bandeaux = alertesAttente(attente({ en_attente: 4, plus_ancienne: DATE, perdues: 2, derniere_perte: DATE, alterees: 1 }));
  assert.deepEqual(bandeaux.map((b) => b.cle), ["perdues", "alterees", "attente"]);
  assert.equal(bandeaux[0].note, null);
  assert.deepEqual(bandeaux.map((b) => b.ton), ["danger", "danger", "info"]);
});

test("anglais : les trois bandeaux passent en anglais, la date reste en UTC", () => {
  definirLangue("en");
  const bandeaux = alertesAttente(attente({ en_attente: 4, plus_ancienne: DATE, perdues: 1, derniere_perte: DATE, alterees: 2 }));
  assert.deepEqual(bandeaux.map((b) => b.titre), [
    "1 audit log entry is lost", "2 pending rows were modified in the database", "4 entries waiting to be written to the log",
  ]);
  assert.match(bandeaux[2].texte, /12\/01\/2027 at 09:12 UTC\. These entries are not lost: they will be written/);
  assert.equal(alertesAttente(attente({ perdues: 2, derniere_perte: DATE }))[0].note, "Waiting to be written: 0.");
});

const DATES_REFUSEES = [["nulle", null], ["absente", undefined], ["texte quelconque", "hier soir"],
  ["decalage +02:00", "2027-01-12T11:12:00+02:00"]];

for (const [cas, valeur] of DATES_REFUSEES) {
  test(`date ${cas} : les bandeaux s'affichent sans date, jamais d'erreur`, () => {
    const [pertes, file] = alertesAttente(attente({ perdues: 2, derniere_perte: valeur, en_attente: 3, plus_ancienne: valeur }));
    assert.equal(pertes.texte, "Dernière perte : écriture impossible dans la base de données. Leur contenu ne peut pas être retrouvé. Compteur depuis le dernier démarrage de l'application.");
    assert.equal(file.texte, "Ces entrées ne sont pas perdues : elles seront écrites avec leur date d'origine.");
    definirLangue("en");
    const [anglais] = alertesAttente(attente({ perdues: 1, derniere_perte: valeur }));
    assert.equal(anglais.texte, "Last loss: unable to write to the database. Its content cannot be recovered. Counter since the application last started.");
  });
}

test("date avec fraction de seconde : lue comme une date UTC", () => {
  const fraction = "2027-01-12T09:12:00.123456Z";
  const [pertes, file] = alertesAttente(attente({ perdues: 1, derniere_perte: fraction, en_attente: 1, plus_ancienne: fraction }));
  assert.match(pertes.texte, /^Dernière perte le 12\/01\/2027 à 09:12 UTC : /);
  assert.match(file.texte, /^Elle date du 12\/01\/2027 à 09:12 UTC\. /);
});
