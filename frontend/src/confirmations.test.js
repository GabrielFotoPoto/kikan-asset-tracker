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
import { readFileSync } from "node:fs";
import {
  lignesRapport,
  aValiderVisible, compteARebours, empreinteLisible, estModification, etatCarte, instantUtc, libelleBouton, libelleOuvrir,
  lienReference, ligneAuditAlerte, listeADiminue, motifIgnoree, secondesRestantes, separerChamps, statutAffiche, texteRecu, titreIgnorees, valeurAffichee, valeurRecap,
} from "./confirmations.js";
import { definirLangue } from "./i18n.js";

const T0 = Date.parse("2026-11-29T13:02:11Z");

describe("libelleBouton", () => {
  it("le libelle dit l'effet, jamais OK", () => {
    assert.equal(libelleBouton("users.creer"), "Valider et créer le salarié");
    assert.equal(libelleBouton("users.completer"), "Valider et compléter la fiche");
    assert.equal(libelleBouton("assets.creer"), "Valider et créer le matériel");
    assert.equal(libelleBouton("assets.modifier"), "Valider et modifier le matériel");
    assert.equal(libelleBouton("users.lier"), "Valider et lier la fiche salarié");
    assert.equal(libelleBouton("assets.lier"), "Valider et lier le matériel");
    assert.equal(libelleBouton("arrivees.creer"), "Valider et enregistrer l'arrivée");
    assert.equal(libelleBouton("corrections.salarie"), "Valider et corriger la fiche");
    assert.equal(libelleBouton("besoins.creer"), "Valider et créer le besoin");
    assert.equal(libelleBouton("statuts.besoin"), "Valider et changer le statut");
    assert.equal(libelleBouton("departs.declarer"), "Valider et déclarer le départ");
    assert.equal(libelleBouton("clotures.depart"), "Valider et clôturer le départ");
    assert.equal(libelleBouton("remises.creer"), "Valider et créer la remise");
    assert.equal(libelleBouton("non_restitutions.constater"), "Valider et constater la non-restitution");
    assert.equal(libelleBouton("acces.attribuer"), "Valider et enregistrer l'accès");
    assert.equal(libelleBouton("retraits_acces.retirer"), "Valider et retirer l'accès");
    assert.equal(libelleBouton("echeances.reporter"), "Valider et reporter l'échéance");
    assert.equal(libelleBouton("icone_modification.modifier"), "Valider et enregistrer l'icône");
    assert.equal(libelleBouton("icone_suppression.supprimer"), "Valider et supprimer l'icône");
    assert.equal(libelleBouton("langue_modification.modifier"), "Valider et changer la langue");
    assert.equal(libelleBouton("pdf_modele.modifier"), "Valider et enregistrer le modèle PDF");
    assert.equal(libelleBouton("pdf_logo_modification.modifier"), "Valider et enregistrer le logo PDF");
    assert.equal(libelleBouton("pdf_logo_suppression.supprimer"), "Valider et supprimer le logo PDF");
    assert.equal(libelleBouton("charte_depot.deposer"), "Valider et déposer la charte");
    assert.equal(libelleBouton("charte_archivage.archiver"), "Valider et archiver la charte");
    assert.equal(libelleBouton("inconnue"), "Valider et enregistrer");
  });
});

describe("etatCarte", () => {
  it("tout etat termine dit que rien n'a ete ecrit, sauf la validation", () => {
    for (const s of ["refusee", "expiree", "annulee"]) assert.match(etatCarte(s).texte, /Rien n'a été écrit/);
    assert.doesNotMatch(etatCarte("validee").texte, /Rien n'a été écrit/);
  });
  it("annulee : message selon le motif, avec l'action suivante", () => {
    assert.match(etatCarte("annulee", "empreinte_differente").texte, /contenu a changé/);
    assert.match(etatCarte("annulee", "remplacee").texte, /remplacée par une demande corrigée/);
    assert.match(etatCarte("annulee", "droit_retire").texte, /plus le droit/);
    assert.match(etatCarte("annulee", "motif_inconnu").texte, /annulée/);
  });
  it("aucun jargon technique dans les titres", () => {
    for (const s of ["en_attente", "validee", "refusee", "expiree", "annulee"]) {
      assert.doesNotMatch(etatCarte(s).titre, /empreinte|409|410|jti/i);
    }
  });
});

describe("compte a rebours", () => {
  it("secondes restantes depuis un horodatage UTC sans fuseau", () => {
    assert.equal(secondesRestantes("2026-11-29T13:07:11", T0), 300);
    assert.equal(secondesRestantes("2026-11-29 13:07:11.5", T0), 300);
    assert.equal(secondesRestantes("2026-11-29T13:00:00", T0), 0);
    assert.equal(secondesRestantes(null, T0), 0);
  });
  it("format M:SS", () => {
    assert.equal(compteARebours(300), "5:00");
    assert.equal(compteARebours(59), "0:59");
    assert.equal(compteARebours(-3), "0:00");
  });
  it("une demande en attente arrivee a echeance est montree expiree, les autres statuts ne changent pas", () => {
    assert.equal(statutAffiche("en_attente", "2026-11-29T13:07:11", T0), "en_attente");
    assert.equal(statutAffiche("en_attente", "2026-11-29T13:07:11", T0 + 300000), "expiree");
    assert.equal(statutAffiche("validee", "2026-11-29T13:07:11", T0 + 999999), "validee");
  });
  it("instantUtc accepte un fuseau explicite", () => {
    assert.equal(instantUtc("2026-11-29T13:02:11+00:00"), T0);
    assert.ok(Number.isNaN(instantUtc("")));
  });
});

describe("recapitulatif", () => {
  const creation = [{ champ: "nom", libelle: "Nom", valeur: "Fictif" }, { champ: "email", libelle: "E-mail", valeur: null }];
  const modif = [
    { champ: "nom", libelle: "Nom", valeur: "Fictif", avant: "Fictif" },
    { champ: "service", libelle: "Service", valeur: "Logistique", avant: null },
    { champ: "email", libelle: "E-mail", valeur: null, avant: null },
  ];
  it("creation : pas de colonne avant ; modification : colonne avant", () => {
    assert.equal(estModification(creation), false);
    assert.equal(estModification(modif), true);
    assert.equal(estModification(null), false);
  });
  it("modification : champs changes d'un cote, inchanges de l'autre", () => {
    const { changes, inchanges } = separerChamps(modif);
    assert.deepEqual(changes.map((l) => l.champ), ["service"]);
    assert.deepEqual(inchanges.map((l) => l.champ), ["nom", "email"]);
  });
  it("modification : ligne contexte (identite materiel) toujours separee pour rester visible sans deplier", () => {
    const corr = [
      { champ: "materiel", libelle: "Matériel", valeur: "#42, identifiant interne ZZ-TEST-042, n° de série ZZ-TEST-SN01", contexte: true },
      { champ: "modele", libelle: "Modèle", valeur: "Latitude 5450", avant: "Latitude 5440" },
      { champ: "numero_serie", libelle: "Numéro de série", valeur: "ZZ-TEST-SN01", avant: "ZZ-TEST-SN01" },
    ];
    assert.equal(estModification(corr), true);
    const { contexte, changes, ignorees, inchanges } = separerChamps(corr);
    assert.deepEqual(contexte.map((l) => l.champ), ["materiel"]);
    assert.deepEqual(changes.map((l) => l.champ), ["modele"]);
    assert.deepEqual(ignorees, []);
    assert.deepEqual(inchanges.map((l) => l.champ), ["numero_serie"]);
  });
  it("modification : une valeur proposee non ecrite (deja renseignee) n'est ni un changement ni un inchange muet", () => {
    const lier = [
      { champ: "id_externe", libelle: "Identifiant externe", valeur: "E1", avant: null },
      { champ: "email", libelle: "E-mail", valeur: "lea@exemple.test", avant: "lea@exemple.test", ignoree: true, propose: "autre@exemple.test" },
      { champ: "nom", libelle: "Nom", valeur: "Fictif", avant: "Fictif" },
    ];
    const { changes, ignorees, inchanges } = separerChamps(lier);
    assert.deepEqual(changes.map((l) => l.champ), ["id_externe"]);
    assert.deepEqual(ignorees.map((l) => l.champ), ["email"]);
    assert.deepEqual(inchanges.map((l) => l.champ), ["nom"]);
  });
  it("motif d'une valeur ignoree selon l'operation", () => {
    assert.match(titreIgnorees("assets.lier"), /lié sans modification/);
    assert.match(titreIgnorees("users.lier"), /déjà renseigné/);
    assert.match(titreIgnorees("users.completer"), /déjà renseigné/);
  });
  it("e-mail deja utilise par une autre fiche : titre neutre et motif de la ligne", () => {
    const pris = { champ: "email", libelle: "E-mail", valeur: null, avant: null, ignoree: true, propose: "x@exemple.test", motif: "E-mail déjà utilisé" };
    const deja = { champ: "nom", libelle: "Nom", valeur: "Fictif", avant: "Fictif", ignoree: true, propose: "Autre" };
    assert.equal(titreIgnorees("users.lier", [pris, deja]), "Valeurs proposées non écrites : la fiche garde sa valeur");
    assert.match(titreIgnorees("users.lier", [deja]), /déjà renseigné/);
    assert.equal(motifIgnoree(pris), "E-mail déjà utilisé");
    assert.equal(motifIgnoree(deja), "Champ déjà renseigné");
  });
});

describe("recu", () => {
  it("texte et lien sans donnee personnelle dans l'adresse", () => {
    assert.equal(texteRecu("users.creer", "cree", "417"), "Salarié créé : référence Kikan 417.");
    assert.deepEqual(lienReference("users.creer", "417"), { to: "/arrivee/417", texte: "Ouvrir le parcours d'arrivée" });
    assert.deepEqual(lienReference("assets.modifier", "12"), { to: "/materiel?asset=12", texte: "Ouvrir la fiche du matériel" });
    assert.equal(lienReference("users.completer", "417").to, "/utilisateurs");
    assert.equal(lienReference("users.creer", null), null);
  });
  it("arrivee et correction (lot 0d-1) : accord au feminin, lien sans donnee personnelle", () => {
    assert.equal(texteRecu("arrivees.creer", "cree", "418"), "Arrivée créée : référence Kikan 418.");
    assert.equal(texteRecu("corrections.salarie", "modifie", "418"), "Fiche salarié modifiée : référence Kikan 418.");
    assert.deepEqual(lienReference("arrivees.creer", "418"), { to: "/arrivee/418", texte: "Ouvrir le parcours d'arrivée" });
    assert.equal(lienReference("corrections.salarie", "418").to, "/utilisateurs");
    assert.equal(texteRecu("besoins.creer", "cree", "52"), "Besoin créé : référence Kikan 52.");
    assert.equal(texteRecu("statuts.besoin", "modifie", "52"), "Statut du besoin modifié : référence Kikan 52.");
    assert.deepEqual(lienReference("besoins.creer", "52"), { to: "/besoins", texte: "Ouvrir la page Besoins" });
    assert.equal(lienReference("statuts.besoin", "52").to, "/besoins");
    assert.equal(texteRecu("departs.declarer", "modifie", "418"), "Départ modifié : référence Kikan 418.");
    assert.equal(texteRecu("clotures.depart", "modifie", "418"), "Départ modifié : référence Kikan 418.");
    assert.deepEqual(lienReference("clotures.depart", "418"), { to: "/depart/418", texte: "Ouvrir le parcours de départ" });
    assert.equal(texteRecu("remises.creer", "cree", "77"), "Remise créée : référence Kikan 77.");
    assert.equal(texteRecu("non_restitutions.constater", "modifie", "77"), "Non-restitution constatée : référence Kikan 77.");
    assert.equal(texteRecu("acces.attribuer", "cree", "12"), "Accès applicatif créé : référence Kikan 12.");
    assert.equal(texteRecu("acces.attribuer", "modifie", "12"), "Accès applicatif modifié : référence Kikan 12.");
    assert.equal(texteRecu("retraits_acces.retirer", "supprime", "12"), "Accès applicatif retiré : référence Kikan 12.");
    assert.equal(texteRecu("echeances.reporter", "modifie", "5"), "Échéance reportée : référence Kikan 5.");
    assert.deepEqual(lienReference("remises.creer", "77"), { to: "/remises", texte: "Ouvrir la page Remises" });
    assert.deepEqual(lienReference("non_restitutions.constater", "77"), { to: "/remises", texte: "Ouvrir la page Remises" });
    assert.deepEqual(lienReference("acces.attribuer", "12"), { to: "/acces", texte: "Ouvrir la page Accès" });
    assert.deepEqual(lienReference("retraits_acces.retirer", "12"), { to: "/acces", texte: "Ouvrir la page Accès" });
    assert.deepEqual(lienReference("echeances.reporter", "5"), { to: "/materiel?vue=renouvellements", texte: "Ouvrir la vue À renouveler" });
  });
  it("parametrage (lot 1a partie 1) : boutons, recus et lien Parametrage", () => {
    assert.equal(libelleBouton("application_creation.creer"), "Valider et créer l'application");
    assert.equal(libelleBouton("fusion_catalogue.fusionner"), "Valider et fusionner le catalogue");
    assert.equal(libelleBouton("cout_suppression.supprimer"), "Valider et supprimer le coût");
    assert.equal(texteRecu("application_creation.creer", "cree", "3"), "Application créée : référence Kikan 3.");
    assert.equal(texteRecu("application_suppression.supprimer", "supprime", "3"), "Application supprimée : référence Kikan 3.");
    assert.equal(texteRecu("nature_creation.creer", "cree", "9"), "Nature de ticket créée : référence Kikan 9.");
    assert.equal(texteRecu("liste_suppression.supprimer", "supprime", "4"), "Élément de référentiel supprimé : référence Kikan 4.");
    assert.equal(texteRecu("parametres_tickets.modifier", "modifie", "0"), "Paramètres des tickets enregistrés : référence Kikan 0.");
    assert.equal(libelleBouton("parametres_previsions.modifier"), "Valider et enregistrer les durées de prévisions et statistiques");
    assert.equal(texteRecu("parametres_previsions.modifier", "modifie", "0"), "Durées de prévisions et statistiques enregistrées : référence Kikan 0.");
    assert.deepEqual(lienReference("parametres_previsions.modifier", "0"), { to: "/parametres", texte: "Ouvrir la page Paramétrage" });
    assert.equal(libelleBouton("parametres_renouvellements.modifier"), "Valider et enregistrer les durées de renouvellement");
    assert.equal(texteRecu("parametres_renouvellements.modifier", "modifie", "0"), "Durées de renouvellement enregistrées : référence Kikan 0.");
    assert.deepEqual(lienReference("parametres_renouvellements.modifier", "0"), { to: "/parametres", texte: "Ouvrir la page Paramétrage" });
    assert.equal(libelleBouton("parametres_accueil.modifier"), "Valider et enregistrer la durée des sortis récents");
    assert.equal(texteRecu("parametres_accueil.modifier", "modifie", "0"), "Durée des sortis récents enregistrée : référence Kikan 0.");
    assert.deepEqual(lienReference("parametres_accueil.modifier", "0"), { to: "/parametres", texte: "Ouvrir la page Paramétrage" });
    assert.equal(texteRecu("categorie_gammes.modifier", "modifie", "2"), "Gammes enregistrées : référence Kikan 2.");
    assert.equal(texteRecu("fusion_catalogue.fusionner", "modifie", "0"), "Catalogue matériel fusionné : référence Kikan 0.");
    assert.deepEqual(lienReference("fusion_catalogue.fusionner", "0"), { to: "/parametres", texte: "Ouvrir la page Paramétrage" });
    assert.deepEqual(lienReference("cout_remplacement.enregistrer", "7"), { to: "/parametres", texte: "Ouvrir la page Paramétrage" });
  });
  it("postes (lot 1a partie 2) : boutons, recus et lien Parametrage", () => {
    assert.equal(libelleBouton("poste_demande_acceptation.accepter"), "Valider et accepter la demande de poste");
    assert.equal(libelleBouton("poste_demande_refus.refuser"), "Valider et refuser la demande de poste");
    assert.equal(libelleBouton("poste_creation.creer"), "Valider et créer le poste");
    assert.equal(libelleBouton("poste_modification.modifier"), "Valider et modifier le poste");
    assert.equal(libelleBouton("poste_code.changer"), "Valider et changer le code du poste");
    assert.equal(libelleBouton("postes_import.importer"), "Valider et importer les postes");
    assert.equal(texteRecu("poste_demande_acceptation.accepter", "cree", "11"), "Demande de poste acceptée : référence Kikan 11.");
    assert.equal(texteRecu("poste_demande_refus.refuser", "modifie", "11"), "Demande de poste refusée : référence Kikan 11.");
    assert.equal(texteRecu("poste_creation.creer", "cree", "12"), "Poste créé : référence Kikan 12.");
    assert.equal(texteRecu("poste_modification.modifier", "modifie", "12"), "Poste modifié : référence Kikan 12.");
    assert.equal(texteRecu("poste_code.changer", "modifie", "12"), "Code du poste modifié : référence Kikan 12.");
    assert.equal(texteRecu("postes_import.importer", "cree", "0"), "Postes importés : référence Kikan 0.");
    assert.deepEqual(lienReference("poste_code.changer", "12"), { to: "/parametres", texte: "Ouvrir la page Paramétrage" });
    assert.deepEqual(lienReference("postes_import.importer", "0"), { to: "/parametres", texte: "Ouvrir la page Paramétrage" });
  });
  it("securite des tickets (lot 1c) : boutons, recus et lien vers le ticket sans donnee personnelle", () => {
    assert.equal(libelleBouton("ticket_securite_niveau.qualifier"), "Valider et qualifier la sécurité du ticket");
    assert.equal(libelleBouton("ticket_securite_dossier.modifier"), "Valider et mettre à jour le dossier sécurité");
    assert.equal(texteRecu("ticket_securite_niveau.qualifier", "modifie", "42"), "Niveau de sécurité du ticket enregistré : référence Kikan 42.");
    assert.equal(texteRecu("ticket_securite_dossier.modifier", "modifie", "42"), "Dossier de sécurité du ticket modifié : référence Kikan 42.");
    assert.deepEqual(lienReference("ticket_securite_niveau.qualifier", "42"), { to: "/tickets/42", texte: "Ouvrir le ticket" });
    assert.equal(libelleBouton("ticket_securite_suspicion.ecarter"), "Valider et écarter la suspicion");
    assert.equal(texteRecu("ticket_securite_suspicion.ecarter", "modifie", "42"), "Suspicion de sécurité du ticket écartée : référence Kikan 42.");
    assert.deepEqual(lienReference("ticket_securite_suspicion.ecarter", "42"), { to: "/tickets/42", texte: "Ouvrir le ticket" });
    assert.deepEqual(lienReference("ticket_securite_dossier.modifier", "42"), { to: "/tickets/42", texte: "Ouvrir le ticket" });
  });
  it("fiche du correctif : bouton, recu et lien vers le ticket", () => {
    assert.equal(libelleBouton("ticket_correctif.modifier"), "Valider et modifier la fiche du correctif");
    assert.equal(texteRecu("ticket_correctif.modifier", "modifie", "42"), "Fiche du correctif modifiée : référence Kikan 42.");
    assert.deepEqual(lienReference("ticket_correctif.modifier", "42"), { to: "/tickets/42", texte: "Ouvrir le ticket" });
    assert.equal(libelleBouton("ticket_correctif_creation.creer"), "Valider et créer le ticket de correctif");
    assert.equal(texteRecu("ticket_correctif_creation.creer", "cree", "42"), "Ticket de correctif créé : référence Kikan 42.");
    assert.deepEqual(lienReference("ticket_correctif_creation.creer", "42"), { to: "/tickets/42", texte: "Ouvrir le ticket" });
    assert.equal(libelleBouton("ticket_edition.modifier"), "Valider et modifier le ticket");
    assert.equal(texteRecu("ticket_edition.modifier", "modifie", "42"), "Ticket modifié : référence Kikan 42.");
    assert.deepEqual(lienReference("ticket_edition.modifier", "42"), { to: "/tickets/42", texte: "Ouvrir le ticket" });
    assert.equal(valeurRecap("ticket_edition.modifier", "materiel_precedent", "materiel hors perimetre"), "matériel hors périmètre");
    definirLangue("en");
    assert.equal(valeurRecap("ticket_edition.modifier", "materiel_precedent", "materiel hors perimetre"), "asset out of scope");
    definirLangue("fr");
    assert.equal(libelleBouton("ticket_correctif_avis.actualiser"), "Valider et actualiser l'avis");
    assert.equal(texteRecu("ticket_correctif_avis.actualiser", "modifie", "42"), "Avis du correctif actualisé : référence Kikan 42.");
    assert.deepEqual(lienReference("ticket_correctif_avis.actualiser", "42"), { to: "/tickets/42", texte: "Ouvrir le ticket" });
  });
  it("actions d'exploitation (lot 1h) : boutons, recus, lien vers le parametrage et motif d'echec", () => {
    assert.equal(libelleBouton("emails_test.envoyer"), "Valider et m'envoyer un e-mail de test");
    assert.equal(libelleBouton("stockage_test.tester"), "Valider et tester le stockage");
    assert.equal(texteRecu("emails_cycle.lancer", "modifie", "0"), "Envoi des e-mails lancé.");
    assert.equal(texteRecu("stockage_test.tester", "modifie", "0"), "Stockage testé avec succès.");
    assert.deepEqual(lienReference("stockage_sync.lancer", "0"), { to: "/parametres", texte: "Ouvrir la page Paramétrage" });
    assert.match(etatCarte("annulee", "action_echouee").texte, /^L'action a échoué/);
  });
  it("import et connecteurs (lot 1g) : boutons, recus et liens", () => {
    assert.equal(libelleBouton("import_fichier.importer"), "Valider et importer le fichier");
    assert.equal(texteRecu("glpi_import.lancer", "modifie", "0"), "Import depuis GLPI lancé.");
    assert.equal(texteRecu("import_fichier.importer", "cree", "12"), "Fichier importé : référence Kikan 12.");
    assert.deepEqual(lienReference("import_annulation.annuler", "3"), { to: "/import", texte: "Ouvrir la page Import" });
    assert.deepEqual(lienReference("ldap_test.tester", "0"), { to: "/parametres", texte: "Ouvrir la page Paramétrage" });
  });
  it("webhooks (lot P16b) : bouton d'envoi de test, recu sans reference et lien Parametrage", () => {
    assert.equal(libelleBouton("webhooks_test.tester"), "Valider et envoyer un événement de test");
    assert.equal(texteRecu("webhooks_test.tester", "modifie", "0"), "Événement de test envoyé aux webhooks.");
    assert.deepEqual(lienReference("webhooks_test.tester", "0"), { to: "/parametres", texte: "Ouvrir la page Paramétrage" });
  });
  it("revues et RGPD (lot 1f) : boutons, recus et liens", () => {
    assert.equal(libelleBouton("revue_creation.lancer"), "Valider et lancer la revue des accès");
    assert.equal(texteRecu("rgpd_conservation.allonger", "modifie", "0"), "Durées de conservation allongées.");
    assert.equal(texteRecu("revue_creation.lancer", "cree", "4"), "Revue des accès lancée : référence Kikan 4.");
    assert.deepEqual(lienReference("revue_creation.lancer", "4"), { to: "/revues", texte: "Ouvrir la revue des accès" });
    assert.equal(libelleBouton("entite_creation.creer"), "Valider et créer l'entité");
    assert.deepEqual(lienReference("entite_creation.creer", "7"), { to: "/entites", texte: "Ouvrir la page Entités" });
    assert.equal(texteRecu("entite_creation.creer", "cree", "7"), "Entité créée : référence Kikan 7.");
    assert.equal(libelleBouton("jeton_revocation.revoquer"), "Valider et révoquer le jeton (définitif)");
    assert.deepEqual(lienReference("compte_desactivation.desactiver", "3"), { to: "/comptes", texte: "Ouvrir la page Comptes" });
    assert.deepEqual(lienReference("entite_modification.modifier", "7"), { to: "/entites", texte: "Ouvrir la page Entités" });
    assert.deepEqual(lienReference("revue_periode.modifier", "0"), { to: "/parametres", texte: "Ouvrir la page Paramétrage" });
  });

  it("suppressions et reforme (lot 1b) : boutons, recus sans reference 0 pour les lots, et liens", () => {
    assert.equal(libelleBouton("salarie_suppression.supprimer"), "Valider et supprimer le salarié");
    assert.equal(libelleBouton("salaries_suppression_lot.supprimer"), "Valider et supprimer les salariés");
    assert.equal(libelleBouton("materiel_suppression.supprimer"), "Valider et supprimer le matériel");
    assert.equal(libelleBouton("materiel_suppression_lot.supprimer"), "Valider et supprimer les matériels");
    assert.equal(libelleBouton("materiel_reforme_lot.reformer"), "Valider et réformer les matériels");
    assert.equal(libelleBouton("materiel_correction.modifier"), "Valider et corriger le matériel");
    assert.equal(libelleBouton("piece_jointe_suppression.supprimer"), "Valider et supprimer la pièce jointe");
    assert.equal(texteRecu("salarie_suppression.supprimer", "supprime", "14"), "Salarié supprimé : référence Kikan 14.");
    assert.equal(texteRecu("salaries_suppression_lot.supprimer", "supprime", "0"), "Salariés supprimés.");
    assert.equal(texteRecu("materiel_suppression.supprimer", "supprime", "22"), "Matériel supprimé : référence Kikan 22.");
    assert.equal(texteRecu("materiel_suppression_lot.supprimer", "supprime", "0"), "Matériels supprimés.");
    assert.equal(texteRecu("materiel_reforme_lot.reformer", "modifie", "0"), "Matériels réformés.");
    assert.equal(texteRecu("materiel_correction.modifier", "modifie", "42"), "Matériel modifié : référence Kikan 42.");
    assert.equal(texteRecu("piece_jointe_suppression.supprimer", "supprime", "9"), "Pièce jointe supprimée : référence Kikan 9.");
    assert.deepEqual(lienReference("salarie_suppression.supprimer", "14"), { to: "/utilisateurs", texte: "Ouvrir la liste des salariés" });
    assert.deepEqual(lienReference("salaries_suppression_lot.supprimer", "0"), { to: "/utilisateurs", texte: "Ouvrir la liste des salariés" });
    assert.deepEqual(lienReference("materiel_reforme_lot.reformer", "0"), { to: "/materiel", texte: "Ouvrir la liste du matériel" });
    assert.deepEqual(lienReference("materiel_correction.modifier", "42"), { to: "/materiel?asset=42", texte: "Ouvrir la fiche du matériel" });
    assert.deepEqual(lienReference("piece_jointe_suppression.supprimer", "9"), { to: "/tickets", texte: "Ouvrir la liste des tickets" });
  });

  it("duplication de materiel par assistant (#758-1) : bouton, recu et lien", () => {
    assert.equal(libelleBouton("materiel_duplication.creer"), "Valider et dupliquer le matériel");
    assert.equal(texteRecu("materiel_duplication.creer", "cree", "42"), "Matériel dupliqué : référence Kikan 42.");
    assert.deepEqual(lienReference("materiel_duplication.creer", "42"), { to: "/materiel", texte: "Ouvrir la liste du matériel" });
  });
  it("empreinte complete groupee par 4", () => {
    assert.equal(empreinteLisible("3f9a1c427be0"), "3f9a 1c42 7be0");
  });
});

describe("menu et journal", () => {
  it("entree A valider : seulement avec une demande en attente ou une delegation active", () => {
    assert.equal(aValiderVisible({ en_attente: 0, delegations_actives: 0 }), false);
    assert.equal(aValiderVisible({ en_attente: 2, delegations_actives: 0 }), true);
    assert.equal(aValiderVisible({ en_attente: 0, delegations_actives: 1 }), true);
    assert.equal(aValiderVisible(undefined), false);
  });
  it("ligne rouge : tentative refusee ou demande signalee", () => {
    assert.equal(ligneAuditAlerte({ status: 404, action: "confirmation_acces_refuse" }), true);
    assert.equal(ligneAuditAlerte({ status: 200, action: "confirmation_signalee" }), true);
    assert.equal(ligneAuditAlerte({ status: 200, action: "confirmation_validee" }), false);
    assert.equal(ligneAuditAlerte({ status: null, action: "login" }), false);
  });
});

describe("etatCarte : classes du bandeau (contraste, relecture 0c-2)", () => {
  it("jamais un badge generique, une classe distincte par etat (refusee comprise)", () => {
    const etats = ["en_attente", "validee", "refusee", "expiree", "annulee"];
    const classes = etats.map((s) => etatCarte(s).classe);
    for (const c of classes) {
      assert.match(c, /^etat-carte /);
      assert.doesNotMatch(c, /\bbadge\b/);
    }
    assert.equal(new Set(classes).size, etats.length);
    assert.equal(etatCarte("refusee").classe, "etat-carte refusee");
    assert.equal(etatCarte("bizarre").classe, "etat-carte");
  });
});

describe("listeADiminue (compteur A valider)", () => {
  it("relire le compteur quand une demande quitte la liste, pas au premier affichage ni si elle grandit", () => {
    assert.equal(listeADiminue(null, 0), false);
    assert.equal(listeADiminue(undefined, 2), false);
    assert.equal(listeADiminue(2, 1), true);
    assert.equal(listeADiminue(1, 0), true);
    assert.equal(listeADiminue(1, 1), false);
    assert.equal(listeADiminue(1, 2), false);
  });
});

describe("libelleOuvrir", () => {
  it("numero et operation, commence par le texte visible (WCAG 2.5.3), sans donnee du salarie", () => {
    const l = libelleOuvrir({ numero: "CF-12", libelle: "Création d'un salarié", recapitulatif: [{ valeur: "Dupont" }] });
    assert.equal(l, "Ouvrir la demande CF-12 : Création d'un salarié");
    assert.doesNotMatch(l, /Dupont/);
  });
});

describe("valeurAffichee (isolation BiDi, relecture Gemini-Neon de 0c-1)", () => {
  it("un forcage droite-a-gauche (U+202E) devient visible : l'adresse ne peut pas etre retournee a l'ecran", () => {
    const piege = "lea@exemple.test\u202Etset.elpmexe@ael";
    const v = valeurAffichee(piege);
    assert.equal(v, "lea@exemple.test[U+202E]tset.elpmexe@ael");
    assert.doesNotMatch(v, /\u202E/);
  });
  it("sauts de ligne, tabulation et controles : aucune fausse ligne possible", () => {
    const v = valeurAffichee("SN-123\nNuméro de série\tSN-999\r\u0000\u0085\u2028");
    assert.equal(v, "SN-123[U+000A]Numéro de série[U+0009]SN-999[U+000D][U+0000][U+0085][U+2028]");
    assert.doesNotMatch(v, /[\n\r\t\u0000\u0085\u2028]/);
  });
  it("tous les controles de sens et caracteres sans chasse sont rendus visibles", () => {
    for (const c of ["\u200B", "\u200C", "\u200D", "\u200E", "\u200F", "\u061C", "\u202A", "\u202B", "\u202C", "\u202D",
      "\u2066", "\u2067", "\u2068", "\u2069", "\u2060", "\uFEFF", "\u2028", "\u2029", "\u00AD", "\u3164",
      "\u115F", "\u1160", "\uFFA0", "\u2800", "\u034F", "\u17B4", "\u17B5", "\uFE00", "\uFE0D"]) {
      assert.match(valeurAffichee(`a${c}b`), /^a\[U\+[0-9A-F]{4}\]b$/, c.codePointAt(0).toString(16));
    }
  });
  it("caracteres invisibles au-dela de U+FFFF (U+E0100..U+E01EF) : un seul repere par point de code, pas de paire de substitution", () => {
    assert.equal(valeurAffichee("a\u{E0100}b\u{E0155}c\u{E01EF}d"), "a[U+E0100]b[U+E0155]c[U+E01EF]d");
    assert.doesNotMatch(valeurAffichee("\u{E0100}"), /DB40|DD00/);
  });
  it("carte deja en base avec U+3164, U+00AD, U+2028 ou U+2029 : rendus visibles, sauts \\n conserves si sauts=true", () => {
    assert.equal(valeurAffichee("Jean\u3164Dupont\u00ADTest"), "Jean[U+3164]Dupont[U+00AD]Test");
    assert.equal(
      valeurAffichee("Ligne 1\nLigne\u3164\u00AD\u2028\u20292", { sauts: true }),
      "Ligne 1\nLigne[U+3164][U+00AD][U+2028][U+2029]2",
    );
  });
  it("texte ordinaire inchange : accents, espaces typographiques (U+00A0, U+202F, U+2009), apostrophes, emojis (U+FE0E/FE0F), RTL legitime", () => {
    for (const t of [
      "Dupont", "Écran 27 pouces", "Hélène Œuvre", "\u0645\u062D\u0645\u062F", "2027-01-04",
      "100\u00A0€", "10\u202F000", "5\u2009km", "O'Neil", "l\u2019utilisateur",
      "OK \u{1F600} \u2705 \u26A0\uFE0F \u2764\uFE0E",
      "Alerte \u26A0\uFE0F : 10\u202F000\u00A0€ et 5\u2009km",
    ]) {
      assert.equal(valeurAffichee(t), t);
    }
    assert.equal(valeurAffichee("Ligne 1\nLigne 2", { sauts: true }), "Ligne 1\nLigne 2");
    assert.equal(valeurAffichee(42), "42");
  });
  it("parite serveur/ecran : INVISIBLES correspond a C* + INVISIBLES_HORS_C du backend (simples et plages)", () => {
    const extraireJs = (source) => {
      const m = source.match(/const\s+INVISIBLES\s*=\s*\/\[\\p\{C\}([^\]]+)\]\/gu;/);
      assert.ok(m, "confirmations.js doit definir INVISIBLES = /[\\p{C}...]/gu");
      const brut = m[1];
      const re = /(?:\\u\{([0-9A-Fa-f]+)\}|\\u([0-9A-Fa-f]{4}))(?:-(?:\\u\{([0-9A-Fa-f]+)\}|\\u([0-9A-Fa-f]{4})))?/g;
      const pts = new Set();
      let pos = 0;
      for (const jm of brut.matchAll(re)) {
        assert.equal(jm.index, pos, `syntaxe inattendue dans INVISIBLES a l'offset ${pos}`);
        pos = jm.index + jm[0].length;
        const debut = Number.parseInt(jm[1] || jm[2], 16);
        const finStr = jm[3] || jm[4];
        if (finStr !== undefined) {
          const fin = Number.parseInt(finStr, 16);
          assert.ok(debut <= fin, `plage inversee ${debut}-${fin}`);
          for (let c = debut; c <= fin; c += 1) pts.add(c);
        } else {
          pts.add(debut);
        }
      }
      assert.equal(pos, brut.length, "fin inattendue dans INVISIBLES");
      return [...pts].sort((a, b) => a - b);
    };
    const extrairePy = (source) => {
      const mSimples = source.match(/INVISIBLES_HORS_C_SIMPLES\s*=\s*\(([^)]+)\)/);
      assert.ok(mSimples, "confirmation_regles.py doit definir INVISIBLES_HORS_C_SIMPLES");
      const mPlages = source.match(/INVISIBLES_HORS_C_PLAGES\s*=\s*\(([\s\S]*?)\)\r?\n/);
      assert.ok(mPlages, "confirmation_regles.py doit definir INVISIBLES_HORS_C_PLAGES");
      const pts = new Set();
      for (const m of mSimples[1].matchAll(/\\U([0-9A-Fa-f]{8})|\\u([0-9A-Fa-f]{4})/g)) {
        pts.add(Number.parseInt(m[1] || m[2], 16));
      }
      for (const m of mPlages[1].matchAll(/\(\s*0x([0-9A-Fa-f]+)\s*,\s*0x([0-9A-Fa-f]+)\s*\)/g)) {
        const debut = Number.parseInt(m[1], 16);
        const fin = Number.parseInt(m[2], 16);
        assert.ok(debut <= fin, `plage inversee ${debut}-${fin}`);
        for (let c = debut; c <= fin; c += 1) pts.add(c);
      }
      return [...pts].sort((a, b) => a - b);
    };
    const js = readFileSync(new URL("./confirmations.js", import.meta.url), "utf8");
    const py = readFileSync(new URL("../../backend/app/confirmation_regles.py", import.meta.url), "utf8");
    const ptsJs = extraireJs(js);
    const ptsPy = extrairePy(py);
    assert.deepEqual(ptsJs, ptsPy);
    // Un seul bord de plage mute fait echouer la parite.
    const jsMute = js.replace("\\u{E0100}-\\u{E01EF}", "\\u{E0101}-\\u{E01EF}");
    assert.notEqual(jsMute, js);
    assert.notDeepEqual(extraireJs(jsMute), ptsPy);
  });
});

describe("lignesRapport (retrait direct depuis Anomalies)", () => {
  it("ne montre rien sans rapport par ligne (autres operations)", () => {
    assert.deepEqual(lignesRapport(null, null), []);
    assert.deepEqual(lignesRapport(undefined, undefined), []);
  });
  it("liste les acces retires puis chaque refus avec sa raison", () => {
    assert.deepEqual(lignesRapport([501, 503], [{ acces_id: 502, raison: "accès déjà retiré" }]), [
      "Accès retirés : #501, #503",
      "Accès #502 non retiré : accès déjà retiré",
    ]);
  });
  it("dit qu'aucun acces n'a ete retire quand tout est refuse", () => {
    assert.deepEqual(lignesRapport([], [{ acces_id: 7, raison: "accès actif sans anomalie" }]), [
      "Aucun accès retiré",
      "Accès #7 non retiré : accès actif sans anomalie",
    ]);
  });
});

describe("valeurRecap (cartes d'appareils de correctif)", () => {
  const MAJ = "ticket_correctif_appareil_maj.modifier";
  it("etats, cause, antecedent et statut en clair, en francais et en anglais", () => {
    assert.equal(valeurRecap(MAJ, "etat_avant", "en_echec"), "En \u00e9chec");
    assert.equal(valeurRecap(MAJ, "etat", "corrige"), "Corrig\u00e9");
    assert.equal(valeurRecap(MAJ, "cause", "poste_eteint"), "Poste \u00e9teint");
    assert.match(valeurRecap(MAJ, "antecedent", "en_echec"), /^A d\u00e9j\u00e0/);
    assert.equal(valeurRecap("ticket_correctif_appareils_ajout.ajouter", "statut_ticket", "en_cours"), "En cours");
    definirLangue("en");
    try {
      assert.equal(valeurRecap(MAJ, "etat", "non_concerne"), "Not affected");
    } finally {
      definirLangue("fr");
    }
  });
  it("valeur absente et champ libre inchanges", () => {
    assert.equal(valeurRecap(MAJ, "cause", null), null);
    assert.equal(valeurRecap(MAJ, "action", "corrige"), "corrige");
  });
});

describe("valeurRecap (cartes de suivi de ticket)", () => {
  it("statuts traduits en francais et en anglais", () => {
    assert.equal(valeurRecap("ticket_statut.modifier", "statut_precedent", "en_cours"), "En cours");
    assert.equal(valeurRecap("ticket_statut.modifier", "statut", "resolu"), "R\u00e9solu");
    definirLangue("en");
    try {
      assert.equal(valeurRecap("ticket_commentaire.ajouter", "statut_ticket", "en_cours"), "In progress");
    } finally {
      definirLangue("fr");
    }
  });
  it("autres cartes, autres champs et valeurs inconnues inchanges", () => {
    assert.equal(valeurRecap("statuts.besoin", "statut", "en_cours"), "en_cours");
    assert.equal(valeurRecap("ticket_commentaire.ajouter", "contenu", "resolu"), "resolu");
    assert.equal(valeurRecap("ticket_statut.modifier", "statut", "zzts"), "zzts");
    assert.equal(valeurRecap("ticket_statut.modifier", "statut", null), null);
  });
});

describe("valeurRecap (carte de retrait d'echeance)", () => {
  it("mention de retrait traduite en francais et en anglais", () => {
    assert.equal(valeurRecap("echeances.reporter", "echeance", "Plus de suivi de renouvellement"), "Plus de suivi de renouvellement");
    definirLangue("en");
    try {
      assert.equal(valeurRecap("echeances.reporter", "echeance", "Plus de suivi de renouvellement"), "No longer tracked for renewal");
    } finally {
      definirLangue("fr");
    }
  });
  it("date classique, autre champ et autre operation inchanges", () => {
    definirLangue("en");
    try {
      assert.equal(valeurRecap("echeances.reporter", "echeance", "2027-12-31"), "2027-12-31");
      assert.equal(valeurRecap("echeances.reporter", "motif", "Plus de suivi de renouvellement"), "Plus de suivi de renouvellement");
      assert.equal(valeurRecap("assets.modifier", "echeance", "Plus de suivi de renouvellement"), "Plus de suivi de renouvellement");
    } finally {
      definirLangue("fr");
    }
  });
});
