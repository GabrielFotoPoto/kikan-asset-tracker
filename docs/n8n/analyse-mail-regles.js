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

// Analyse du mail par regles (mots-cles, sans IA) pour remplir le ticket Kikan. Source du noeud Code n8n
// "Analyser le mail (regles)" de docs/TICKETS-EMAIL-N8N.json ; le meme texte est teste hors n8n par
// tests/n8n_analyse_mail_check.js. Seule la table REGLES est a adapter.
//
// Mots-cles : ecrits sans accent ni majuscule ; les apostrophes et les tirets valent une espace ; "*" en fin de mot accepte
// n'importe quelle fin ("bloqu*" couvre bloque, bloquee, bloquant).
// Le resultat n'est qu'une PROPOSITION : Kikan revalide tout cote serveur (listes fermees de natures et de criticites).
// Une nature de securite (perte ou vol, message suspect) n'est jamais appliquee : elle est proposee dans la note et signalee a Kikan
// par une SUSPICION (champ suspicion_securite : vol ou phishing), qui compte le ticket dans « Securite a qualifier » sans appliquer
// de niveau de securite ; seule l'informatique la qualifie ou l'efface.

const REGLES = {
  repli: { nature: 'autre', criticite: 'moyenne', titre: 'Demande par e-mail' },
  limites: { titre: 200, description: 5000, note: 4000, numerosCites: 10 }, // texte au-dela de la limite ni envoye ni analyse ; Kikan refuse une note de plus de 4000 caracteres
  poids: { titre: 3, corps: 1 },
  seuil: 2,           // score minimal pour retenir une nature ou une criticite ; en dessous, valeur de repli
  seuilSecurite: 1,   // pour la securite, un seul indice suffit pour PROPOSER (jamais pour appliquer)
  // Formes des numeros d'inventaire (colonne "Identifiant interne" de Kikan), a adapter a votre etiquetage.
  // Plusieurs numeros differents dans le meme mail : aucun n'est retenu (ambigu), les premiers sont cites dans la note.
  // La premiere forme (XX-XXX-0000) est large : elle capte aussi un code tiers de meme forme (contrat, dossier) ; Kikan refuse
  // un numero inconnu (le ticket est alors cree sans materiel). Resserrez-la a vos prefixes reels (ex. DEMO ou ZZ).
  inventaire: ['(?<![\\w-])[A-Z]{2,6}-[A-Z]{1,6}-\\d{3,6}(?![\\w-])', '(?<![\\w-])(?:PC|LT|ECR|TEL|IMP)-\\d{3,6}(?![\\w-])'],
  prefixesTitre: ['re', 'tr', 'fw', 'fwd', 'rv'],
  natures: [
    { code: 'perte_vol_materiel', securite: true, suspicion: 'vol', mots: [
      'vol', 'vole', 'volee', 'voles', 'volees', 'voleur', 'cambriol*', 'egare*', 'disparu*', 'perte de mon', 'perdu mon', 'perdu ma' ] },
    { code: 'message_suspect', securite: true, suspicion: 'phishing', mots: [
      'phishing', 'hameconnage', 'suspect*', 'frauduleu*', 'arnaque*', 'escroquerie', 'usurpation', 'rancon*', 'piratage',
      'pirate', 'compte compromis', 'clique sur le lien', 'ai clique' ] },
    { code: 'panne_materiel', securite: false, mots: [
      'ecran', 'clavier', 'souris', 'imprimante', 'scanner', 'ordinateur', 'portable', 'pc', 'laptop', 'batterie', 'chargeur',
      'casque', 'webcam', 'dock*', 'en panne', 'panne', 'casse*', 'fissure*', 'ne s allume*', 'ne demarre*', 'ne charge*' ] },
    { code: 'incident_logiciel', securite: false, mots: [
      'logiciel', 'application', 'appli', 'excel', 'word', 'outlook', 'teams', 'erreur', 'bug', 'plante*', 'plantage',
      'mise a jour', 'ne s ouvre*', 'ne repond plus', 'page blanche' ] },
    { code: 'reseau', securite: false, mots: [
      'wifi', 'wi fi', 'vpn', 'reseau', 'internet', 'connexion', 'ethernet', 'lent*', 'lenteur', 'coupure*', 'deconnect*' ] },
    { code: 'acces_compte', securite: false, mots: [
      'mot de passe', 'mdp', 'compte bloque*', 'compte verrouille*', 'acces refuse', 'authentification', 'mfa', '2fa',
      'identifiant', 'session verrouillee', 'me connecter', 'droits d acces', 'habilitation*' ] },
    { code: 'demande_service', securite: false, mots: [
      'demande', 'besoin', 'souhait*', 'installer', 'nouveau poste', 'nouvel arrivant', 'arrivee', 'commande', 'pret',
      'creation de compte', 'ouverture de compte' ] },
  ],
  // Criticite : "haute" ou "critique" l'emportent sur la valeur de repli ; un signal de faible urgence ET un signal d'urgence
  // dans le meme mail est douteux : valeur de repli.
  criticites: {
    critique: ['plus rien ne marche', 'plus rien ne fonctionne', 'tout est bloque', 'toute l equipe', 'tout le service', 'toute l agence',
      'panne generale', 'production arretee', 'arret de production', 'critique'],
    haute: ['urgent*', 'urgence', 'bloqu*', 'impossible de travailler', 'ne peux plus travailler', 'ne peut plus travailler',
      'au plus vite', 'immediatement', 'des que possible', 'en urgence'],
    faible: ['pas urgent', 'non urgent', 'sans urgence', 'sans urgence particuliere', 'quand vous pouvez', 'quand vous aurez le temps',
      'a titre informatif', 'petite question', 'rien de presse'],
  },
};

const BIDI_ET_INVISIBLES = /[\u200B-\u200F\u202A-\u202E\u061C\u2060-\u2064\u2066-\u2069\uFEFF]/g;
const CONTROLES_TITRE = /[\u0000-\u001F\u007F-\u009F]/g;
const CONTROLES_CORPS = /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F-\u009F]/g;

// Limite en points de code, sans decouper tout le mail : un point de code tient dans 2 unites au plus.
function couper(texte, max) {
  if (texte.length <= max) return texte;
  return Array.from(texte.slice(0, max * 2)).slice(0, max).join('');
}

// Garde-fou avant nettoyage : on ne traite jamais plus de 4 fois la limite (le nettoyage retire peu de caracteres).
function debut(texte, max) {
  return texte.length > max * 4 ? texte.slice(0, max * 4).replace(/[\uD800-\uDBFF]$/, '') : texte;
}

function nettoyerTitre(brut, regles = REGLES) {
  let t = debut(String(brut == null ? '' : brut), regles.limites.titre).replace(BIDI_ET_INVISIBLES, '').replace(CONTROLES_TITRE, ' ').replace(/\s+/g, ' ').trim();
  const prefixe = new RegExp('^(?:' + regles.prefixesTitre.join('|') + ')\\s*:\\s*', 'i');
  while (prefixe.test(t)) t = t.replace(prefixe, '');
  t = couper(t.trim(), regles.limites.titre).trim();
  return t || regles.repli.titre;
}

function nettoyerDescription(brut, regles = REGLES) {
  const t = debut(String(brut == null ? '' : brut), regles.limites.description).replace(/\r\n?/g, '\n').replace(BIDI_ET_INVISIBLES, '').replace(CONTROLES_CORPS, '');
  return couper(t.trim(), regles.limites.description);
}

// Texte comparable : minuscules, sans accent, tout ce qui n'est pas lettre ou chiffre devient une espace.
function normaliser(texte) {
  return ' ' + String(texte).normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim() + ' ';
}

function motEnRegex(mot, flags = '') {
  const joker = mot.endsWith('*');
  const base = (joker ? mot.slice(0, -1) : mot).replace(/[^a-z0-9 ]/g, ' ').replace(/ +/g, ' ').trim();
  return new RegExp(' ' + base + (joker ? '[a-z0-9]*' : '') + '(?= )', flags);
}

function motsTrouves(texteNormalise, mots) {
  return mots.filter((m) => motEnRegex(m).test(texteNormalise));
}

// Partie du mail qui parle de la demande : sans lignes citees (">") ni ce qui suit "... a ecrit :" / "... wrote:".
function texteUtile(corps) {
  const lignes = [];
  for (const ligne of String(corps).split('\n')) {
    if (/^\s*>/.test(ligne)) continue;
    if (/^\s*(le .{3,120}(a ecrit|a écrit)\s*:|on .{3,120}wrote\s*:)\s*$/i.test(ligne)) break;
    lignes.push(ligne);
  }
  return lignes.join('\n');
}

function score(natureOuListe, titreN, corpsN, regles) {
  const mots = natureOuListe;
  const dansTitre = motsTrouves(titreN, mots);
  const dansCorps = motsTrouves(corpsN, mots).filter((m) => !dansTitre.includes(m));
  return { points: dansTitre.length * regles.poids.titre + dansCorps.length * regles.poids.corps, mots: [...dansTitre, ...dansCorps] };
}

function choisirNature(titreN, corpsN, regles) {
  const classement = regles.natures.filter((n) => !n.securite)
    .map((n) => ({ code: n.code, ...score(n.mots, titreN, corpsN, regles) }))
    .sort((a, b) => b.points - a.points);
  const [premier, second] = classement;
  const net = premier && premier.points >= regles.seuil && !(second && second.points === premier.points);
  return net ? { code: premier.code, mots: premier.mots, douteux: false }
    : { code: regles.repli.nature, mots: [], douteux: Boolean(premier && premier.points > 0) };
}

function proposerSecurite(titreN, corpsComplet, regles) {
  const trouves = regles.natures.filter((n) => n.securite)
    .map((n) => ({ code: n.code, suspicion: n.suspicion, ...score(n.mots, titreN, corpsComplet, regles) }))
    .filter((n) => n.points >= regles.seuilSecurite)
    .sort((a, b) => b.points - a.points);
  return trouves.length ? trouves[0] : null;
}

function choisirCriticite(titreN, corpsN, regles) {
  const c = regles.criticites;
  const vu = (liste) => motsTrouves(titreN, liste).concat(motsTrouves(corpsN, liste));
  const faible = vu(c.faible);
  // Retire les formules de faible urgence avant de chercher "urgent" : "pas urgent" ne doit pas compter comme urgence.
  let sansFaible = ' ' + titreN + ' ' + corpsN + ' ';
  for (const m of faible) sansFaible = sansFaible.replace(motEnRegex(m, 'g'), ' ');
  const critique = motsTrouves(sansFaible, c.critique);
  const haute = motsTrouves(sansFaible, c.haute);
  const signaux = critique.concat(haute);
  if (faible.length && signaux.length) return { code: regles.repli.criticite, mots: [], douteux: true };
  if (critique.length) return { code: 'critique', mots: critique, douteux: false };
  if (haute.length) return { code: 'haute', mots: haute, douteux: false };
  if (faible.length) return { code: 'faible', mots: faible, douteux: false };
  return { code: regles.repli.criticite, mots: [], douteux: false };
}

function trouverInventaire(texte, regles) {
  const vus = new Map();
  for (const motif of regles.inventaire) {
    for (const m of texte.matchAll(new RegExp(motif, 'gi'))) if (!vus.has(m[0].toUpperCase())) vus.set(m[0].toUpperCase(), m[0]);
  }
  return Array.from(vus.values());
}

// Un numero d'inventaire (ex. DEMO-PC-0000) contient des mots-cles de la table (pc) : on le retire avant de chercher la nature.
function sansInventaire(texte, regles) {
  return regles.inventaire.reduce((t, motif) => t.replace(new RegExp(motif, 'gi'), ' '), texte);
}

// Nombre de numeros cites : borne pour que la note reste sous la limite de Kikan, le total reste dit.
function citerNumeros(numeros, regles) {
  const max = regles.limites.numerosCites;
  return numeros.length > max ? `${numeros.slice(0, max).join(', ')} et ${numeros.length - max} autres` : numeros.join(', ');
}

// La proposition de securite vient en premier : si la note est coupee, c'est la fin qui part.
function construireNote(r, regles, sansMateriel) {
  const lignes = [];
  if (r.securite_proposee) {
    lignes.push(`Nature de sécurité proposée : ${r.securite_proposee} (mots-clés : ${r.indices.securite.join(', ')}). NON appliquée : le ticket est compté dans « Sécurité à qualifier » (suspicion : ${r.suspicion_securite}) ; l'informatique la vérifie et, si elle se confirme, applique le niveau de sécurité depuis la fiche du ticket.`);
  }
  if (r.indices.nature.length && !r.securite_proposee) lignes.push(`Nature retenue : ${r.nature_code} (mots-clés : ${r.indices.nature.join(', ')}).`);
  else if (r.indices.natureDouteuse && !r.securite_proposee) lignes.push(`Nature douteuse : valeur de repli « ${r.nature_code} » conservée.`);
  if (r.indices.criticite.length) lignes.push(`Criticité retenue : ${r.criticite} (mots-clés : ${r.indices.criticite.join(', ')}).`);
  else if (r.indices.criticiteDouteuse) lignes.push(`Criticité douteuse (signaux contradictoires) : valeur de repli « ${r.criticite} » conservée.`);
  if (r.asset_identifiant && !sansMateriel) lignes.push(`Matériel : ${r.asset_identifiant} (numéro d'inventaire trouvé dans le texte).`);
  if (r.asset_identifiant && sansMateriel) {
    lignes.push(`Matériel : ${r.asset_identifiant} trouvé dans le texte mais refusé par Kikan (inconnu, hors périmètre ou affecté à un autre salarié) : ticket créé sans matériel.`);
  }
  if (r.indices.inventaireAmbigu.length) lignes.push(`Plusieurs numéros d'inventaire trouvés, aucun retenu : ${citerNumeros(r.indices.inventaireAmbigu, regles)}.`);
  if (!lignes.length) return '';
  return couper(`Analyse automatique du mail (règles, sans IA), à vérifier.\n${lignes.join('\n')}`, regles.limites.note);
}

// Entree : sujet et texte brut du mail. Sortie : champs a envoyer a Kikan + note interne. Ne leve jamais d'exception.
function analyserMail(sujet, texte, regles = REGLES) {
  const titre = nettoyerTitre(sujet, regles);
  const description = nettoyerDescription(texte, regles);
  const titreN = titre === regles.repli.titre ? ' ' : normaliser(sansInventaire(titre, regles)); // le titre de repli n'est pas un indice
  const corpsN = normaliser(sansInventaire(texteUtile(description), regles));

  const nature = choisirNature(titreN, corpsN, regles);
  const securite = proposerSecurite(titreN, normaliser(description), regles);
  const criticite = choisirCriticite(titreN, corpsN, regles);
  const numeros = trouverInventaire(titre + '\n' + texteUtile(description), regles);

  const r = {
    titre,
    description: description || null,
    // Une proposition de securite laisse la nature de repli (un portable vole n'est pas une "panne") ; ceinture : une nature
    // de securite n'est jamais appliquee, quelle que soit la table.
    nature_code: securite || regles.natures.some((n) => n.securite && n.code === nature.code) ? regles.repli.nature : nature.code,
    criticite: criticite.code,
    asset_identifiant: numeros.length === 1 ? numeros[0] : null,
    securite_proposee: securite ? securite.code : null,
    // Liste fermee de Kikan : toute autre valeur de la table (faute de frappe) vaut « aucune » plutot qu'un refus du ticket entier.
    suspicion_securite: securite && ['phishing', 'vol'].includes(securite.suspicion) ? securite.suspicion : 'aucune',
    indices: {
      nature: nature.mots, natureDouteuse: nature.douteux,
      criticite: criticite.mots, criticiteDouteuse: criticite.douteux,
      securite: securite ? securite.mots : [], inventaireAmbigu: numeros.length > 1 ? numeros : [],
    },
  };
  r.note = construireNote(r, regles, false);
  r.noteSansMateriel = construireNote(r, regles, true);
  return r;
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = { REGLES, analyserMail, nettoyerTitre, nettoyerDescription, normaliser };
}
