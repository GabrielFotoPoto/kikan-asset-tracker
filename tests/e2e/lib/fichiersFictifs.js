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

// Fabriques de fichiers fictifs pour les tests E2E (lot P5-1) : un PDF minimal avec couche texte (ou sans),
// et un document Word minimal (ZIP stocke, sans compression). Contenus DEMO-* uniquement, aucune donnee reelle.

function echapperPdf(t) {
  return t.replace(/[\\()]/g, "\\$&");
}

// PDF d'une page par element de `textes` (string = texte imprime, null = page dessinee sans texte).
export function fabriquePdf(textes) {
  const objs = [];
  objs[1] = "<< /Type /Catalog /Pages 2 0 R >>";
  const kids = textes.map((_, i) => `${3 + i * 2} 0 R`).join(" ");
  objs[2] = `<< /Type /Pages /Kids [${kids}] /Count ${textes.length} >>`;
  const police = 3 + textes.length * 2;
  textes.forEach((t, i) => {
    const page = 3 + i * 2;
    const contenu = 4 + i * 2;
    objs[page] = `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 ${police} 0 R >> >> /Contents ${contenu} 0 R >>`;
    const flux = t === null ? "100 700 50 50 re f" : `BT /F1 12 Tf 100 750 Td (${echapperPdf(t)}) Tj ET`;
    objs[contenu] = `<< /Length ${flux.length} >>\nstream\n${flux}\nendstream`;
  });
  objs[police] = "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>";
  let out = "%PDF-1.4\n";
  const decalages = [0];
  for (let i = 1; i < objs.length; i += 1) {
    decalages[i] = out.length;
    out += `${i} 0 obj\n${objs[i]}\nendobj\n`;
  }
  const xref = out.length;
  out += `xref\n0 ${objs.length}\n0000000000 65535 f \n`;
  for (let i = 1; i < objs.length; i += 1) out += `${String(decalages[i]).padStart(10, "0")} 00000 n \n`;
  out += `trailer\n<< /Size ${objs.length} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF`;
  return Buffer.from(out, "latin1");
}

// CRC32 (ZIP) sur un Buffer.
const TABLE_CRC = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n += 1) {
    let c = n;
    for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();

function crc32(buf) {
  let c = 0xFFFFFFFF;
  for (const b of buf) c = TABLE_CRC[(c ^ b) & 0xFF] ^ (c >>> 8);
  return (c ^ 0xFFFFFFFF) >>> 0;
}

function u16(v) { const b = Buffer.alloc(2); b.writeUInt16LE(v); return b; }
function u32(v) { const b = Buffer.alloc(4); b.writeUInt32LE(v); return b; }

// Document Word minimal (OOXML) : un paragraphe par element de `paragraphes`.
export function fabriqueDocx(paragraphes) {
  const ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"';
  const corps = paragraphes.map((t) => `<w:p><w:r><w:t xml:space="preserve">${t}</w:t></w:r></w:p>`).join("");
  const fichiers = {
    "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      + '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
      + '<Default Extension="xml" ContentType="application/xml"/>'
      + '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
    "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
      + '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
    "word/document.xml": `<?xml version="1.0" encoding="UTF-8"?><w:document ${ns}><w:body>${corps}</w:body></w:document>`,
  };
  const locales = [];
  const centrales = [];
  let decalage = 0;
  for (const [nom, texte] of Object.entries(fichiers)) {
    const nomBuf = Buffer.from(nom, "utf8");
    const data = Buffer.from(texte, "utf8");
    const crc = crc32(data);
    const locale = Buffer.concat([
      u32(0x04034B50), u16(20), u16(0), u16(0), u16(0), u16(0), u32(crc), u32(data.length), u32(data.length), u16(nomBuf.length), u16(0), nomBuf, data,
    ]);
    locales.push(locale);
    centrales.push(Buffer.concat([
      u32(0x02014B50), u16(20), u16(20), u16(0), u16(0), u16(0), u16(0), u32(crc), u32(data.length), u32(data.length),
      u16(nomBuf.length), u16(0), u16(0), u16(0), u16(0), u32(0), u32(decalage), nomBuf,
    ]));
    decalage += locale.length;
  }
  const central = Buffer.concat(centrales);
  const fin = Buffer.concat([
    u32(0x06054B50), u16(0), u16(0), u16(locales.length), u16(locales.length), u32(central.length), u32(decalage), u16(0),
  ]);
  return Buffer.concat([...locales, central, fin]);
}
