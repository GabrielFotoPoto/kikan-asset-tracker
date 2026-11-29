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
import { BOM_UTF8, nomServi, octetsEnBase64 } from "./fichiers.js";

// Donnees fictives ; accents ecrits en octets pour garder ce fichier en ASCII.
const OPERATEUR_CP1252 = [0x4f, 0x70, 0xe9, 0x72, 0x61, 0x74, 0x65, 0x75, 0x72]; // "Operateur", e accent aigu en Windows-1252
const BOM_UTF8_OCTETS = [0xef, 0xbb, 0xbf];

describe("octetsEnBase64", () => {
  it("transmet les octets Windows-1252 sans les decoder", () => {
    const b64 = octetsEnBase64(new Uint8Array(OPERATEUR_CP1252).buffer);
    assert.deepEqual([...Buffer.from(b64, "base64")], OPERATEUR_CP1252);
  });

  it("garde le BOM UTF-8 (le serveur le retire)", () => {
    assert.deepEqual([...Buffer.from(octetsEnBase64(new Uint8Array([...BOM_UTF8_OCTETS, 0x41])), "base64")], [...BOM_UTF8_OCTETS, 0x41]);
  });

  it("fichier vide et fichier plus grand qu'une tranche", () => {
    assert.equal(octetsEnBase64(new ArrayBuffer(0)), "");
    const grand = new Uint8Array(100_000).map((_, i) => i % 256);
    assert.deepEqual(Buffer.from(octetsEnBase64(grand), "base64"), Buffer.from(grand));
  });
});

describe("BOM_UTF8", () => {
  it("encode en EF BB BF, ce qu'Excel reconnait", () => {
    assert.deepEqual([...new TextEncoder().encode(BOM_UTF8)], BOM_UTF8_OCTETS);
  });
});

describe("nomServi (en-tete Content-Disposition)", () => {
  it("prend le nom exact en UTF-8 quand il est donne", () => {
    assert.equal(nomServi("attachment; filename=\"Facture ete.pdf\"; filename*=UTF-8''Facture%20%C3%A9t%C3%A9.pdf"), "Facture " + "\u00e9t\u00e9" + ".pdf");
  });
  it("garde le repli ASCII sans nom exact", () => {
    assert.equal(nomServi('attachment; filename="kikan-acces-2026-11-29.csv"'), "kikan-acces-2026-11-29.csv");
  });
  it("garde le repli si le nom exact est mal encode", () => {
    assert.equal(nomServi("attachment; filename=\"a_.pdf\"; filename*=UTF-8''a%E9%.pdf"), "a_.pdf");
  });
  it("null sans en-tete ou sans nom", () => {
    assert.equal(nomServi(null), null);
    assert.equal(nomServi("inline"), null);
  });
});
