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

// Domaine Pilotage et administration (lot 5 de la charte) : libelles, mises en forme, donnees envoyees inchangees, minimisation
// du role lecture, et absence de style en ligne dans ses ecrans (preparation du retrait de 'unsafe-inline'). Donnees fictives.
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  actionLigneImport, actionsCompte, aTraiterRgpd, barres, corpsCreationCompte, corpsModificationCompte, corpsRetention,
  corpsRetentionModifie, dureeTraceAppliquee, courbeTickets, descriptionEmplacement, editionCompte, effacerChampsEnvoyes,
  enregistrerDemandesPoste, enregistrerRetentionRgpd, estErreurBaisseConservation, etatLotImport, etatSauvegarde,
  formatFichierImport, heures, horodatage, horodatageAudit, horodatageUtc, libelleMois, libellePerimetre, libelleRole,
  lignesNumerotees, messageBaisseDemandesPoste, origineCompte, requeteStats, resultatTest, tailleSauvegarde, typeDocumentRgpd,
} from "./pilotage.js";
import { definirLangue } from "./i18n.js";

test("lignes sans identifiant : le rang sert de clé, les données restent", () => {
  assert.deepEqual(lignesNumerotees([{ nom: "A" }, { nom: "B" }]), [{ nom: "A", _rang: 0 }, { nom: "B", _rang: 1 }]);
  assert.deepEqual(lignesNumerotees(undefined), []);
});

test("répartitions : barre proportionnelle au plus grand, nombre et libellé gardés", () => {
  const r = barres([{ label: "Haute", count: 4 }, { label: "Faible", count: 2 }, { label: "Critique", count: 0 }]);
  assert.deepEqual(r.map((l) => [l.libelle, l.nombre, l.part]), [["Haute", 4, 100], ["Faible", 2, 50], ["Critique", 0, 0]]);
  assert.deepEqual(barres([{ label: "Rien", count: 0 }]).map((l) => l.part), [0]);
  assert.equal(barres([{ entite: "Siège fictif", n: 3 }], "n", (i) => i.entite)[0].libelle, "Siège fictif");
});

test("statistiques : seuls les filtres remplis partent, dans l'ordre d'avant", () => {
  assert.equal(requeteStats("/stats", "json", { entite_id: "", du: "2026-01-01", au: "" }), "/stats?format=json&du=2026-01-01");
  assert.equal(requeteStats("/stats/tickets", "csv", { entite_id: "3", du: "", au: "", nature: "panne", criticite: "haute" }),
    "/stats/tickets?format=csv&entite_id=3&nature=panne&criticite=haute");
  assert.equal(heures(null), "-");
  assert.equal(heures(0), "0 h");
});

test("courbe : échelle arrondie au multiple de 4 supérieur, 4 au minimum, cinq lignes de grille", () => {
  const c = courbeTickets([{ mois: "2026-11", crees: 7, resolus: 5 }]);
  assert.equal(c.max, 8);
  assert.deepEqual(c.grille.map((g) => g.valeur), [0, 2, 4, 6, 8]);
  assert.equal(courbeTickets([{ mois: "2026-11", crees: 8, resolus: 2 }]).max, 8);
  assert.equal(courbeTickets([{ mois: "2026-11", crees: 0, resolus: 0 }]).max, 4);
  assert.equal(courbeTickets([{ mois: "2026-11", crees: 9, resolus: 0 }]).max, 12);
  assert.equal(libelleMois("2026-12"), "déc. 26");
  assert.equal(libelleMois("2026-01"), "janv. 26");
  assert.equal(libelleMois("2026-13"), "2026-13");
  assert.equal(libelleMois(null), "-");
});

test("courbe : mois à 0 dessinés, mois absents simplement non reçus, tracé et totaux exacts", () => {
  const c = courbeTickets([
    { mois: "2026-10", crees: 0, resolus: 0 },
    { mois: "2026-11", crees: 3, resolus: 0 },
    { mois: "2026-12", crees: 2, resolus: 4 },
  ]);
  assert.equal(c.max, 4);
  assert.deepEqual(c.points.map((p) => [p.crees, p.resolus]), [[0, 0], [3, 0], [2, 4]]);
  assert.equal(c.points[0].x, 40);
  assert.equal(c.points[2].x, 704);
  // Un mois sans création ni résolution garde son point, posé sur la ligne de base.
  assert.deepEqual(c.points[0], { mois: "2026-10", crees: 0, resolus: 0, x: 40, yC: 254, yR: 254 });
  assert.equal(c.cheminC, "M40 254 L372 81.5 L704 139");
  assert.equal(c.cheminR, "M40 254 L372 254 L704 24");
  assert.deepEqual(c.totaux, { crees: 5, resolus: 4 });
  assert.deepEqual(c.periode, { premier: "oct. 26", dernier: "déc. 26" });
  // Toutes les étiquettes affichées jusqu'à 12 mois, une sur deux ensuite, la dernière toujours.
  assert.ok(c.mois.every((m) => m.affiche));
  const long = courbeTickets(Array.from({ length: 13 }, (_, i) => ({ mois: `2026-${String(i + 1).padStart(2, "0")}`, crees: 1, resolus: 1 })));
  assert.deepEqual(long.mois.map((m) => m.affiche), [true, false, true, false, true, false, true, false, true, false, true, false, true]);
});

test("courbe : un seul mois reçu (aucun trait, marqueurs seuls), aucun mois (pas de courbe)", () => {
  const c = courbeTickets([{ mois: "2026-11", crees: 7, resolus: 5 }]);
  assert.equal(c.cheminC, "");
  assert.equal(c.cheminR, "");
  assert.deepEqual(c.points.map((p) => [p.x, p.yC, p.yR]), [[40, 52.8, 110.3]]);
  assert.equal(courbeTickets([]), null);
  assert.equal(courbeTickets(undefined), null);
});

test("sauvegarde : horodatage UTC, taille et état en mots", () => {
  assert.equal(horodatageUtc("2026-11-30T02:15:42"), "2026-11-30 02:15 (UTC)");
  assert.equal(horodatageUtc(null), "jamais");
  assert.equal(tailleSauvegarde(null), "-");
  assert.equal(tailleSauvegarde(10), "1 Kio");
  assert.equal(tailleSauvegarde(5 * 1048576), "5.0 Mio");
  assert.deepEqual(etatSauvegarde({ alerte: true }), { libelle: "À vérifier", ton: "danger" });
  assert.deepEqual(etatSauvegarde({ alerte: false }), { libelle: "À jour", ton: "ok" });
});

test("stockage : description en paires lisibles et résultat de test en toutes lettres", () => {
  assert.deepEqual(descriptionEmplacement({ site: "kikan-demo", champs_associes: ["Nom", "Date"] }),
    [{ cle: "site", libelle: "Site", valeur: "kikan-demo" }, { cle: "champs_associes", libelle: "Champs d'index associés", valeur: "Nom, Date" }]);
  assert.deepEqual(descriptionEmplacement(null), []);
  assert.equal(resultatTest({ ok: false, backend: "smb", detail: "délai dépassé", latency_ms: 12 }), "Échec - Lecteur réseau (SMB) : délai dépassé (12 ms)");
});

test("comptes : rôle, périmètre et origine en toutes lettres", () => {
  const entites = [{ id: 1, nom: "Siège fictif" }, { id: 2, nom: "Filiale fictive" }];
  assert.equal(libelleRole("lecture"), "Lecture seule");
  assert.equal(libellePerimetre({ role: "informatique", entites: [] }, entites), "Toute l'organisation");
  assert.equal(libellePerimetre({ role: "rh", portee_globale: false, entites: [] }, entites), "Aucune (à définir)");
  assert.equal(libellePerimetre({ role: "rh", portee_globale: false, entites: [2, 9] }, entites), "Filiale fictive, ?");
  assert.equal(origineCompte({ source_auth: "local", sso_lie: true }), "local + Microsoft 365");
  assert.equal(origineCompte({ source_auth: "ldap" }), "AD / LDAP");
});

test("comptes : actions offertes aux mêmes conditions qu'avant la charte", () => {
  const local = { source_auth: "local", actif: true, sso_lie: false, sso_upn: null };
  assert.deepEqual(actionsCompte(local, false), { reinitialiser: true, lier: true, delier: false, desactiver: true, reactiver: false, secours: true });
  assert.equal(actionsCompte(local, true).desactiver, false, "on ne se désactive pas soi-même");
  assert.equal(actionsCompte({ ...local, sso_upn: "x@exemple.test" }, false).delier, true, "liaison en attente : déliable");
  const sso = actionsCompte({ source_auth: "sso", actif: false }, false);
  assert.deepEqual(sso, { reinitialiser: false, lier: false, delier: false, desactiver: false, reactiver: true, secours: false });
});

test("comptes : corps envoyés inchangés, sans périmètre pour un compte informatique", () => {
  const portee = { globale: false, ids: [2] };
  assert.deepEqual(corpsCreationCompte({ username: "camille.essai", nom_affiche: "", email: "", role: "rh", portee }),
    { username: "camille.essai", role: "rh", nom_affiche: null, email: null, portee_globale: false, entites: [2] });
  assert.deepEqual(corpsCreationCompte({ username: "it.essai", nom_affiche: "IT", email: "it@exemple.test", role: "informatique", portee }),
    { username: "it.essai", role: "informatique", nom_affiche: "IT", email: "it@exemple.test" });
  const edition = editionCompte({ id: 7, username: "lecteur.essai", role: "lecture", portee_globale: true, entites: [], nom_affiche: null, email: null });
  assert.deepEqual(edition.portee, { globale: true, ids: [] });
  assert.deepEqual(corpsModificationCompte(edition), { nom_affiche: "", email: "", role: "lecture", portee_globale: true, entites: [] });
});

test("import : format du fichier, état d'un lot et action d'une ligne", () => {
  assert.equal(formatFichierImport({ feuille: "Salariés", feuilles_ignorees: 2 }), "Classeur Excel, feuille « Salariés » (2 autres feuilles ignorées).");
  assert.equal(formatFichierImport({ feuille: "Salariés", feuilles_ignorees: 1 }), "Classeur Excel, feuille « Salariés » (1 autre feuille ignorée).");
  assert.equal(formatFichierImport({ encodage: "utf-8", separateur: ";" }), "Encodage utf-8, séparateur point-virgule.");
  assert.deepEqual(etatLotImport({ statut: "actif" }), { libelle: "Actif", ton: "ok" });
  assert.deepEqual(etatLotImport({ statut: "annule", annule_le: "2026-11-29T10:05:00" }), { libelle: "Annulé le 2026-11-29 10:05", ton: "neutre" });
  assert.equal(actionLigneImport("creer", false), "Sera créée");
  assert.equal(actionLigneImport("creer", true), "Créée");
  assert.equal(actionLigneImport("ignorer", true), "Ignorée");
});

test("RGPD : files à traiter dans l'ordre, réglages envoyés comme avant", () => {
  assert.deepEqual(aTraiterRgpd(null), []);
  assert.deepEqual(aTraiterRgpd({ candidats: 2, tickets_clos: 0, audit: 3 }, 1),
    ["2 salariés à purger.", "3 entrées du journal d'audit à purger.", "1 document en quarantaine dont le délai de grâce est écoulé."]);
  assert.deepEqual(corpsRetention({ mois: "12", delai_grace_jours: "30" }), {
    mois: 12, delai_grace_jours: 30, retention_tickets_clos_mois: 24, retention_violations_mois: 60, retention_stats_tickets_mois: 60,
    retention_audit_mois: 0, retention_reprise_audit_mois: 60, purge_audit_planifiee: false, retention_vm_disparues_mois: 12,
  });
  assert.equal("retention_reprise_audit_appliquee_mois" in corpsRetention({ retention_reprise_audit_appliquee_mois: 84 }), false);
  assert.equal(corpsRetention({ retention_vm_disparues_mois: "6" }).retention_vm_disparues_mois, 6);
  assert.equal(typeDocumentRgpd({ type_doc: "piece_jointe" }), "Pièce jointe");
  assert.equal(typeDocumentRgpd({ type_doc: "remise" }), "PDF scellé");
});

test("RGPD : durée appliquée à la trace d'une reprise, telle que le serveur la renvoie", () => {
  assert.equal(dureeTraceAppliquee({}), "");
  assert.equal(dureeTraceAppliquee({ retention_reprise_audit_appliquee_mois: 84 }), "Durée appliquée : 84 mois.");
  assert.equal(dureeTraceAppliquee({ retention_reprise_audit_appliquee_mois: 0 }), "Durée appliquée : illimitée.");
});

test("RGPD : message de confirmation de baisse des demandes de poste (FR et EN, avec ou sans en attente)", () => {
  try {
    definirLangue("fr");
    assert.match(messageBaisseDemandesPoste(6, 0, 0), /Aucune demande/);
    assert.match(messageBaisseDemandesPoste(6, 2, 0), /^2 demandes/);
    assert.doesNotMatch(messageBaisseDemandesPoste(6, 2, 0), /en attente/);
    assert.match(messageBaisseDemandesPoste(6, 3, 1), /3 demandes.*dont 1 en attente/);
    assert.match(messageBaisseDemandesPoste(6, 1, 1), /1 demande.*dont 1 en attente/);
    definirLangue("en");
    assert.match(messageBaisseDemandesPoste(6, 0, 0), /No job role request/);
    assert.match(messageBaisseDemandesPoste(6, 2, 0), /^2 job role requests/);
    assert.doesNotMatch(messageBaisseDemandesPoste(6, 2, 0), /pending/);
    assert.match(messageBaisseDemandesPoste(6, 3, 1), /3 job role requests.*including 1 pending/);
    assert.match(messageBaisseDemandesPoste(6, 1, 1), /1 job role request.*including 1 pending/);
  } finally {
    definirLangue("fr");
  }
});

test("RGPD : enregistrer le grand formulaire ne vide pas les champs saisis hors envoi", () => {
  const saisie = {
    mois: "18",
    retention_demandes_poste_mois: "24",
    purge_audit_heure: "5",
  };
  effacerChampsEnvoyes(saisie, corpsRetention({ mois: "18", delai_grace_jours: "30" }));
  assert.deepEqual(saisie, {
    retention_demandes_poste_mois: "24",
    purge_audit_heure: "5",
  });
});

function erreurBaisse409() {
  const err = new Error(JSON.stringify({
    detail: "La durée de conservation a changé ou nécessite une confirmation : rechargez et confirmez la baisse",
    code: "baisse_conservation_confirmation_requise",
  }));
  err.status = 409;
  return err;
}

test("RGPD C2 : corpsRetentionModifie n'envoie que les champs modifies", () => {
  const enregistre = {
    mois: 12, delai_grace_jours: 30, retention_tickets_clos_mois: 24, retention_violations_mois: 60,
    retention_stats_tickets_mois: 60, retention_audit_mois: 0, retention_reprise_audit_mois: 60,
    purge_audit_planifiee: false, retention_vm_disparues_mois: 12,
  };
  assert.deepEqual(corpsRetentionModifie(enregistre, { ...enregistre, delai_grace_jours: "45" }), { delai_grace_jours: 45 });
  assert.deepEqual(corpsRetentionModifie(enregistre, { ...enregistre }), {});
});

test("RGPD C1+C3+C5 : baisse concurrente VM (12->24 par A, B saisit 18, puis 24->36 avant clic)", async () => {
  assert.equal(estErreurBaisseConservation(erreurBaisse409()), true);
  assert.equal(estErreurBaisseConservation(new Error("autre")), false);

  const enregistre = {
    mois: 12, delai_grace_jours: 30, retention_tickets_clos_mois: 24, retention_violations_mois: 60,
    retention_stats_tickets_mois: 60, retention_audit_mois: 0, retention_reprise_audit_mois: 60,
    purge_audit_planifiee: false, retention_vm_disparues_mois: 12,
  };
  // C5 : hausse directe sans confirmation
  let confirmations = 0;
  const envoyesC5 = [];
  const r5 = await enregistrerRetentionRgpd({
    enregistre,
    reg: { ...enregistre, retention_vm_disparues_mois: "24" },
    lireServeur: async () => ({ ...enregistre, retention_vm_disparues_mois: 12 }),
    confirmerBaisse: async () => { confirmations += 1; return true; },
    envoyer: async (corps) => { envoyesC5.push(corps); return { ...enregistre, ...corps }; },
  });
  assert.equal(r5.enregistre, true);
  assert.equal(confirmations, 0);
  assert.deepEqual(envoyesC5, [{ retention_vm_disparues_mois: 24 }]);

  // C1 + C3 : 12->24 par A, B saisit 18 -> 409 -> confirmation montre 24 -> 24->36 avant clic -> 409 -> confirmation montre 36 -> succes
  let valeurServeur = 24;
  const messages = [];
  const envoyes = [];
  const res = await enregistrerRetentionRgpd({
    enregistre,
    reg: { ...enregistre, retention_vm_disparues_mois: "18" },
    lireServeur: async () => ({ ...enregistre, retention_vm_disparues_mois: valeurServeur }),
    confirmerBaisse: async ({ avant, message }) => {
      messages.push({ avant, message });
      if (avant === 24) valeurServeur = 36;
      return true;
    },
    envoyer: async (corps) => {
      envoyes.push(corps);
      if (corps.retention_vm_disparues_mois < valeurServeur && corps.retention_vm_disparues_mois_actuelle !== valeurServeur) {
        throw erreurBaisse409();
      }
      valeurServeur = corps.retention_vm_disparues_mois;
      return { ...enregistre, retention_vm_disparues_mois: valeurServeur };
    },
  });
  assert.equal(res.enregistre, true);
  assert.deepEqual(messages.map((m) => m.avant), [24, 36]);
  assert.match(messages[0].message, /24/);
  assert.match(messages[1].message, /36/);
  assert.deepEqual(envoyes, [
    { retention_vm_disparues_mois: 18 },
    { retention_vm_disparues_mois: 18, retention_vm_disparues_mois_actuelle: 24 },
    { retention_vm_disparues_mois: 18, retention_vm_disparues_mois_actuelle: 36 },
  ]);
});

test("RGPD C1+C3+C5 : baisse concurrente demandes de poste (12->24 par A, B saisit 18, puis 24->36 avant clic)", async () => {
  let valeurServeur = 24;
  const messages = [];
  const envoyes = [];
  const res = await enregistrerDemandesPoste({
    enregistre: 12,
    mois: 18,
    lireApercu: async () => ({
      retention_demandes_poste_mois: valeurServeur,
      demandes_poste_a_purger: 2,
      demandes_poste_en_attente_a_purger: 1,
    }),
    confirmerBaisse: async ({ avant, message }) => {
      messages.push({ avant, message });
      if (avant === 24) valeurServeur = 36;
      return true;
    },
    envoyer: async (corps) => {
      envoyes.push(corps);
      if (corps.retention_demandes_poste_mois < valeurServeur && corps.retention_demandes_poste_mois_actuelle !== valeurServeur) {
        throw erreurBaisse409();
      }
      valeurServeur = corps.retention_demandes_poste_mois;
      return { retention_demandes_poste_mois: valeurServeur };
    },
  });
  assert.equal(res.enregistre, true);
  assert.deepEqual(messages.map((m) => m.avant), [24, 36]);
  assert.match(messages[0].message, /24/);
  assert.match(messages[1].message, /36/);
  assert.deepEqual(envoyes, [
    { retention_demandes_poste_mois: 18 },
    { retention_demandes_poste_mois: 18, retention_demandes_poste_mois_actuelle: 24 },
    { retention_demandes_poste_mois: 18, retention_demandes_poste_mois_actuelle: 36 },
  ]);
});

test("RGPD retouche 1 : apres Annuler sur baisse concurrente, le changement d'un autre admin (mois 36 -> 48) reste au prochain Enregistrer", async () => {
  const initial = {
    mois: 36, delai_grace_jours: 30, retention_tickets_clos_mois: 24, retention_violations_mois: 60,
    retention_stats_tickets_mois: 60, retention_audit_mois: 0, retention_reprise_audit_mois: 60,
    purge_audit_planifiee: false, retention_vm_disparues_mois: 12, retention_demandes_poste_mois: 12,
  };
  let regEnregistre = { ...initial };
  let reg = { ...initial, retention_vm_disparues_mois: "18" };
  const saisie = { retention_vm_disparues_mois: "18" };
  const serveur = { ...initial, mois: 48, retention_vm_disparues_mois: 24 };

  const resAnnule = await enregistrerRetentionRgpd({
    enregistre: regEnregistre,
    reg,
    lireServeur: async () => ({ ...serveur }),
    confirmerBaisse: async () => false,
    envoyer: async () => { throw erreurBaisse409(); },
  });
  assert.equal(resAnnule.enregistre, false);
  assert.equal(resAnnule.annule, true);
  assert.equal(resAnnule.maj.mois, 48);

  // Mise a jour attendue dans Rgpd.jsx apres Annuler : valeurs fraiches + saisie utilisateur.
  regEnregistre = resAnnule.maj;
  reg = { ...resAnnule.maj, ...saisie };

  // L'utilisateur remet la conservation a 24 et modifie delai_grace_jours a 45 : mois=48 de A ne doit pas repartir a 36.
  saisie.retention_vm_disparues_mois = "24";
  saisie.delai_grace_jours = "45";
  reg = { ...reg, retention_vm_disparues_mois: "24", delai_grace_jours: "45" };

  const envoyes = [];
  const resOk = await enregistrerRetentionRgpd({
    enregistre: regEnregistre,
    reg,
    lireServeur: async () => ({ ...serveur }),
    confirmerBaisse: async () => true,
    envoyer: async (corps) => { envoyes.push(corps); return { ...serveur, ...corps }; },
  });
  assert.equal(resOk.enregistre, true);
  assert.deepEqual(envoyes, [{ delai_grace_jours: 45 }]);
  assert.equal("mois" in envoyes[0], false);

  // Verifie que Rgpd.jsx applique bien { ...res.maj, ...saisie.current } apres Annuler et affiche un message sans changement.
  const srcRgpd = readFileSync(join(ici, "pages/Rgpd.jsx"), "utf-8");
  assert.match(srcRgpd, /setReg\(\{\s*\.\.\.res\.maj,\s*\.\.\.saisie\.current\s*\}\)/);
  assert.match(srcRgpd, /res\.sansChangement/);
});

test("RGPD retouche 2 : enregistrer sans rien avoir change retourne sansChangement true sans PUT", async () => {
  const initial = {
    mois: 12, delai_grace_jours: 30, retention_tickets_clos_mois: 24, retention_violations_mois: 60,
    retention_stats_tickets_mois: 60, retention_audit_mois: 0, retention_reprise_audit_mois: 60,
    purge_audit_planifiee: false, retention_vm_disparues_mois: 12,
  };
  let puts = 0;
  const res = await enregistrerRetentionRgpd({
    enregistre: initial,
    reg: { ...initial },
    lireServeur: async () => initial,
    confirmerBaisse: async () => true,
    envoyer: async () => { puts += 1; return initial; },
  });
  assert.equal(res.enregistre, false);
  assert.equal(res.annule, false);
  assert.equal(res.sansChangement, true);
  assert.equal(puts, 0);
});

test("RGPD audit : 0->12 confirme seulement si purge planifiee active apres, 12->0 sans confirmation, VM+audit en une fenetre", async () => {
  const base = {
    mois: 12, delai_grace_jours: 30, retention_tickets_clos_mois: 24, retention_violations_mois: 60,
    retention_stats_tickets_mois: 60, retention_audit_mois: 0, retention_reprise_audit_mois: 60,
    purge_audit_planifiee: false, retention_vm_disparues_mois: 12,
  };
  // 1. Purge planifiee inactive : 0 -> 12 sans confirmation
  let nbConf = 0;
  const rInactif = await enregistrerRetentionRgpd({
    enregistre: base,
    reg: { ...base, retention_audit_mois: "12" },
    lireServeur: async () => base,
    confirmerBaisse: async () => { nbConf += 1; return true; },
    envoyer: async (corps) => ({ ...base, ...corps }),
  });
  assert.equal(rInactif.enregistre, true);
  assert.equal(nbConf, 0);

  // 2. Meme clic active purge planifiee + 0 -> 12 : confirmation avec texte exact FR
  const confsMemeClic = [];
  const envoyesMemeClic = [];
  const rMemeClic = await enregistrerRetentionRgpd({
    enregistre: base,
    reg: { ...base, purge_audit_planifiee: true, retention_audit_mois: "12" },
    lireServeur: async () => base,
    confirmerBaisse: async (info) => { confsMemeClic.push(info); return true; },
    envoyer: async (corps) => { envoyesMemeClic.push(corps); return { ...base, ...corps }; },
  });
  assert.equal(rMemeClic.enregistre, true);
  assert.equal(confsMemeClic.length, 1);
  assert.match(confsMemeClic[0].message, /Les traces de plus de 12 mois seront effacées définitivement à la prochaine purge planifiée\./);
  assert.deepEqual(envoyesMemeClic, [{
    purge_audit_planifiee: true,
    retention_audit_mois: 12,
    retention_audit_mois_actuelle: 0,
    retention_reprise_audit_mois_actuelle: 60,
  }]);

  // 3. 12 -> 0 avec purge planifiee active : PAS une baisse, aucune confirmation
  const actif12 = { ...base, purge_audit_planifiee: true, retention_audit_mois: 12 };
  let conf12a0 = 0;
  const r12a0 = await enregistrerRetentionRgpd({
    enregistre: actif12,
    reg: { ...actif12, retention_audit_mois: "0" },
    lireServeur: async () => actif12,
    confirmerBaisse: async () => { conf12a0 += 1; return true; },
    envoyer: async (corps) => ({ ...actif12, ...corps }),
  });
  assert.equal(r12a0.enregistre, true);
  assert.equal(conf12a0, 0);

  // 4. Autre admin active purge planifiee concurremment : 409 -> relecture -> confirmation
  const confsConc = [];
  const envoyesConc = [];
  let essaiConc = 0;
  const rConc = await enregistrerRetentionRgpd({
    enregistre: base,
    reg: { ...base, retention_audit_mois: "12" },
    lireServeur: async () => ({ ...base, purge_audit_planifiee: true, retention_audit_mois: 0 }),
    confirmerBaisse: async (info) => { confsConc.push(info); return true; },
    envoyer: async (corps) => {
      envoyesConc.push(corps);
      essaiConc += 1;
      if (essaiConc === 1) throw erreurBaisse409();
      return { ...base, purge_audit_planifiee: true, ...corps };
    },
  });
  assert.equal(rConc.enregistre, true);
  assert.equal(confsConc.length, 1);
  assert.deepEqual(envoyesConc, [
    { retention_audit_mois: 12 },
    { retention_audit_mois: 12, retention_audit_mois_actuelle: 0, retention_reprise_audit_mois_actuelle: 60 },
  ]);

  // 5. VM + audit + reprise dans le meme enregistrement -> UNE SEULE fenetre listant les 3
  const actif24 = { ...base, purge_audit_planifiee: true, retention_vm_disparues_mois: 24, retention_audit_mois: 24, retention_reprise_audit_mois: 60 };
  const confsMulti = [];
  const envoyesMulti = [];
  const rMulti = await enregistrerRetentionRgpd({
    enregistre: actif24,
    reg: { ...actif24, retention_vm_disparues_mois: "6", retention_audit_mois: "12", retention_reprise_audit_mois: "24" },
    lireServeur: async () => actif24,
    confirmerBaisse: async (info) => { confsMulti.push(info); return true; },
    envoyer: async (corps) => { envoyesMulti.push(corps); return { ...actif24, ...corps }; },
  });
  assert.equal(rMulti.enregistre, true);
  assert.equal(confsMulti.length, 1);
  assert.equal(confsMulti[0].baisses.length, 3);
  assert.deepEqual(envoyesMulti, [{
    retention_vm_disparues_mois: 6,
    retention_audit_mois: 12,
    retention_reprise_audit_mois: 24,
    retention_vm_disparues_mois_actuelle: 24,
    retention_audit_mois_actuelle: 24,
    retention_reprise_audit_mois_actuelle: 60,
  }]);

  // 6. Journal 0 (inchange) + purge active + baisse reprise 60 -> 12 : pas de fenetre de confirmation
  const actifIllimite = { ...base, purge_audit_planifiee: true, retention_audit_mois: 0, retention_reprise_audit_mois: 60 };
  const confsRepriseIllimite = [];
  const envoyesRepriseIllimite = [];
  const rRepIllimite = await enregistrerRetentionRgpd({
    enregistre: actifIllimite,
    reg: { ...actifIllimite, retention_reprise_audit_mois: "12" },
    lireServeur: async () => actifIllimite,
    confirmerBaisse: async (info) => { confsRepriseIllimite.push(info); return true; },
    envoyer: async (corps) => { envoyesRepriseIllimite.push(corps); return { ...actifIllimite, ...corps }; },
  });
  assert.equal(rRepIllimite.enregistre, true);
  assert.equal(confsRepriseIllimite.length, 0);
  assert.deepEqual(envoyesRepriseIllimite, [{ retention_reprise_audit_mois: 12 }]);

  // 7. Journal 0 -> 12 + reprise 60 -> 12 au meme clic (purge active) : une seule fenetre listant les deux
  const confsAuditEtReprise = [];
  const envoyesAuditEtReprise = [];
  const rAuditEtReprise = await enregistrerRetentionRgpd({
    enregistre: actifIllimite,
    reg: { ...actifIllimite, retention_audit_mois: "12", retention_reprise_audit_mois: "12" },
    lireServeur: async () => actifIllimite,
    confirmerBaisse: async (info) => { confsAuditEtReprise.push(info); return true; },
    envoyer: async (corps) => { envoyesAuditEtReprise.push(corps); return { ...actifIllimite, ...corps }; },
  });
  assert.equal(rAuditEtReprise.enregistre, true);
  assert.equal(confsAuditEtReprise.length, 1);
  assert.deepEqual(confsAuditEtReprise[0].baisses.map((b) => b.cle), ["retention_audit_mois", "retention_reprise_audit_mois"]);
  assert.deepEqual(envoyesAuditEtReprise, [{
    retention_audit_mois: 12,
    retention_reprise_audit_mois: 12,
    retention_audit_mois_actuelle: 0,
    retention_reprise_audit_mois_actuelle: 60,
  }]);
});

test("RGPD regle unique : activation seule, duree appliquee reprise (24/60->12), journal 24->12 sans ligne reprise, combinatoire 256", async () => {
  const { dureesPurgeAuditAppliquees, estBaisseDureeAppliquee, evaluerBaissesPurgeAudit } = await import("./pilotage.js");
  const base = {
    mois: 12, delai_grace_jours: 30, retention_tickets_clos_mois: 24, retention_violations_mois: 60,
    retention_stats_tickets_mois: 60, retention_audit_mois: 0, retention_reprise_audit_mois: 60,
    purge_audit_planifiee: false, retention_vm_disparues_mois: 12,
  };

  // 1. Activation seule avec journal 12 -> ouvre la fenetre (journal 12 + reprise 60), envoie les deux *_actuelle
  const etat12 = { ...base, retention_audit_mois: 12, purge_audit_planifiee: false };
  const confAct = [];
  const envAct = [];
  const rAct = await enregistrerRetentionRgpd({
    enregistre: etat12,
    reg: { ...etat12, purge_audit_planifiee: true },
    lireServeur: async () => etat12,
    confirmerBaisse: async (info) => { confAct.push(info); return true; },
    envoyer: async (corps) => { envAct.push(corps); return { ...etat12, ...corps }; },
  });
  assert.equal(rAct.enregistre, true);
  assert.equal(confAct.length, 1);
  assert.deepEqual(confAct[0].baisses.map((b) => b.cle), ["retention_audit_mois", "retention_reprise_audit_mois"]);
  assert.deepEqual(envAct, [{
    purge_audit_planifiee: true,
    retention_audit_mois_actuelle: 12,
    retention_reprise_audit_mois_actuelle: 60,
  }]);

  // 2. Bloquant : A voit journal 0 / purge inactive ; B passe journal a 6 ; A active -> 409 -> relecture montre 6 mois
  const confBloq = [];
  const envBloq = [];
  let essaiBloq = 0;
  const rBloq = await enregistrerRetentionRgpd({
    enregistre: base,
    reg: { ...base, purge_audit_planifiee: true },
    lireServeur: async () => ({ ...base, retention_audit_mois: 6 }),
    confirmerBaisse: async (info) => { confBloq.push(info); return true; },
    envoyer: async (corps) => {
      envBloq.push(corps);
      essaiBloq += 1;
      if (essaiBloq === 1) throw erreurBaisse409();
      return { ...base, retention_audit_mois: 6, ...corps };
    },
  });
  assert.equal(rBloq.enregistre, true);
  assert.equal(confBloq.length, 1);
  assert.match(confBloq[0].baisses[0].message, /de plus de 6 mois/);
  assert.match(confBloq[0].baisses[0].message, /La durée actuelle est de 6 mois\./);
  assert.deepEqual(envBloq, [
    { purge_audit_planifiee: true },
    { purge_audit_planifiee: true, retention_audit_mois_actuelle: 6, retention_reprise_audit_mois_actuelle: 60 },
  ]);

  // 3. Journal 24, reprise 60 -> 12 : affiche la duree APPLIQUEE (24 mois) et envoie audit_actuelle=24 + reprise_actuelle=60
  const etat24 = { ...base, purge_audit_planifiee: true, retention_audit_mois: 24, retention_reprise_audit_mois: 60 };
  const confRep = [];
  const envRep = [];
  const rRep = await enregistrerRetentionRgpd({
    enregistre: etat24,
    reg: { ...etat24, retention_reprise_audit_mois: "12" },
    lireServeur: async () => etat24,
    confirmerBaisse: async (info) => { confRep.push(info); return true; },
    envoyer: async (corps) => { envRep.push(corps); return { ...etat24, ...corps }; },
  });
  assert.equal(rRep.enregistre, true);
  assert.equal(confRep.length, 1);
  assert.deepEqual(confRep[0].baisses.map((b) => b.cle), ["retention_reprise_audit_mois"]);
  assert.match(confRep[0].baisses[0].message, /de plus de 24 mois/);
  assert.deepEqual(envRep, [{
    retention_reprise_audit_mois: 12,
    retention_audit_mois_actuelle: 24,
    retention_reprise_audit_mois_actuelle: 60,
  }]);

  // 4. Journal 24 -> 12 avec reprise 60 : une seule ligne (reprise appliquee reste max(12, 60)=60)
  const confJ = [];
  const envJ = [];
  const rJ = await enregistrerRetentionRgpd({
    enregistre: etat24,
    reg: { ...etat24, retention_audit_mois: "12" },
    lireServeur: async () => etat24,
    confirmerBaisse: async (info) => { confJ.push(info); return true; },
    envoyer: async (corps) => { envJ.push(corps); return { ...etat24, ...corps }; },
  });
  assert.equal(rJ.enregistre, true);
  assert.equal(confJ.length, 1);
  assert.deepEqual(confJ[0].baisses.map((b) => b.cle), ["retention_audit_mois"]);
  assert.deepEqual(envJ, [{ retention_audit_mois: 12, retention_audit_mois_actuelle: 24 }]);

  // 5. Combinatoire 256 : coherence evaluerBaissesPurgeAudit <-> dureesPurgeAuditAppliquees / estBaisseDureeAppliquee
  let nb = 0;
  for (const pAv of [false, true]) {
    for (const pAp of [false, true]) {
      for (const jAv of [0, 6, 12, 24]) {
        for (const jAp of [0, 6, 12, 24]) {
          for (const rAv of [12, 60]) {
            for (const rAp of [12, 60]) {
              nb += 1;
              const effAv = dureesPurgeAuditAppliquees(pAv, jAv, rAv);
              const effAp = dureesPurgeAuditAppliquees(pAp, jAp, rAp);
              const ev = evaluerBaissesPurgeAudit(
                { purge_audit_planifiee: pAv, retention_audit_mois: jAv, retention_reprise_audit_mois: rAv },
                { purge_audit_planifiee: pAp, retention_audit_mois: jAp, retention_reprise_audit_mois: rAp },
              );
              assert.equal(ev.journal.baisse, estBaisseDureeAppliquee(effAv.journal, effAp.journal));
              assert.equal(ev.reprise.baisse, estBaisseDureeAppliquee(effAv.reprise, effAp.reprise));
              assert.equal(ev.journal.apres, effAp.journal);
              assert.equal(ev.reprise.apres, effAp.reprise);
            }
          }
        }
      }
    }
  }
  assert.equal(nb, 256);
});

test("RGPD activation seule purge planifiee : titre et bouton dedies (FR et EN) vs activation + baisse", async () => {
  const base = {
    mois: 12, delai_grace_jours: 30, retention_tickets_clos_mois: 24, retention_violations_mois: 60,
    retention_stats_tickets_mois: 60, retention_audit_mois: 12, retention_reprise_audit_mois: 60,
    purge_audit_planifiee: false, retention_vm_disparues_mois: 12,
  };
  try {
    // 1. Activation seule (FR)
    definirLangue("fr");
    const confFr = [];
    await enregistrerRetentionRgpd({
      enregistre: base,
      reg: { ...base, purge_audit_planifiee: true },
      lireServeur: async () => base,
      confirmerBaisse: async (info) => { confFr.push(info); return true; },
      envoyer: async (corps) => ({ ...base, ...corps }),
    });
    assert.equal(confFr.length, 1);
    assert.equal(confFr[0].activationPurgeSeule, true);
    assert.equal(confFr[0].titre, "Activer la purge planifiée du journal d'audit ?");
    assert.equal(confFr[0].boutonConfirmer, "Activer");
    assert.deepEqual(confFr[0].baisses.map((b) => b.cle), ["retention_audit_mois", "retention_reprise_audit_mois"]);

    // 2. Activation seule (EN)
    definirLangue("en");
    const confEn = [];
    await enregistrerRetentionRgpd({
      enregistre: base,
      reg: { ...base, purge_audit_planifiee: true },
      lireServeur: async () => base,
      confirmerBaisse: async (info) => { confEn.push(info); return true; },
      envoyer: async (corps) => ({ ...base, ...corps }),
    });
    assert.equal(confEn.length, 1);
    assert.equal(confEn[0].activationPurgeSeule, true);
    assert.equal(confEn[0].titre, "Enable the scheduled audit log purge?");
    assert.equal(confEn[0].boutonConfirmer, "Enable");

    // 3. Activation + baisse de retention_audit_mois (FR) : garde le titre et bouton Raccourcir
    definirLangue("fr");
    const confActBaisseAudit = [];
    await enregistrerRetentionRgpd({
      enregistre: base,
      reg: { ...base, purge_audit_planifiee: true, retention_audit_mois: "6" },
      lireServeur: async () => base,
      confirmerBaisse: async (info) => { confActBaisseAudit.push(info); return true; },
      envoyer: async (corps) => ({ ...base, ...corps }),
    });
    assert.equal(confActBaisseAudit.length, 1);
    assert.equal(confActBaisseAudit[0].activationPurgeSeule, false);
    assert.equal(confActBaisseAudit[0].titre, "Raccourcir plusieurs durées de conservation ?");
    assert.equal(confActBaisseAudit[0].boutonConfirmer, "Raccourcir");

    // 4. Activation + baisse de retention_vm_disparues_mois (FR) : garde le titre et bouton Raccourcir
    const confActBaisseVm = [];
    await enregistrerRetentionRgpd({
      enregistre: base,
      reg: { ...base, purge_audit_planifiee: true, retention_vm_disparues_mois: "6" },
      lireServeur: async () => base,
      confirmerBaisse: async (info) => { confActBaisseVm.push(info); return true; },
      envoyer: async (corps) => ({ ...base, ...corps }),
    });
    assert.equal(confActBaisseVm.length, 1);
    assert.equal(confActBaisseVm[0].activationPurgeSeule, false);
    assert.equal(confActBaisseVm[0].titre, "Raccourcir plusieurs durées de conservation ?");
    assert.equal(confActBaisseVm[0].boutonConfirmer, "Raccourcir");

    // 5. Activation + baisse de retention_reprise_audit_mois (FR) : garde le titre et bouton Raccourcir
    const confActBaisseReprise = [];
    await enregistrerRetentionRgpd({
      enregistre: base,
      reg: { ...base, purge_audit_planifiee: true, retention_reprise_audit_mois: "24" },
      lireServeur: async () => base,
      confirmerBaisse: async (info) => { confActBaisseReprise.push(info); return true; },
      envoyer: async (corps) => ({ ...base, ...corps }),
    });
    assert.equal(confActBaisseReprise.length, 1);
    assert.equal(confActBaisseReprise[0].activationPurgeSeule, false);
    assert.equal(confActBaisseReprise[0].titre, "Raccourcir plusieurs durées de conservation ?");
    assert.equal(confActBaisseReprise[0].boutonConfirmer, "Raccourcir");

    // 6. Baisse sans activation (purge deja active) : garde le titre et bouton Raccourcir
    const dejaActive = { ...base, purge_audit_planifiee: true };
    const confSansAct = [];
    await enregistrerRetentionRgpd({
      enregistre: dejaActive,
      reg: { ...dejaActive, retention_audit_mois: "6" },
      lireServeur: async () => dejaActive,
      confirmerBaisse: async (info) => { confSansAct.push(info); return true; },
      envoyer: async (corps) => ({ ...dejaActive, ...corps }),
    });
    assert.equal(confSansAct.length, 1);
    assert.equal(confSansAct[0].activationPurgeSeule, false);
    assert.equal(confSansAct[0].titre, "Raccourcir la conservation du journal d'audit ?");
    assert.equal(confSansAct[0].boutonConfirmer, "Raccourcir");
  } finally {
    definirLangue("fr");
  }
});

test("double-clic : Rgpd.jsx et ThemeSupport.jsx protegent l'enregistrement par avecVerrouSynchrone", () => {
  const rgpdSrc = readFileSync(join(ici, "pages/Rgpd.jsx"), "utf-8");
  const supportSrc = readFileSync(join(ici, "pages/parametres/ThemeSupport.jsx"), "utf-8");
  assert.match(rgpdSrc, /avecVerrouSynchrone/);
  assert.match(supportSrc, /avecVerrouSynchrone/);
});

test("horodatages tronqués comme avant la charte", () => {
  assert.equal(horodatage("2026-11-30T08:09:10"), "2026-11-30 08:09");
  assert.equal(horodatage(null), "jamais");
  assert.equal(horodatageAudit("2026-11-30T08:09:10.123"), "2026-11-30 08:09:10");
});

// Ecrans du domaine Pilotage et administration migres a la charte (hors Parametrage, garde par parametrage.test.js) :
// aucun style en ligne ni classe d'avant, ni bouton ou tableau natif, ni ConfirmButton (« danger » reste permis : variante de
// k-encadre ; un ancien bouton .danger serait un <button> natif, refuse plus bas).
const ECRANS_PILOTAGE = [
  "pages/Reports.jsx", "pages/Stats.jsx", "pages/RapportsStatistiques.jsx", "pages/Rgpd.jsx", "pages/Import.jsx", "pages/Comptes.jsx",
  "pages/StockageSauvegarde.jsx", "pages/Audit.jsx",
  "components/edr/ImportEdr.jsx", "components/edr/SynchroApiEdr.jsx", "components/edr/ImportCsvEdr.jsx", "components/edr/TableSourcesEdr.jsx",
];
const ici = dirname(fileURLToPath(import.meta.url));

for (const fichier of ECRANS_PILOTAGE) {
  test(`${fichier} : ni style en ligne ni classe d'avant`, () => {
    const source = readFileSync(join(ici, fichier), "utf-8");
    assert.ok(!/\bstyle=\{/.test(source), "attribut style={...} trouvé");
    assert.ok(!/className=[{`"][^"`]*(?<=["`\s])(ghost|tiles|tile|row|check|grid|badge|warn|chip|err|bad|n|l|table-scroll|scope-picker)(?=["`\s])/.test(source),
      "classe d'avant trouvée");
    assert.ok(!/<button\b/.test(source), "bouton natif : utiliser le composant Bouton");
    assert.ok(!/<table\b/.test(source), "tableau natif : utiliser le composant Tableau");
    assert.ok(!/ConfirmButton/.test(source), "ConfirmButton : utiliser le dialogue de suppression ou la confirmation commune");
  });
}

test("Statistiques : la répartition par service affiche ce que le serveur envoie (seuil de 5 appliqué au serveur)", () => {
  const source = readFileSync(join(ici, "pages/Stats.jsx"), "utf-8");
  assert.ok(/s\.par_service_masque \?/.test(source), "le masque du serveur doit rester affiché");
  assert.ok(!/seuil/i.test(source.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\{\/\*[\s\S]*?\*\/\}/g, "")), "aucun seuil recalculé dans l'écran");
});

// Les classes retirees de styles.css ne doivent plus etre definies (elles n'ont plus d'utilisateur), ni ConfirmButton exister.
test("styles.css : les classes d'avant du domaine sont retirées, ConfirmButton aussi", () => {
  const css = readFileSync(join(ici, "styles.css"), "utf-8");
  for (const classe of ["tiles", "tile", "check", "table-scroll", "ligne-alerte"]) {
    assert.ok(!new RegExp(String.raw`(^|[\s,}.a-z])\.${classe}\b(?!-)`, "m").test(css), `.${classe} encore définie`);
  }
  assert.ok(!/form\.grid/.test(css), "form.grid encore définie");
  assert.ok(!existsSync(join(ici, "components/ConfirmButton.jsx")), "ConfirmButton.jsx encore présent");
});

test("compte du portail : l'adresse vient de la fiche, elle n'est pas envoyée", () => {
  const edition = editionCompte({ id: 1, username: "zz", role: "demandeur", email: "zz@exemple.test", portee_globale: false, entites: [] });
  assert.equal("email" in corpsModificationCompte(edition), false);
  assert.equal(corpsModificationCompte({ ...edition, role: "rh" }).email, "zz@exemple.test");
});
