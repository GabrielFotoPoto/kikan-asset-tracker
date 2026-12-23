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

import { suffixeDetailTechnique } from "./erreursDetail.js";
import { nomServi } from "./fichiers.js";
import { DICTIONNAIRES, LANGUE_DEFAUT, langueActive, t } from "./i18n.js";
import { marquerSessionExpiree } from "./sessionChrono.js";

const BASE = "/api";

// La session est un cookie HttpOnly pose par l'API : le JavaScript ne voit jamais le jeton (une faille XSS ne peut pas le voler).
// Seul un indicateur NON secret est gardé, pour ne pas interroger /auth/me (et provoquer un 401 journalise) a chaque
// visite d'un utilisateur deconnecte. Le serveur reste seul juge de la validite de la session.
const SESSION_HINT = "kikan_session";
try { localStorage.removeItem("kikan_token"); } catch { /* ignore */ }  // ancien stockage du jeton : purge

export function hasSession() {
  try { return localStorage.getItem(SESSION_HINT) === "1"; } catch { return false; }
}
export function setSession(on) {
  try { on ? localStorage.setItem(SESSION_HINT, "1") : localStorage.removeItem(SESSION_HINT); } catch { /* ignore */ }
}

// En-tete obligatoire sur toute requete qui modifie quand la session passe par le cookie (protection CSRF : un site tiers
// ne peut pas l'ajouter sans autorisation CORS, que l'API n'accorde pas).
const CSRF = { "X-Kikan-Request": "1" };

// Ferme la session : le serveur efface le cookie et revoque le jeton avant de rendre la main.
// keepalive : laisse la requete aboutir meme si l'onglet se ferme pendant la deconnexion.
// Si le serveur ne repond pas (reseau coupe, serveur fige), on rend la main apres delaiMaxMs : l'indicateur local est deja
// efface et l'appelant ne reste pas bloque ; la requete keepalive continue seule.
export const ATTENTE_MAX_DECONNEXION_MS = 5000;
export async function endSession(delaiMaxMs = ATTENTE_MAX_DECONNEXION_MS) {
  setSession(false);
  const requete = fetch(BASE + "/auth/logout", { method: "POST", headers: CSRF, keepalive: true }).catch(() => {});
  let minuteur;
  const delai = new Promise((resolve) => { minuteur = setTimeout(resolve, delaiMaxMs); });
  try { await Promise.race([requete, delai]); } finally { clearTimeout(minuteur); }
}

// En-tete Retry-After (secondes) : entier strictement positif ou null si absent ou illisible.
export function lireRetryAfter(valeur) {
  if (valeur == null) return null;
  const texte = String(valeur).trim();
  if (!/^\d+$/.test(texte)) return null;
  const secondes = Number(texte);
  return Number.isSafeInteger(secondes) && secondes > 0 ? secondes : null;
}

// Libelle FR/EN affiche dans Palette et Autocomplete sur un 429 (repli sans nombre si Retry-After est absent).
export function messagePlafondRecherche(secondes) {
  const n = lireRetryAfter(secondes);
  return n ? t("erreurs.api.trop_de_recherches", { secondes: n }) : t("erreurs.api.trop_de_recherches_court");
}

// Erreur de l'API : garde le code HTTP (et Retry-After si present) pour que l'appelant choisisse son message.
function erreurApi(status, text, retryAfter = null) {
  const e = new Error(text || t("erreurs.api.erreur_http", { status }));
  e.status = status;   // code HTTP, pour les pages qui distinguent 401, 404, 409, 410, 429...
  if (retryAfter != null) e.retryAfter = retryAfter;
  return e;
}

// Sur ces routes, un 401 veut dire « identifiants refuses », pas « session expiree » : la session n'existe pas encore.
const ROUTES_SANS_SESSION = ["/auth/login"];

// avecTotal : renvoie aussi le nombre total d'elements (en-tete X-Total-Count) pour les listes paginees par le serveur.
// Un 401 peut etre tardif : la requete est partie avec l'ancien cookie, puis une prolongation reussie dans un autre onglet a
// pose le nouveau (le cookie est partage). On relit la session avant de deconnecter ; si elle est ouverte, la requete est
// rejouee une fois avec le cookie courant (un 401 ne s'execute jamais cote serveur), sauf la prolongation elle-meme.
const SANS_REJEU = ["/auth/session/prolonger"];
// Ce controle peut lui-meme partir avec l'ancien cookie si la reponse de la prolongation n'est pas encore arrivee : sur un
// 401, il est refait une seule fois, apres un court delai.
const DELAI_SECOND_CONTROLE_MS = 300;
const lireSession = () => fetch(BASE + "/auth/session", { headers: CSRF });
async function sessionToujoursOuverte() {
  try {
    let res = await lireSession();
    if (res.status === 401) {
      await new Promise((resolve) => setTimeout(resolve, DELAI_SECOND_CONTROLE_MS));
      res = await lireSession();
    }
    return res.ok;
  } catch { return false; }
}

// Sur un 401 : rend la main pour un unique rejeu, ou leve (session fermee, second 401, prolongation).
async function verifier401(path, rejoue) {
  if (path !== "/auth/session" && !rejoue && await sessionToujoursOuverte()) {
    if (SANS_REJEU.includes(path)) throw Object.assign(erreurApi(401, t("erreurs.api.session_prolongee")), { sessionOuverte: true });
    return;
  }
  setSession(false);
  marquerSessionExpiree();  // l'ecran de connexion dit « Session expirée »
  window.dispatchEvent(new Event("kikan-unauth"));
  throw erreurApi(401, t("erreurs.api.session_expiree"));
}

async function req(path, opts = {}) {
  const { avecTotal, rejoue, ...init } = opts;
  const headers = { "Content-Type": "application/json", ...CSRF, ...(init.headers || {}) };

  const res = await fetch(BASE + path, { ...init, headers });

  if (res.status === 401 && !ROUTES_SANS_SESSION.includes(path)) {
    await verifier401(path, rejoue);
    return req(path, { ...opts, rejoue: true });
  }
  if (!res.ok) throw erreurApi(res.status, await res.text(), lireRetryAfter(res.headers.get("Retry-After")));
  if (res.status === 204) return null;
  const ct = res.headers.get("content-type") || "";
  const data = ct.includes("application/json") ? await res.json() : res;
  if (!avecTotal) return data;
  const total = Number(res.headers.get("X-Total-Count"));
  return { data, total: Number.isFinite(total) && res.headers.has("X-Total-Count") ? total : data.length };
}

export async function downloadFile(path, filename, rejoue = false) {
  const headers = { ...CSRF };
  const res = await fetch(BASE + path, { headers });
  if (res.status === 401) {
    await verifier401(path, rejoue);
    return downloadFile(path, filename, true);
  }
  if (!res.ok) throw new Error((await res.text()) || t("erreurs.api.erreur_http", { status: res.status }));
  const blob = await res.blob();
  // Le nom propose par le serveur (en-tete Content-Disposition) prime sur le nom par defaut de l'appelant.
  const served = nomServi(res.headers.get("Content-Disposition"));
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = served || filename || "telechargement";
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

// Depot de fichier (multipart) : le navigateur fixe lui-meme le type de contenu et la separation.
// Un 401 est refuse avant toute ecriture : le rejeu unique ne depose pas le fichier deux fois.
export async function postForm(path, form, rejoue = false) {
  const headers = { ...CSRF };
  const res = await fetch(BASE + path, { method: "POST", headers, body: form });
  if (res.status === 401) {
    await verifier401(path, rejoue);
    return postForm(path, form, true);
  }
  if (!res.ok) throw new Error((await res.text()) || t("erreurs.api.erreur_http", { status: res.status }));
  return res.json();
}

// Image protegee par la session, renvoyee sous forme d'URL data: (la CSP n'autorise pas blob:).
export async function fetchDataUrl(path) {
  const headers = { ...CSRF };
  const res = await fetch(BASE + path, { headers });
  if (!res.ok) throw new Error((await res.text()) || t("erreurs.api.erreur_http", { status: res.status }));
  const blob = await res.blob();
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.onerror = () => reject(new Error(t("erreurs.api.image_illisible")));
    r.readAsDataURL(blob);
  });
}

// Message lisible a partir d'une erreur de l'API ({"detail": "...", "code": "..."}).
// En anglais, un code connu dans le dictionnaire "erreurs" est traduit ; un code absent retombe sur le detail francais.
// Un 422 porte une liste d'erreurs Pydantic : chaque entree devient une phrase dans la langue active nommant le champ
// quand son libelle est connu. L'entree "input" d'une erreur Pydantic peut contenir une donnee saisie (mot de
// passe, donnee personnelle) : elle n'est jamais lue ni affichee. Un detail ni chaine ni liste connue donne un
// message generique, jamais un objet rendu tel quel (qui ferait planter le rendu React).

const CHAMPS_CONNUS = [
  "username", "password", "ancien_mot_de_passe", "nouveau_mot_de_passe", "confirmation",
  "email", "nom_affiche", "matricule", "prenom", "nom", "service", "entite",
  "numero_serie", "identifiant_interne", "type", "marque", "modele",
  "titre", "description", "criticite", "securite", "application", "niveau",
  "code", "libelle", "date_sortie", "upn",
];

// Getters dynamiques sur le dictionnaire i18n : LIBELLES_CHAMPS[champ] suit la langue active
// sans obliger les appelants (ex. State.jsx) a changer de contrat.
export const LIBELLES_CHAMPS = {};
for (const champ of CHAMPS_CONNUS) {
  Object.defineProperty(LIBELLES_CHAMPS, champ, {
    enumerable: true,
    get: () => t(`erreurs.champ.${champ}`),
  });
}

// loc d'une erreur Pydantic vaut par ex. ["body", "username"] : le champ est le dernier element,
// sauf quand il ne designe que le conteneur ("body", "query"...).
function champDepuisLoc(loc) {
  if (!Array.isArray(loc) || loc.length === 0) return null;
  const dernier = loc[loc.length - 1];
  if (typeof dernier !== "string") return null;
  return ["body", "query", "path", "header", "cookie"].includes(dernier) ? null : dernier;
}

// Phrase dans la langue active pour un type Pydantic courant ; null sinon (retombe sur le message generique).
// Seuls msg, type et le contexte numerique (ctx) sont lus : jamais "input", jamais le pattern brut.
// Un ctx absent ou non numerique ne doit jamais produire « undefined » dans la phrase.
function phraseErreur(e) {
  const ctx = e.ctx && typeof e.ctx === "object" ? e.ctx : {};
  const nombre = (v) => (typeof v === "number" && Number.isFinite(v) ? String(v) : null);
  switch (e.type) {
    case "missing": return t("erreurs.validation.obligatoire");
    case "string_too_short": { const n = nombre(ctx.min_length); return n === null ? t("erreurs.validation.trop_court") : t("erreurs.validation.trop_court_n", { n }); }
    case "string_too_long": { const n = nombre(ctx.max_length); return n === null ? t("erreurs.validation.trop_long") : t("erreurs.validation.trop_long_n", { n }); }
    case "string_pattern_mismatch": return t("erreurs.validation.format_invalide");
    case "int_parsing": return t("erreurs.validation.entier");
    case "greater_than_equal": { const n = nombre(ctx.ge); return n === null ? t("erreurs.validation.superieur_egal") : t("erreurs.validation.superieur_egal_n", { n }); }
    case "greater_than": { const n = nombre(ctx.gt); return n === null ? t("erreurs.validation.superieur") : t("erreurs.validation.superieur_n", { n }); }
    case "less_than_equal": { const n = nombre(ctx.le); return n === null ? t("erreurs.validation.inferieur_egal") : t("erreurs.validation.inferieur_egal_n", { n }); }
    case "less_than": { const n = nombre(ctx.lt); return n === null ? t("erreurs.validation.inferieur") : t("erreurs.validation.inferieur_n", { n }); }
    case "bool_parsing": return t("erreurs.validation.booleen");
    case "literal_error": return t("erreurs.validation.valeur_non_autorisee");
    case "value_error": {
      // Les validateurs metier du serveur levent des ValueError en francais : "Value error, ...".
      const m = String(e.msg || "").replace(/^Value error,\s*/i, "").trim();
      return m ? (m.endsWith(".") ? m : m + ".") : null;
    }
    default: return null;
  }
}

function texteParCode(code) {
  if (typeof code !== "string" || !code || langueActive() === LANGUE_DEFAUT) return null;
  const cle = `erreurs.code.${code}`;
  const dico = DICTIONNAIRES[langueActive()];
  if (dico && Object.hasOwn(dico, cle) && typeof dico[cle] === "string" && dico[cle] !== "") {
    return dico[cle];
  }
  return null;
}

// Le serveur n'a rien ecrit parce qu'une autre ecriture etait en cours : la saisie reste valable, l'appelant la garde.
export function estModificationConcurrente(ex) {
  try { return JSON.parse(ex.message).code === "modification_concurrente"; } catch { return false; }
}

export function errorText(ex) {
  let corps;
  try { corps = JSON.parse(ex.message); } catch { return ex.message; }
  if (!corps || typeof corps !== "object") return t("erreurs.validation.generique");
  const d = corps.detail;
  if (typeof d === "string") {
    const traduit = texteParCode(corps.code);
    return traduit === null ? d : traduit + suffixeDetailTechnique(corps.code, d);
  }
  if (!Array.isArray(d)) return t("erreurs.validation.generique");
  const phrases = [];
  for (const e of d) {
    if (!e || typeof e !== "object") continue;
    const champ = champDepuisLoc(e.loc);
    const libelle = champ && Object.hasOwn(LIBELLES_CHAMPS, champ) ? LIBELLES_CHAMPS[champ] : undefined;
    const phrase = phraseErreur(e);
    if (!phrase) continue;
    // Le message du serveur peut deja nommer le champ ("Identifiant invalide : ...") :
    // ne pas prefixer le libelle une seconde fois.
    const dejaNomme = libelle && phrase.toLowerCase().startsWith(libelle.toLowerCase());
    phrases.push(libelle && !dejaNomme
      ? t("erreurs.validation.champ_phrase", { champ: libelle, phrase })
      : phrase.charAt(0).toUpperCase() + phrase.slice(1));
  }
  return phrases.length ? phrases.join(" ") : t("erreurs.validation.generique");
}

// Premier champ identifiable d'une erreur 422, pour y poser le focus apres un envoi refuse.
export function champErreur(ex) {
  try {
    const d = JSON.parse(ex.message).detail;
    if (!Array.isArray(d)) return null;
    for (const e of d) {
      const champ = e && typeof e === "object" ? champDepuisLoc(e.loc) : null;
      if (champ) return champ;
    }
    return null;
  } catch { return null; }
}

export const api = {
  get: (p) => req(p),
  getPage: (p) => req(p, { avecTotal: true }),
  post: (p, b) => req(p, { method: "POST", body: JSON.stringify(b) }),
  put: (p, b) => req(p, { method: "PUT", body: JSON.stringify(b) }),
  del: (p) => req(p, { method: "DELETE" }),
};
