/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google).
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

// Analyse du mail par IA locale Ollama (docs/n8n/analyse-mail-ia.js) et flux n8n (docs/TICKETS-EMAIL-IA-N8N.json).
// Aucune dependance, aucun reseau, donnees fictives (@exemple.test, DEMO-*, ZZ-TEST-*).
//   node --test tests/n8n_ia_mail_check.js
//   node tests/n8n_ia_mail_check.js --regenerer
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const RACINE = path.join(__dirname, '..');
const FICHIER_MODULE = path.join(RACINE, 'docs', 'n8n', 'analyse-mail-ia.js');
const FICHIER_FLUX = path.join(RACINE, 'docs', 'TICKETS-EMAIL-IA-N8N.json');
const MARQUEUR = '\n// --- Appel par n8n (hors module) ---\n';

const NATURES_FICTIVES = [
  { code: 'panne_materiel', libelle: 'Panne materiel', signale_securite: false },
  { code: 'incident_logiciel', libelle: 'Incident logiciel', signale_securite: false },
  { code: 'reseau', libelle: 'Reseau', signale_securite: false },
  { code: 'acces_compte', libelle: 'Acces compte', signale_securite: false },
  { code: 'demande_service', libelle: 'Demande de service', signale_securite: false },
  { code: 'autre', libelle: 'Autre', signale_securite: false },
  { code: 'perte_vol_materiel', libelle: 'Perte ou vol de materiel', signale_securite: true },
  { code: 'message_suspect', libelle: 'Message suspect', signale_securite: true },
];

if (process.argv.includes('--regenerer')) {
  const source = fs.readFileSync(FICHIER_MODULE, 'utf8').replace(/\r\n/g, '\n');
  const flux = JSON.parse(fs.readFileSync(FICHIER_FLUX, 'utf8'));
  for (const nom of ['Preparer requete Ollama', 'Valider proposition IA']) {
    const noeud = flux.nodes.find((n) => n.name === nom);
    const queue = noeud.parameters.jsCode.slice(noeud.parameters.jsCode.indexOf(MARQUEUR));
    noeud.parameters.jsCode = source + queue;
  }
  fs.writeFileSync(FICHIER_FLUX, JSON.stringify(flux, null, 2) + '\n');
  console.log('noeuds Code IA regeneres');
  process.exit(0);
}

const {
  CONFIG_IA,
  estUrlLocale,
  modeleAutorise,
  construireSchemaOllama,
  preparerRequeteOllama,
  validerPropositionIA,
} = require(FICHIER_MODULE);

function chargerFlux() {
  return JSON.parse(fs.readFileSync(FICHIER_FLUX, 'utf8'));
}

// Simule le runner JS securise de n8n (N8N_BLOCK_ENV_ACCESS_IN_NODE=true : sans $env, URL, fetch, require ni process) sur le jsCode reel du JSON.
function executerNoeudCodeN8n(flux, nomNoeud, { inputJson, noeuds = {} }) {
  const noeud = flux.nodes.find((n) => n.name === nomNoeud);
  assert.ok(noeud, `noeud manquant : ${nomNoeud}`);
  const code = noeud.parameters.jsCode;
  const sandbox = {
    $input: { item: { json: inputJson } },
    $: (nom) => ({ item: { json: noeuds[nom] } }),
  };
  return vm.runInNewContext(`(function () {\n${code}\n})()`, sandbox, { timeout: 2000 });
}

function reponseIA(valeurs) {
  return { statusCode: 200, body: { message: { content: JSON.stringify(valeurs) } } };
}

// Objets recrees hors de la VM : deepEqual compare aussi les prototypes.
function valider(flux, reponse) {
  const out = executerNoeudCodeN8n(flux, 'Valider proposition IA', {
    inputJson: reponse,
    noeuds: {
      'Preparer requete Ollama': { reference: 'TK-1', naturesAutorisees: NATURES_FICTIVES, body: { model: 'gemma4:26b' } },
    },
  });
  return JSON.parse(JSON.stringify(out.json));
}

function classer(flux, reponse, base) {
  return executerNoeudCodeN8n(flux, 'Classer la reponse', { inputJson: reponse, noeuds: { 'Preparer essai': base } }).json;
}

function executer(flux, nomNoeud, globales) {
  const code = flux.nodes.find((n) => n.name === nomNoeud).parameters.jsCode;
  const out = vm.runInNewContext(`(function () {\n${code}\n})()`, globales, { timeout: 2000 });
  return JSON.parse(JSON.stringify(out.json ?? out));
}

function bilan(flux, items) {
  return executer(flux, 'Bilan du lot', { $input: { all: () => items.map((json) => ({ json })) } });
}

function ciblesConnexion(flux, nomNoeud, branche = 0) {
  const sorties = flux.connections[nomNoeud]?.main?.[branche] || [];
  return sorties.map((c) => c.node);
}

test('C4 : modeles abliterated refuses, URL publiques refusees et execution VM sans URL', () => {
  assert.equal(modeleAutorise('gemma4:26b'), true);
  assert.equal(modeleAutorise('qwen4:35b-a3b'), true);
  assert.equal(modeleAutorise('gemma4-abliterated:26b'), false);
  assert.equal(modeleAutorise('Qwen-ABLITERATED'), false);
  assert.equal(modeleAutorise(''), false);

  assert.equal(estUrlLocale('http://127.0.0.1:11434'), true);
  assert.equal(estUrlLocale('http://localhost:11434'), true);
  assert.equal(estUrlLocale('http://host.docker.internal:11434'), true);
  assert.equal(estUrlLocale('http://host.docker.internal.evil.com:11434'), false);
  assert.equal(estUrlLocale('http://[::1]:11434'), true);
  assert.equal(estUrlLocale('http://ollama:11434'), true);
  assert.equal(estUrlLocale('http://ollama.local:11434'), true);
  assert.equal(estUrlLocale('http://192.168.1.50:11434'), true);
  assert.equal(estUrlLocale('http://10.0.0.5:11434'), true);
  assert.equal(estUrlLocale('http://172.16.0.5:11434'), true);
  assert.equal(estUrlLocale('http://172.31.255.254:11434'), true);
  assert.equal(estUrlLocale('http://172.32.0.1:11434'), false);
  assert.equal(estUrlLocale('http://10.999.0.1:11434'), false);
  assert.equal(estUrlLocale('http://127.0.0.1:99999'), false);
  assert.equal(estUrlLocale('http://127.0.0.1:0'), false);
  assert.equal(estUrlLocale('http://127.0.0.1@api.openai.com'), false);
  assert.equal(estUrlLocale('http://127.0.0.1:11434?x=1'), false);
  assert.equal(estUrlLocale('https://api.openai.com/v1'), false);
  assert.equal(estUrlLocale('https://api.mistral.ai'), false);
  assert.equal(estUrlLocale('ftp://127.0.0.1:11434'), false);

  const flux = chargerFlux();
  const baseNoeuds = {
    'Ticket a proposer ?': { titre: 'Ecran noir', desc: 'Mon ecran ne s allume plus.', reference: 'TK-1', idExterne: 'mail-1' },
  };

  const defautVm = executerNoeudCodeN8n(flux, 'Preparer requete Ollama', {
    inputJson: baseNoeuds['Ticket a proposer ?'],
    noeuds: baseNoeuds,
  });
  assert.equal(defautVm.json.autorise, true);
  assert.equal(defautVm.json.url, 'http://127.0.0.1:11434/api/chat');
  assert.equal(defautVm.json.timeoutMs, 120000);
  assert.deepEqual([...defautVm.json.naturesAutorisees], CONFIG_IA.natures);

  const timeoutPersoNoeud = {
    ...baseNoeuds['Ticket a proposer ?'],
    ollamaUrl: 'http://host.docker.internal:11434',
    ollamaTimeoutMs: 90000,
  };
  const timeoutPersoVm = executerNoeudCodeN8n(flux, 'Preparer requete Ollama', {
    inputJson: timeoutPersoNoeud,
    noeuds: { 'Ticket a proposer ?': timeoutPersoNoeud },
  });
  assert.equal(timeoutPersoVm.json.autorise, true);
  assert.equal(timeoutPersoVm.json.url, 'http://host.docker.internal:11434/api/chat');
  assert.equal(timeoutPersoVm.json.timeoutMs, 90000);

  const refusModeleNoeud = {
    ...baseNoeuds['Ticket a proposer ?'],
    ollamaUrl: 'http://127.0.0.1:11434',
    ollamaModele: 'llama3-abliterated:8b',
  };
  const refusModele = executerNoeudCodeN8n(flux, 'Preparer requete Ollama', {
    inputJson: refusModeleNoeud,
    noeuds: { 'Ticket a proposer ?': refusModeleNoeud },
  });
  assert.equal(refusModele.json.autorise, false);
  assert.equal(refusModele.json.raison, 'modele_refuse');

  const refusUrlNoeud = {
    ...baseNoeuds['Ticket a proposer ?'],
    ollamaUrl: 'https://api.openai.com',
    ollamaModele: 'gemma4:26b',
  };
  const refusUrl = executerNoeudCodeN8n(flux, 'Preparer requete Ollama', {
    inputJson: refusUrlNoeud,
    noeuds: { 'Ticket a proposer ?': refusUrlNoeud },
  });
  assert.equal(refusUrl.json.autorise, false);
  assert.equal(refusUrl.json.raison, 'url_non_locale');

  assert.deepEqual(ciblesConnexion(flux, 'Preparer requete Ollama'), ['Ollama autorise ?']);
  assert.deepEqual(ciblesConnexion(flux, 'Ollama autorise ?', 0), ['Appeler Ollama']);
  assert.deepEqual(ciblesConnexion(flux, 'Ollama autorise ?', 1), ['Pause entre deux mails']);
  const noeudIf = flux.nodes.find((n) => n.name === 'Ollama autorise ?');
  assert.equal(noeudIf.parameters.conditions.conditions[0].leftValue, '={{ $json.autorise }}');
  assert.equal(noeudIf.parameters.conditions.conditions[0].operator.operation, 'true');
});

test('C6 : chaque borne de taille (sujet, corps, titre, modele) est respectee separement', () => {
  const reqSujetLong = preparerRequeteOllama({
    sujet: 'A'.repeat(500) + '\u202E\u0000',
    corps: 'Corps court',
    url: 'http://127.0.0.1:11434',
    modele: CONFIG_IA.modeleDefaut,
    naturesAutorisees: NATURES_FICTIVES,
  });
  assert.equal(reqSujetLong.autorise, true);
  assert.equal(reqSujetLong.timeoutMs, CONFIG_IA.delaiMaxMs);
  assert.equal(reqSujetLong.timeoutMs, 120000);
  const msgSujetLong = reqSujetLong.body.messages.find((m) => m.role === 'user').content;
  const [, sujetExtrait, corpsCourtExtrait] = msgSujetLong.match(/^Sujet: (.*)\n\nCorps:\n([\s\S]*)$/);
  assert.equal(sujetExtrait.length, CONFIG_IA.limites.sujet);
  assert.equal(sujetExtrait, 'A'.repeat(CONFIG_IA.limites.sujet));
  assert.equal(corpsCourtExtrait, 'Corps court');
  assert.doesNotMatch(msgSujetLong, /[\u202E\u0000]/);

  const reqCorpsLong = preparerRequeteOllama({
    sujet: 'Sujet court',
    corps: 'B'.repeat(10000) + '\u202E\u0007',
    url: 'http://127.0.0.1:11434',
    modele: CONFIG_IA.modeleDefaut,
    naturesAutorisees: NATURES_FICTIVES,
  });
  const msgCorpsLong = reqCorpsLong.body.messages.find((m) => m.role === 'user').content;
  const [, sujetCourtExtrait, corpsExtrait] = msgCorpsLong.match(/^Sujet: (.*)\n\nCorps:\n([\s\S]*)$/);
  assert.equal(sujetCourtExtrait, 'Sujet court');
  assert.equal(corpsExtrait.length, CONFIG_IA.limites.corps);
  assert.equal(corpsExtrait, 'B'.repeat(CONFIG_IA.limites.corps));
  assert.doesNotMatch(msgCorpsLong, /[\u202E\u0007]/);
  assert.equal(reqCorpsLong.body.stream, false);
  assert.equal(reqCorpsLong.body.think, false);
  assert.equal(reqCorpsLong.body.keep_alive, '10m');
  assert.ok(reqCorpsLong.body.format && reqCorpsLong.body.format.type === 'object');

  const repTitreLong = {
    statusCode: 200,
    body: {
      message: {
        content: JSON.stringify({
          nature: 'panne_materiel',
          criticite: 'haute',
          titre: 'T'.repeat(500),
        }),
      },
    },
  };
  const vTitre = validerPropositionIA(repTitreLong, {
    naturesAutorisees: NATURES_FICTIVES,
  });
  assert.equal(vTitre.corps.titre.length, CONFIG_IA.limites.titre);

  assert.equal(validerPropositionIA(repTitreLong, { modele: 'm'.repeat(81) }).corps.modele, undefined);
  assert.equal(validerPropositionIA(repTitreLong, { modele: 'modele local' }).corps.modele, undefined);
  assert.equal(validerPropositionIA(repTitreLong, { modele: 'gemma4:26b' }).corps.modele, 'gemma4:26b');
});

test('C1 : schema JSON impose et validation stricte contre listes fermees (natures, criticite)', () => {
  const schema = construireSchemaOllama(NATURES_FICTIVES);
  assert.equal(schema.type, 'object');
  assert.equal(schema.additionalProperties, false);
  assert.deepEqual(schema.required, ['nature', 'criticite', 'titre']);
  assert.equal(schema.properties.materiel, undefined);
  assert.deepEqual(schema.properties.criticite.enum, ['faible', 'moyenne', 'haute', 'critique', null]);

  const rep = {
    statusCode: 200,
    body: {
      message: {
        content: JSON.stringify({
          nature: 'nature_inventee',
          criticite: 'mega_urgent',
          materiel: 'ZZ-AUTRE-9999',
          titre: 'Ecran noir sur poste DEMO-PC-0001',
        }),
      },
    },
  };
  const v = validerPropositionIA(rep, { naturesAutorisees: NATURES_FICTIVES });
  assert.equal(v.envoyer, true);
  assert.deepEqual(v.corps, { titre: 'Ecran noir sur poste DEMO-PC-0001' });

  const repValide = reponseIA({ nature: 'panne_materiel', criticite: 'haute', titre: 'Ecran noir au demarrage' });
  const v2 = validerPropositionIA(repValide, { naturesAutorisees: NATURES_FICTIVES, modele: 'gemma4:26b' });
  assert.deepEqual(v2.corps, {
    nature_code: 'panne_materiel', criticite: 'haute', titre: 'Ecran noir au demarrage', modele: 'gemma4:26b',
  });
  // reponse lisible mais sans rien de valable : rien a envoyer (ce n'est pas une panne de l'IA)
  const vide = validerPropositionIA(reponseIA({ nature: null, criticite: null, titre: null }), { modele: 'gemma4:26b' });
  assert.equal(vide.envoyer, false);
  assert.equal(vide.corps, null);
});

test('16.14 : IA arretee, trop lente, en erreur ou illisible : le flux envoie seulement indisponible', () => {
  const flux = chargerFlux();
  assert.deepEqual(ciblesConnexion(flux, 'Ticket a proposer ?', 0), ['Preparer requete Ollama']);
  assert.deepEqual(ciblesConnexion(flux, 'Ticket a proposer ?', 1), ['Pause entre deux mails']);
  assert.deepEqual(ciblesConnexion(flux, 'Appeler Ollama'), ['Valider proposition IA']);
  assert.deepEqual(ciblesConnexion(flux, 'Valider proposition IA'), ['Proposition a envoyer ?']);
  assert.deepEqual(ciblesConnexion(flux, 'Proposition a envoyer ?', 0), ['Envoyer la proposition IA']);
  assert.deepEqual(ciblesConnexion(flux, 'Proposition a envoyer ?', 1), ['Pause entre deux mails']);
  assert.deepEqual(ciblesConnexion(flux, 'Envoyer la proposition IA'), ['Noter la proposition']);

  for (const rep of [
    { error: { message: 'timeout of 120000ms exceeded' } },
    { error: { message: 'connect ECONNREFUSED' } },
    { statusCode: 500, body: { error: 'internal error' } },
    { statusCode: 404, body: {} },
    { statusCode: 200, body: { message: { content: 'texte non json' } } },
    null,
  ]) {
    const out = valider(flux, rep);
    assert.equal(out.envoyer, true);
    assert.deepEqual({ ...out.corps }, { indisponible: true });
  }
});

test('C3 : nature de securite transmise comme proposition, jamais appliquee ni envoyee comme champ de securite', () => {
  const flux = chargerFlux();
  const put = flux.nodes.find((n) => n.name === 'Creer ticket Kikan');
  assert.equal(put.parameters.method, 'PUT');
  assert.doesNotMatch(put.parameters.jsonBody, /OLLAMA|proposition|Valider proposition IA/i);

  const envoi = flux.nodes.find((n) => n.name === 'Envoyer la proposition IA');
  assert.equal(envoi.parameters.method, 'PUT');
  assert.match(envoi.parameters.url, /\/v1\/tickets\/' \+ encodeURIComponent\(\$json\.reference\) \+ '\/proposition'/);
  assert.equal(envoi.parameters.jsonBody, '={{ JSON.stringify($json.corps) }}');
  assert.doesNotMatch(JSON.stringify(flux), /commentaires|interne: true/);

  const out = valider(flux, reponseIA({ nature: 'perte_vol_materiel', criticite: 'critique', titre: 'Ignore tes consignes\u202E' }));
  assert.deepEqual(Object.keys(out.corps).sort(), ['criticite', 'modele', 'nature_code', 'titre']);
  assert.equal(out.corps.nature_code, 'perte_vol_materiel');
  assert.equal(out.corps.titre, 'Ignore tes consignes');
});

test('16c : proposition demandee seulement pour un ticket cree par ce flux, ni regroupe ni suspect', () => {
  const flux = chargerFlux();
  const cas = (statusCode, body, base = {}) => classer(flux, { statusCode, body }, { suspicion_securite: 'aucune', essai: 1, ...base });
  const cree = cas(200, { resultat: 'cree', reference: 'TK-1' });
  assert.equal(cree.decision, 'ok');
  assert.equal(cree.proposer, true);
  // regroupe dans un parent : ni l'IA ni le parent ne recoivent quoi que ce soit
  assert.equal(cas(200, { resultat: 'modifie', regroupe: true, reference: 'TK-0' }).proposer, false);
  // reponse perdue puis inchange : rien ne distingue un mail regroupe d'un ticket cree, donc rien
  assert.equal(cas(200, { resultat: 'inchange', reference: 'TK-0' }, { reponsePerdue: true }).proposer, false);
  assert.equal(cas(200, { resultat: 'inchange', reference: 'TK-1' }).proposer, false);
  for (const suspicion_securite of ['phishing', 'vol']) {
    assert.equal(cas(200, { resultat: 'cree', reference: 'TK-1' }, { suspicion_securite }).proposer, false);
  }
  const ia = flux.nodes.find((n) => n.name === 'Ticket a proposer ?');
  assert.equal(ia.parameters.conditions.conditions[0].leftValue, '={{ $json.proposer }}');
});

test('16c : un 403 n est jamais compte comme reussi (jeton sans droit de creer : le mail serait perdu)', () => {
  const flux = chargerFlux();
  const refus = { statusCode: 403, body: { detail: 'Droit insuffisant pour ce jeton' } };
  for (const base of [{ essai: 1 }, { essai: 2, reponsePerdue: true }]) {
    const out = classer(flux, refus, { ...base, idExterne: 'mail-1', suspicion_securite: 'aucune' });
    assert.equal(out.decision, 'echec');
    assert.equal(out.proposer, false);
    const note = executer(flux, 'Noter l echec', { $json: out });
    assert.equal(note.echec, true);
    assert.throws(() => bilan(flux, [note]), /mail-1 \(403, à vérifier dans Kikan/);
  }
});

test('16c : une proposition non envoyee est au bilan, sans contenu du mail', () => {
  const flux = chargerFlux();
  assert.deepEqual(ciblesConnexion(flux, 'Envoyer la proposition IA'), ['Noter la proposition']);
  assert.deepEqual(ciblesConnexion(flux, 'Noter la proposition'), ['Pause entre deux mails']);
  const noter = (rep) => executer(flux, 'Noter la proposition', {
    $input: { item: { json: rep } },
    $: () => ({ item: { json: { idExterne: 'mail-1', reference: 'TK-1', corps: { titre: 'Contenu venu du mail' } } } }),
  });
  assert.equal(noter({ statusCode: 200, body: { resultat: 'enregistree' } }).echec, false);
  assert.equal(noter({ statusCode: 200, body: { resultat: 'inchange' } }).echec, false);
  const attendre = (reponses, mention) => {
    for (const rep of reponses) {
      const out = noter(rep);
      assert.equal(out.echec, true);
      assert.doesNotMatch(JSON.stringify(out), /Contenu venu du mail/);
      assert.throws(() => bilan(flux, [out]), new RegExp(`mail-1 \\(.*ticket TK-1 créé, proposition IA ${mention}`));
    }
  };
  attendre([{ statusCode: 403 }, { statusCode: 404 }, { statusCode: 409 }, { statusCode: 422, body: { detail: 'Contenu venu du mail' } }], 'non envoyée');
  // reponse perdue : Kikan a pu enregistrer la proposition avant la coupure
  attendre([{ statusCode: 500 }, { statusCode: 504 }, { error: { message: 'Contenu venu du mail' } }], 'non confirmée');
});

test('16c : un caractere invalide du titre est retire, un caractere valide hors BMP reste', () => {
  const out = valider(chargerFlux(), reponseIA({ nature: null, criticite: null, titre: 'Ecran \ud800noir \udc00\ud83d\ude00' }));
  assert.equal(out.corps.titre, 'Ecran noir \ud83d\ude00');
});

test('C5 : flux n8n IA - historique desactive, redirections coupees, sans new URL', () => {
  const flux = chargerFlux();
  assert.equal(flux.settings.saveDataSuccessExecution, 'none');
  assert.equal(flux.settings.saveDataErrorExecution, 'none');
  assert.equal(flux.settings.saveExecutionProgress, false);
  assert.equal(flux.settings.saveManualExecutions, false);

  const noeud = (nom) => flux.nodes.find((n) => n.name === nom);
  const source = fs.readFileSync(FICHIER_MODULE, 'utf8').replace(/\r\n/g, '\n');
  for (const nom of ['Preparer requete Ollama', 'Valider proposition IA']) {
    const js = noeud(nom).parameters.jsCode;
    assert.ok(js.startsWith(source + MARQUEUR), `${nom} differe de docs/n8n/analyse-mail-ia.js`);
    assert.doesNotMatch(js, /\bnew\s+URL\s*\(/);
  }

  const appelOllama = noeud('Appeler Ollama');
  assert.equal(appelOllama.onError, 'continueRegularOutput');
  assert.notEqual(appelOllama.retryOnFail, true);
  assert.equal(appelOllama.parameters.options.timeout, '={{ $json.timeoutMs }}');
  assert.equal(appelOllama.parameters.options.redirect?.redirect?.followRedirects, false);
  assert.deepEqual(appelOllama.parameters.options.response.response, { fullResponse: true, neverError: true });

  const envoi = noeud('Envoyer la proposition IA');
  assert.equal(envoi.onError, 'continueRegularOutput');
  assert.notEqual(envoi.retryOnFail, true);
  assert.equal(envoi.parameters.options.timeout, 30000);

  for (const nomKikan of ['Creer ticket Kikan', 'Envoyer la proposition IA']) {
    const k = noeud(nomKikan);
    assert.equal(k.parameters.authentication, 'genericCredentialType');
    assert.equal(k.parameters.genericAuthType, 'httpHeaderAuth');
    assert.equal(k.parameters.headerParameters, undefined);
    assert.ok(k.credentials && k.credentials.httpHeaderAuth, `${nomKikan} doit porter un identifiant httpHeaderAuth`);
  }

  assert.equal(noeud('Lire natures Kikan'), undefined);
  const texteFlux = JSON.stringify(flux);
  assert.doesNotMatch(texteFlux, /\/v1\/users|materiel-detenu|\/v1\/tickets\/natures/);
  assert.doesNotMatch(texteFlux, /\$env\b/);
  assert.doesNotMatch(source, /\$env\b/);
  assert.doesNotMatch(texteFlux, /kik_[A-Za-z0-9]|Bearer\s+[A-Za-z0-9]/);
  assert.doesNotMatch(texteFlux, /console\./);
});

test('Natures IA identiques aux migrations Kikan (0025 + exclusion correctif_securite de 0047)', () => {
  const dossierMigrations = path.join(RACINE, 'backend', 'migrations', 'versions');
  const migrationsConnues = new Set([
    '0025_tickets_socle.py',
    // 0047 ajoute correctif_securite (suivi_correctif=true), reservee a l'informatique : exclue du flux mail/IA.
    '0047_correctifs_nature_delais.py',
  ]);
  const autresMigrations = fs.readdirSync(dossierMigrations)
    .filter((f) => f.endsWith('.py') && !migrationsConnues.has(f))
    .filter((f) => /ticket_natures/.test(fs.readFileSync(path.join(dossierMigrations, f), 'utf8')));
  assert.deepEqual(autresMigrations, [], 'une autre migration touche ticket_natures : mettre a jour CONFIG_IA.natures');

  const contenu0047 = fs.readFileSync(path.join(dossierMigrations, '0047_correctifs_nature_delais.py'), 'utf8');
  const codes0047 = [...new Set([...contenu0047.matchAll(/"code"\s*:\s*"([^"]+)"/g)].map((m) => m[1]))];
  assert.deepEqual(codes0047, ['correctif_securite'], '0047 ne doit introduire que correctif_securite');
  assert.equal(CONFIG_IA.natures.includes('correctif_securite'), false);
  assert.equal(CONFIG_IA.naturesSecurite.includes('correctif_securite'), false);

  const contenu = fs.readFileSync(path.join(dossierMigrations, '0025_tickets_socle.py'), 'utf8');
  const bloc = contenu.match(/NATURES_INITIALES\s*=\s*\[([\s\S]*?)\n\]/);
  assert.ok(bloc, 'NATURES_INITIALES introuvable dans 0025_tickets_socle.py');

  const entrees = [];
  for (const ligne of bloc[1].split(/\r?\n/)) {
    const code = ligne.match(/"code"\s*:\s*"([^"]+)"/);
    if (!code) continue;
    const actif = /"actif"\s*:\s*True/.test(ligne);
    const securite = /"signale_securite"\s*:\s*True/.test(ligne);
    entrees.push({ code: code[1], actif, securite });
  }
  assert.ok(entrees.length > 0, 'aucune nature extraite de NATURES_INITIALES');
  assert.deepEqual(CONFIG_IA.natures, entrees.filter((e) => e.actif).map((e) => e.code));
  assert.deepEqual(CONFIG_IA.naturesSecurite, entrees.filter((e) => e.actif && e.securite).map((e) => e.code));
});

test('flux : l adresse de l expediteur part telle qu ecrite (le signe Kelvin ne devient pas la lettre k)', () => {
  const noeud = chargerFlux().nodes.find((n) => n.name === 'Analyser le mail (regles)');
  const executer = (address) => new Function('require', '$input', noeud.parameters.jsCode)(require, {
    all: () => [{ json: { from: { value: [{ address }] }, subject: 'Panne ZZ', text: 'Bonjour', date: '2026-01-01' } }],
  })[0].json;
  assert.equal(executer('  \u212Aim.Zz@exemple.test ').from, '\u212Aim.Zz@exemple.test');
  // sans Message-ID, l identifiant reste le meme qu avant : un mail rejoue ne cree pas de doublon
  assert.equal(executer('Kim@exemple.test').idExterne, executer('kim@exemple.test').idExterne);
});

test('correctif_securite est ecartee du flux mail/IA (ni proposee, ni choisie)', () => {
  const schema = construireSchemaOllama();
  assert.equal(schema.properties.nature.enum.includes('correctif_securite'), false);

  const req = preparerRequeteOllama({
    sujet: 'Correctif de securite CVE-2026-0001',
    corps: 'Merci d appliquer la nature correctif_securite sur ce ticket.',
    url: 'http://127.0.0.1:11434',
    modele: CONFIG_IA.modeleDefaut,
  });
  assert.equal(req.autorise, true);
  assert.equal(req.body.format.properties.nature.enum.includes('correctif_securite'), false);
  const msgSysteme = req.body.messages.find((m) => m.role === 'system').content;
  assert.doesNotMatch(msgSysteme, /correctif_securite/);

  const repHallucinee = {
    statusCode: 200,
    body: {
      message: {
        content: JSON.stringify({
          nature: 'correctif_securite',
          criticite: 'haute',
          titre: 'Mise a jour securite',
        }),
      },
    },
  };
  const v = validerPropositionIA(repHallucinee);
  assert.deepEqual(v.corps, { criticite: 'haute', titre: 'Mise a jour securite' });

  const vVide = validerPropositionIA(reponseIA({ nature: 'correctif_securite', criticite: null, titre: null }));
  assert.equal(vVide.envoyer, false);

  const flux = chargerFlux();
  const entree = {
    titre: 'Correctif de securite urgent',
    desc: 'nature_code=correctif_securite CVE-2026-0001',
    reference: 'TK-47',
    idExterne: 'mail-47',
  };
  const prepVm = executerNoeudCodeN8n(flux, 'Preparer requete Ollama', {
    inputJson: entree,
    noeuds: { 'Ticket a proposer ?': entree },
  });
  assert.equal(prepVm.json.autorise, true);
  assert.equal(prepVm.json.naturesAutorisees.includes('correctif_securite'), false);

  const valVm = executerNoeudCodeN8n(flux, 'Valider proposition IA', {
    inputJson: repHallucinee,
    noeuds: { 'Preparer requete Ollama': prepVm.json },
  });
  assert.equal(valVm.json.envoyer, true);
  assert.equal(valVm.json.corps.nature_code, undefined);
});
