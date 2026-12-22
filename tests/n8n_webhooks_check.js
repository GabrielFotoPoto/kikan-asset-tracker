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

// Recepteur n8n d'exemple des webhooks : le code du noeud « Verifier la signature » (docs/WEBHOOKS-N8N.json) et son extrait
// dans docs/WEBHOOKS.md sont executes tels quels, avec de fausses variables n8n. Secrets et donnees fictifs.
//   node --test tests/n8n_webhooks_check.js
const test = require("node:test");
const assert = require("node:assert");
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");

const DOCS = path.join(__dirname, "..", "docs");
const flux = JSON.parse(fs.readFileSync(path.join(DOCS, "WEBHOOKS-N8N.json"), "utf8"));
const CODE_FLUX = flux.nodes.find((n) => n.name === "Verifier la signature").parameters.jsCode;
const CODE_DOC = fs.readFileSync(path.join(DOCS, "WEBHOOKS.md"), "utf8")
  .split("```javascript").map((bloc) => bloc.split("```")[0]).find((bloc) => bloc.includes("$env.KIKAN_WEBHOOK_SECRET"));

const SECRET = "0123456789abcdef".repeat(4);
const AsyncFunction = (async () => {}).constructor;

async function verifier(code, secretRecepteur, secretEmetteur) {
  const corps = Buffer.from(JSON.stringify({ version: 1, id: "3f2b8c1e-5a47-4d0e-9b1a-7c6d2e8f4a10", type: "remise.signee" }));
  const ts = Math.floor(Date.now() / 1000);
  const signature = "v1=" + crypto.createHmac("sha256", secretEmetteur).update(`${ts}.`).update(corps).digest("hex");
  const entrees = { first: () => ({ json: { headers: { "x-kikan-timestamp": String(ts), "x-kikan-signature": signature } } }) };
  const env = secretRecepteur === undefined ? {} : { KIKAN_WEBHOOK_SECRET: secretRecepteur };
  const statique = {};
  const noeud = new AsyncFunction("require", "$env", "$input", "$getWorkflowStaticData", code);
  const sortie = await noeud.call({ helpers: { getBinaryDataBuffer: async () => corps } }, require, env, entrees, () => statique);
  return sortie[0].json.valide;
}

for (const [origine, code] of [["flux importable", CODE_FLUX], ["extrait de la doc", CODE_DOC]]) {
  test(`${origine} : un envoi signe avec un secret de 64 caracteres est accepte`, async () => {
    assert.strictEqual(await verifier(code, SECRET, SECRET), true);
  });
  test(`${origine} : 32 caracteres suffisent, comme cote Kikan`, async () => {
    assert.strictEqual(await verifier(code, SECRET.slice(0, 32), SECRET.slice(0, 32)), true);
  });
  for (const [cas, secret] of [["vide", ""], ["de 31 caracteres", SECRET.slice(0, 31)]]) {
    test(`${origine} : secret ${cas} refuse, meme quand la signature correspond`, async () => {
      assert.strictEqual(await verifier(code, secret, secret), false);
    });
  }
  test(`${origine} : secret absent refuse`, async () => {
    assert.strictEqual(await verifier(code, undefined, ""), false);
  });
  test(`${origine} : signature d'un autre secret refusee`, async () => {
    assert.strictEqual(await verifier(code, SECRET, "f".repeat(64)), false);
  });
}
