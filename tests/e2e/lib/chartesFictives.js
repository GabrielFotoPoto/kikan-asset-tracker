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

// Chartes fictives des tests navigateur (aucune dependance) : un PDF dont chaque page porte une phrase DEMO-*, un PDF sans
// couche texte (page dessinee seulement) et un document Word minimal avec liste et tableau.
import { crc32, deflateRawSync } from "node:zlib";
import { expect } from "@playwright/test";

const ENTETES = { "X-Kikan-Request": "1" };
const echapper = (t) => t.replace(/\\/g, "\\\\").replace(/\(/g, "\\(").replace(/\)/g, "\\)");

// `pages` : une liste de lignes par page, ou null pour une page sans texte (un rectangle plein).
export function pdfFictif(pages) {
  const objets = [];
  const ajouter = (corps) => objets.push(corps);
  ajouter("<< /Type /Catalog /Pages 2 0 R >>");
  ajouter(`<< /Type /Pages /Kids [${pages.map((_, i) => `${5 + 2 * i} 0 R`).join(" ")}] /Count ${pages.length} >>`);
  ajouter("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>");
  pages.forEach((lignes, i) => {
    const flux = lignes === null
      ? "0.8 0.2 0.2 rg 100 600 200 120 re f"
      : `BT /F1 14 Tf 72 760 Td 18 TL ${lignes.map((l) => `(${echapper(l)}) Tj T*`).join(" ")} ET`;
    ajouter(`<< /Length ${flux.length} >>\nstream\n${flux}\nendstream`);
    ajouter(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents ${4 + 2 * i} 0 R >>`);
  });
  let sortie = "%PDF-1.4\n";
  const positions = [];
  objets.forEach((corps, i) => {
    positions.push(sortie.length);
    sortie += `${i + 1} 0 obj\n${corps}\nendobj\n`;
  });
  const debutXref = sortie.length;
  sortie += `xref\n0 ${objets.length + 1}\n0000000000 65535 f \n`;
  positions.forEach((p) => { sortie += `${String(p).padStart(10, "0")} 00000 n \n`; });
  sortie += `trailer\n<< /Size ${objets.length + 1} /Root 1 0 R >>\nstartxref\n${debutXref}\n%%EOF\n`;
  return Buffer.from(sortie, "latin1");
}

function zip(fichiers) {
  const locaux = [];
  const centraux = [];
  let decalage = 0;
  for (const [nom, contenu] of Object.entries(fichiers)) {
    const donnees = Buffer.from(contenu, "utf8");
    const compresse = deflateRawSync(donnees);
    const nomBuf = Buffer.from(nom, "utf8");
    const entete = Buffer.alloc(30);
    entete.writeUInt32LE(0x04034b50, 0); entete.writeUInt16LE(20, 4); entete.writeUInt16LE(0, 6); entete.writeUInt16LE(8, 8);
    entete.writeUInt32LE(crc32(donnees), 14); entete.writeUInt32LE(compresse.length, 18); entete.writeUInt32LE(donnees.length, 22);
    entete.writeUInt16LE(nomBuf.length, 26);
    locaux.push(entete, nomBuf, compresse);
    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0); central.writeUInt16LE(20, 4); central.writeUInt16LE(20, 6); central.writeUInt16LE(8, 10);
    central.writeUInt32LE(crc32(donnees), 16); central.writeUInt32LE(compresse.length, 20); central.writeUInt32LE(donnees.length, 24);
    central.writeUInt16LE(nomBuf.length, 28); central.writeUInt32LE(decalage, 42);
    centraux.push(central, nomBuf);
    decalage += 30 + nomBuf.length + compresse.length;
  }
  const dirCentral = Buffer.concat(centraux);
  const fin = Buffer.alloc(22);
  fin.writeUInt32LE(0x06054b50, 0); fin.writeUInt16LE(centraux.length / 2, 8); fin.writeUInt16LE(centraux.length / 2, 10);
  fin.writeUInt32LE(dirCentral.length, 12); fin.writeUInt32LE(decalage, 16);
  return Buffer.concat([...locaux, dirCentral, fin]);
}

// Document Word minimal : deux phrases, deux elements de liste (puces en texte) et un tableau a une ligne.
export function docxFictif({ alpha, beta, item, cellule }) {
  const p = (t) => `<w:p><w:r><w:t xml:space="preserve">${t}</w:t></w:r></w:p>`;
  const corps = p(alpha) + p(`- ${item}`) + p(`- ${item}-DEUX`)
    + `<w:tbl><w:tr><w:tc>${p(cellule)}</w:tc><w:tc>${p(`${cellule}-B`)}</w:tc></w:tr></w:tbl>` + p(beta);
  const ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"';
  const rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
  return zip({
    "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      + '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
      + '<Default Extension="xml" ContentType="application/xml"/>'
      + '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
    "_rels/.rels": `<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="${rel}/officeDocument" Target="word/document.xml"/></Relationships>`,
    "word/document.xml": `<?xml version="1.0" encoding="UTF-8"?><w:document ${ns}><w:body>${corps}</w:body></w:document>`,
    "word/_rels/document.xml.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"></Relationships>',
  });
}

export const TYPES = {
  pdf: "application/pdf",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
};

// Depose une charte par l'API (memes cookies que la page) et rend la fiche renvoyee, avertissement de depot compris.
export async function deposerCharte(request, { entiteId, nom, type, contenu, titre }) {
  const r = await request.post("/api/policies", {
    headers: ENTETES,
    multipart: { titre, entite_id: String(entiteId), file: { name: nom, mimeType: type, buffer: contenu } },
  });
  expect(r.status(), `POST /policies ${nom}`).toBe(201);
  return r.json();
}
