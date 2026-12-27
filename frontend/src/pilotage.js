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

// Logique d'affichage du domaine Pilotage et administration (Rapports, Statistiques, RGPD, Import, Comptes, Stockage,
// Sauvegarde, Journal d'audit) : fonctions pures, testees par pilotage.test.js. Les regles metier et les droits restent au
// serveur ; ici, des libelles, des mises en forme et la forme des donnees envoyees (inchangee).
import { t, tn } from "./i18n.js";
import { largeurBarre } from "./parc.js";

// Horodatage du serveur (UTC, "AAAA-MM-JJTHH:MM:SS") tronque a la minute, comme avant la charte.
export const horodatage = (d, vide) => (d ? String(d).replace("T", " ").slice(0, 16) : (vide ?? t("accueil.pilotage.jamais")));

// ---- Rapports ----

// Les lignes du rapport n'ont pas d'identifiant : leur rang sert de cle de ligne.
export const lignesNumerotees = (lignes = []) => lignes.map((l, i) => ({ ...l, _rang: i }));

// Adresse de lecture et d'export des detentions (sans parametre de pagination : les exports restent complets).
export const urlDetentions = (format, entiteId = "") => `/reports/holdings?format=${format}${entiteId ? `&entite_id=${entiteId}` : ""}`;

// ---- Statistiques ----

// Repartition en barres : chaque ligne garde son libelle et son nombre, la barre (dessin) est proportionnelle au plus grand.
export function barres(items = [], valeur = "count", libelle = (i) => i.label) {
  const max = Math.max(0, ...items.map((i) => Number(i[valeur]) || 0));
  return items.map((it, rang) => ({ rang, libelle: libelle(it), nombre: Number(it[valeur]) || 0, part: largeurBarre(Number(it[valeur]) || 0, max) }));
}

export const heures = (v) => (v === null || v === undefined ? "-" : `${v} h`);

// Filtres actifs envoyes au serveur dans l'adresse de lecture (entite, periode, nature, criticite : aucune donnee personnelle).
export function requeteStats(chemin, format, filtres = {}) {
  const p = new URLSearchParams({ format });
  for (const [cle, valeur] of Object.entries(filtres)) if (valeur) p.set(cle, valeur);
  return `${chemin}?${p}`;
}

// Mois court (« 2026-12 » devient « déc. 26 » en fr, « Dec 26 » en en) pour l'axe de la courbe ; un mois inconnu reste tel quel.
export const libelleMois = (mois) => {
  const m = /^(\d{4})-(\d{2})$/.exec(String(mois || ""));
  const num = m ? Number(m[2]) : 0;
  if (num < 1 || num > 12) return String(mois || "-");
  return `${t(`accueil.pilotage.mois.${m[2]}`)} ${m[1].slice(2)}`;
};

// Geometrie de la courbe « crees et resolus par mois » (vue Tickets, refonte Nuit lot F) : echelle arrondie au multiple de
// 4 superieur (4 au minimum), cinq lignes de grille, un point par mois recu (le serveur n'envoie que les mois qui ont des
// tickets : un mois sans ticket n'existe pas, un mois a 0 sur une serie existe). Tout est calcule ici (testes unitaires :
// echelles, mois a 0, mois unique) ; l'ecran ne fait que tracer, par attributs et classes CSS. Le tableau bascule reste
// l'equivalent accessible complet : la courbe ne porte aucune valeur qui manque au tableau.
export function courbeTickets(evolution = []) {
  const recus = (evolution || []).map((m) => ({ mois: m.mois, crees: Number(m.crees) || 0, resolus: Number(m.resolus) || 0 }));
  if (recus.length === 0) return null;
  const largeur = 720, hauteur = 300, gauche = 40, droite = 16, haut = 24, bas = 46;
  const x0 = gauche, x1 = largeur - droite, y0 = haut, y1 = hauteur - bas;
  const maxBrut = Math.max(0, ...recus.flatMap((p) => [p.crees, p.resolus]));
  const max = Math.max(4, Math.ceil(maxBrut / 4) * 4);
  const pasX = recus.length > 1 ? (x1 - x0) / (recus.length - 1) : 0;
  const x = (i) => x0 + i * pasX;
  const y = (v) => y0 + (y1 - y0) * (1 - v / max);
  const arrondi = (v) => Math.round(v * 10) / 10;
  // Une etiquette de mois sur « pasMois » (la derniere toujours) : jamais superposees, meme sur deux ans de donnees.
  const pasMois = Math.max(1, Math.ceil(recus.length / 12));
  const trace = (serie) => recus.map((p, i) => `${i ? "L" : "M"}${arrondi(x(i))} ${arrondi(y(p[serie]))}`).join(" ");
  return {
    largeur, hauteur, x0, x1, max,
    grille: [0, 1, 2, 3, 4].map((i) => {
      const valeur = (max * i) / 4;
      return { valeur: arrondi(valeur), y: arrondi(y(valeur)), xTexte: x0 - 8, yTexte: arrondi(y(valeur) + 4) };
    }),
    mois: recus.map((p, i) => ({ label: libelleMois(p.mois), x: arrondi(x(i)), y: y1 + 20, affiche: i % pasMois === 0 || i === recus.length - 1 })),
    points: recus.map((p, i) => ({ ...p, x: arrondi(x(i)), yC: arrondi(y(p.crees)), yR: arrondi(y(p.resolus)) })),
    cheminC: recus.length > 1 ? trace("crees") : "",
    cheminR: recus.length > 1 ? trace("resolus") : "",
    totaux: { crees: recus.reduce((t, p) => t + p.crees, 0), resolus: recus.reduce((t, p) => t + p.resolus, 0) },
    periode: { premier: libelleMois(recus[0].mois), dernier: libelleMois(recus[recus.length - 1].mois) },
  };
}

// ---- Sauvegarde ----

export const horodatageUtc = (d) => (d ? `${horodatage(d)} (UTC)` : t("accueil.pilotage.jamais"));

export function tailleSauvegarde(n) {
  if (n == null) return "-";
  return n > 1048576 ? `${(n / 1048576).toFixed(1)} Mio` : `${Math.max(1, Math.round(n / 1024))} Kio`;
}

export const etatSauvegarde = (s) => (s?.alerte
  ? { libelle: t("accueil.pilotage.sauvegarde_verifier"), ton: "danger" }
  : { libelle: t("accueil.pilotage.sauvegarde_a_jour"), ton: "ok" });

// Avertissement de la sauvegarde (hors alerte de retard ou d'echec) : une ancienne cle de scellement en clair reste dans /certs.
export const avertissementSauvegarde = (s) => (s?.avertissement === "cle_en_clair" ? "cle_en_clair" : null);

// ---- Stockage ----

export const EMPLACEMENTS = {
  local: "Volume local",
  smb: "Lecteur réseau (SMB)",
  webdav: "Partage web (WebDAV)",
  sharepoint: "SharePoint Online",
  docuware: "DocuWare",
};
const DESCRIPTIONS_CLES = {
  site: "accueil.pilotage.desc.site",
  bibliotheque: "accueil.pilotage.desc.bibliotheque",
  dossier: "accueil.pilotage.desc.dossier",
  armoire: "accueil.pilotage.desc.armoire",
  champs_associes: "accueil.pilotage.desc.champs_associes",
};

export const libelleEmplacement = (code) => (Object.hasOwn(EMPLACEMENTS, code) ? t(`accueil.pilotage.emplacement.${code}`) : code);

// Description d'un emplacement (site, bibliotheque...) : paires libelle / valeur, jamais de secret (le serveur n'en renvoie pas).
export function descriptionEmplacement(description) {
  return Object.entries(description || {}).map(([k, v]) => ({
    cle: k,
    libelle: DESCRIPTIONS_CLES[k] ? t(DESCRIPTIONS_CLES[k]) : k,
    valeur: Array.isArray(v) ? v.join(", ") : String(v),
  }));
}

export const resultatTest = (r) => t("accueil.pilotage.resultat_test", {
  statut: r.ok ? t("accueil.pilotage.test_ok") : t("accueil.pilotage.test_echec"),
  backend: libelleEmplacement(r.backend),
  detail: r.detail,
  ms: r.latency_ms,
});

export const mio = (octets) => `${((octets || 0) / (1024 * 1024)).toFixed(1)} Mio`;

// ---- Comptes ----

export const ROLES_COMPTE = [["informatique", "Informatique"], ["rh", "RH"], ["lecture", "Lecture seule"]];
const ROLES_CONNUS = new Set(["informatique", "rh", "lecture"]);
export const libelleRole = (role) => (ROLES_CONNUS.has(role) ? t(`accueil.pilotage.role.${role}`) : role);

export function libellePerimetre(compte, entites = []) {
  if (compte.role === "informatique" || compte.portee_globale) return t("accueil.pilotage.perimetre_global");
  if (!compte.entites?.length) return t("accueil.pilotage.perimetre_aucun");
  return compte.entites.map((id) => entites.find((e) => e.id === id)?.nom || "?").join(", ");
}

export function origineCompte(compte) {
  if (compte.source_auth === "sso") return "Microsoft 365";
  if (compte.source_auth === "ldap") return "AD / LDAP";
  return compte.sso_lie ? t("accueil.pilotage.origine_local_sso") : t("accueil.pilotage.origine_local");
}

// Actions offertes sur un compte (les droits restent verifies par le serveur) : memes conditions qu'avant la charte.
export function actionsCompte(compte, moi) {
  const local = compte.source_auth === "local";
  return {
    reinitialiser: local,
    lier: local && !compte.sso_lie,
    delier: local && Boolean(compte.sso_lie || compte.sso_upn),
    desactiver: compte.actif && !moi,
    reactiver: !compte.actif,
    secours: local,
  };
}

// Perimetre envoye au serveur : rien pour un compte informatique (toute l'organisation), sinon globale ou entites choisies.
export const champsPerimetre = (role, portee) => (role === "informatique" ? {} : { portee_globale: portee.globale, entites: portee.ids });

export function corpsCreationCompte(form) {
  return {
    username: form.username, role: form.role, nom_affiche: form.nom_affiche || null, email: form.email || null,
    ...champsPerimetre(form.role, form.portee),
  };
}

export function corpsModificationCompte(edition) {
  // Compte du portail : l'adresse vient de la fiche du salarie, elle n'est pas envoyee.
  const adresse = edition.role === "demandeur" ? {} : { email: edition.email };
  return { nom_affiche: edition.nom_affiche, ...adresse, role: edition.role, ...champsPerimetre(edition.role, edition.portee) };
}

export const editionCompte = (a) => ({
  id: a.id, username: a.username, sso_lie: a.sso_lie, nom_affiche: a.nom_affiche || "", email: a.email || "", role: a.role,
  portee: { globale: a.role !== "informatique" && a.portee_globale, ids: a.entites || [] },
});

// ---- Import ----

export function etatLotImport(lot) {
  return lot.statut === "annule"
    ? { libelle: t("accueil.pilotage.lot_annule", { date: horodatage(lot.annule_le, "") }), ton: "neutre" }
    : { libelle: t("accueil.pilotage.lot_actif"), ton: "ok" };
}

export const actionLigneImport = (action, termine) => (action === "creer"
  ? (termine ? t("accueil.pilotage.ligne_creee") : t("accueil.pilotage.ligne_sera_creee"))
  : t("accueil.pilotage.ligne_ignoree"));

export function formatFichierImport(r) {
  if (r.feuille) {
    const autres = r.feuilles_ignorees ? tn("accueil.pilotage.import_autres_feuilles", r.feuilles_ignorees) : "";
    return t("accueil.pilotage.import_excel", { feuille: r.feuille, autres });
  }
  return t("accueil.pilotage.import_csv", {
    encodage: r.encodage,
    separateur: r.separateur === ";" ? t("accueil.pilotage.sep_point_virgule") : t("accueil.pilotage.sep_virgule"),
  });
}

// ---- RGPD ----

// Encadre « À traiter » : une ligne par file non vide, dans l'ordre du traitement.
export function aTraiterRgpd(etat, echus = 0) {
  if (!etat) return [];
  return [
    etat.candidats > 0 && tn("accueil.pilotage.rgpd_candidats", etat.candidats),
    etat.tickets_clos > 0 && tn("accueil.pilotage.rgpd_tickets_clos", etat.tickets_clos),
    etat.tickets_stats > 0 && tn("accueil.pilotage.rgpd_tickets_stats", etat.tickets_stats),
    etat.audit > 0 && tn("accueil.pilotage.rgpd_audit", etat.audit),
    echus > 0 && tn("accueil.pilotage.rgpd_echus", echus),
    etat.ged_echus > 0 && tn("accueil.pilotage.rgpd_ged", etat.ged_echus),
    etat.a_deplacer > 0 && tn("accueil.pilotage.rgpd_a_deplacer", etat.a_deplacer),
  ].filter(Boolean);
}

// Reglages de conservation envoyes au serveur (valeurs par defaut d'avant la charte si un champ manque).
export function corpsRetention(reg) {
  return {
    mois: Number(reg.mois),
    delai_grace_jours: Number(reg.delai_grace_jours),
    retention_tickets_clos_mois: Number(reg.retention_tickets_clos_mois ?? 24),
    retention_violations_mois: Number(reg.retention_violations_mois ?? 60),
    retention_stats_tickets_mois: Number(reg.retention_stats_tickets_mois ?? 60),
    retention_audit_mois: Number(reg.retention_audit_mois ?? 0),
    retention_reprise_audit_mois: Number(reg.retention_reprise_audit_mois ?? 60),
    purge_audit_planifiee: Boolean(reg.purge_audit_planifiee),
    retention_vm_disparues_mois: Number(reg.retention_vm_disparues_mois ?? 12),
  };
}

// Seuls les reglages modifies depuis le chargement sont envoyes : un reglage change ailleurs n'est pas ecrase.
export function corpsRetentionModifie(enregistre, reg) {
  const courant = corpsRetention(reg);
  if (!enregistre) return courant;
  const avant = corpsRetention(enregistre);
  return Object.fromEntries(Object.entries(courant).filter(([cle, val]) => val !== avant[cle]));
}

export function estErreurBaisseConservation(ex) {
  if (!ex || ex.status !== 409) return false;
  try { return JSON.parse(ex.message).code === "baisse_conservation_confirmation_requise"; } catch { return false; }
}

const MAX_REPRISES_CONSERVATION = 5;

// Enregistre les reglages de la carte RGPD. Si la conservation des VM disparues baisse (a l'ecran ou apres
// une hausse concurrente refusee par le serveur en 409), relit la valeur actuelle et fait confirmer avant d'ecrire.
export async function enregistrerRetentionRgpd({ enregistre, reg, lireServeur, confirmerBaisse, envoyer }) {
  const corps = corpsRetentionModifie(enregistre, reg);
  if (Object.keys(corps).length === 0) return { enregistre: false, annule: false, maj: null, corps };
  if (!("retention_vm_disparues_mois" in corps)) {
    const maj = await envoyer(corps);
    return { enregistre: true, annule: false, maj, corps };
  }
  const cible = corps.retention_vm_disparues_mois;
  let envoi = { ...corps };
  let refLocale = Number(enregistre?.retention_vm_disparues_mois);
  let forcerConfirmation = Number.isFinite(refLocale) && cible >= 1 && cible < refLocale;

  for (let essai = 0; essai < MAX_REPRISES_CONSERVATION; essai += 1) {
    if (forcerConfirmation) {
      const frais = await lireServeur();
      const avant = Number(frais.retention_vm_disparues_mois);
      if (Number.isFinite(avant) && cible < avant) {
        const base = t("exploitation.rgpd.baisse_vm_message", { mois: cible });
        const changeEntreTemps = avant !== refLocale;
        const message = changeEntreTemps
          ? `${base} ${t("exploitation.rgpd.baisse_conservation_actuelle_mois", { avant })}`
          : base;
        const ok = await confirmerBaisse({ avant, apres: cible, changeEntreTemps, message });
        if (!ok) return { enregistre: false, annule: true, maj: frais, corps };
        envoi = { ...corps, retention_vm_disparues_mois_actuelle: avant };
        refLocale = avant;
      } else {
        envoi = { ...corps };
      }
      forcerConfirmation = false;
    }
    try {
      const maj = await envoyer(envoi);
      return { enregistre: true, annule: false, maj, corps };
    } catch (ex) {
      if (!estErreurBaisseConservation(ex) || essai + 1 >= MAX_REPRISES_CONSERVATION) throw ex;
      forcerConfirmation = true;
    }
  }
  return { enregistre: false, annule: false, maj: null, corps };
}

// Enregistre la conservation des demandes de poste avec controle de baisse concurrente (modele identique).
export async function enregistrerDemandesPoste({ enregistre, mois, lireApercu, confirmerBaisse, envoyer }) {
  let envoi = { retention_demandes_poste_mois: mois };
  let refLocale = Number(enregistre);
  let forcerConfirmation = Number.isInteger(mois) && mois >= 1 && mois <= 60 && Number.isFinite(refLocale) && mois < refLocale;

  for (let essai = 0; essai < MAX_REPRISES_CONSERVATION; essai += 1) {
    if (forcerConfirmation) {
      const apercu = await lireApercu();
      const avant = Number(apercu.retention_demandes_poste_mois);
      if (Number.isFinite(avant) && mois < avant) {
        const nb = apercu.demandes_poste_a_purger ?? 0;
        const enAttente = apercu.demandes_poste_en_attente_a_purger ?? 0;
        const base = messageBaisseDemandesPoste(mois, nb, enAttente);
        const changeEntreTemps = avant !== refLocale;
        const message = changeEntreTemps
          ? `${base} ${t("exploitation.rgpd.baisse_conservation_actuelle_mois", { avant })}`
          : base;
        const ok = await confirmerBaisse({ avant, apres: mois, changeEntreTemps, message });
        if (!ok) return { enregistre: false, annule: true, maj: apercu };
        envoi = { retention_demandes_poste_mois: mois, retention_demandes_poste_mois_actuelle: avant };
        refLocale = avant;
      } else {
        envoi = { retention_demandes_poste_mois: mois };
      }
      forcerConfirmation = false;
    }
    try {
      const maj = await envoyer(envoi);
      return { enregistre: true, annule: false, maj };
    } catch (ex) {
      if (!estErreurBaisseConservation(ex) || essai + 1 >= MAX_REPRISES_CONSERVATION) throw ex;
      forcerConfirmation = true;
    }
  }
  return { enregistre: false, annule: false, maj: null };
}

// Duree calculee par le serveur pour la trace d'une reprise ; 0 : illimitee, comme le journal d'audit.
export function dureeTraceAppliquee(reg) {
  const mois = reg.retention_reprise_audit_appliquee_mois;
  if (mois == null) return "";
  return mois === 0 ? t("accueil.pilotage.trace_appliquee_illimitee") : t("accueil.pilotage.trace_appliquee", { mois });
}

// Confirmation avant baisse de la conservation des demandes de poste : total et part en attente (si > 0).
export function messageBaisseDemandesPoste(mois, total, enAttente = 0) {
  if (!total) return t("exploitation.rgpd.baisse_demandes_poste_aucune", { mois });
  if (enAttente > 0) return tn("exploitation.rgpd.baisse_demandes_poste_message_avec_attente", total, { mois, enAttente });
  return tn("exploitation.rgpd.baisse_demandes_poste_message", total, { mois });
}

// N'efface de l'etat de saisie que les champs effectivement envoyes par le formulaire enregistre.
export function effacerChampsEnvoyes(saisie, corps) {
  for (const cle of Object.keys(corps || {})) delete saisie[cle];
  return saisie;
}

export const typeDocumentRgpd = (d) => (d.type_doc === "piece_jointe" ? t("accueil.pilotage.type_piece_jointe") : t("accueil.pilotage.type_pdf_scelle"));

// ---- Journal d'audit ----

// Date d'une entree, a la seconde (UTC, comme l'en-tete de colonne le dit).
export const horodatageAudit = (ts) => String(ts || "").replace("T", " ").slice(0, 19);
