/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Qwen, Alibaba).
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

// Lot L25b (#539) : traduction anglaise de DelegationAssistant.jsx, delegation.js, DemandePoste.jsx et libelles du menu.
// Le francais reste identique octet pour octet ; l'anglais suit docs/i18n/glossaire.md ; les droits du menu ne changent pas.
import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { LANGUE_DEFAUT, definirLangue, t } from "./i18n.js";
import fr from "./i18n/fr.js";
import en from "./i18n/en.js";
import { MESSAGE_AUCUN_ASSISTANT, MESSAGE_INDISPONIBLE, messageFin, phraseSeuil, tempsRestant } from "./delegation.js";
import { ACCUEIL, A_VALIDER, SECTIONS, libelleEntree, libelleSection, routeVisible, visible } from "./nav.js";
import { STATUTS_DEMANDE, avertissementMotif } from "./postes.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

const NOM = "DEMO-ASSIST-RH";
const sansCommentaires = (source) => source.split("\n").filter((ligne) => !/^\s*(\/\/|\*)/.test(ligne)).join("\n");
const clesUtilisees = (source) => [...sansCommentaires(source).matchAll(/\btn?\(\s*"([^"]+)"/g)].map((m) => m[1]);

describe("delegation.js : messages en francais, identiques a l'actuel", () => {
  it("phraseSeuil garde la phrase francaise au singulier et au pluriel", () => {
    assert.equal(phraseSeuil(10, NOM), "Il reste 10 minutes avant la fin de la délégation de DEMO-ASSIST-RH.");
    assert.equal(phraseSeuil(1, NOM), "Il reste 1 minute avant la fin de la délégation de DEMO-ASSIST-RH.");
  });
  it("messageFin garde les titres et textes francais de chaque motif", () => {
    assert.equal(messageFin({ genre: "expiree", nom: NOM }).titre, "La délégation de « DEMO-ASSIST-RH » a pris fin.");
    assert.equal(messageFin({ genre: "expiree", nom: NOM }).texte, "Les 30 minutes sont écoulées (ou votre session s'est terminée). L'assistant ne peut plus rien lire pour vous ; ses demandes non validées sont annulées.");
    assert.equal(messageFin({ genre: "coupee", nom: NOM }).titre, "La délégation de « DEMO-ASSIST-RH » a été coupée.");
    assert.equal(messageFin({ genre: "coupee", nom: NOM }).texte, "Votre session s'est terminée ou l'assistant a été révoqué. Rien n'a été écrit sans votre clic.");
    assert.equal(messageFin({ genre: "terminee", nom: NOM }).titre, "Vous avez mis fin à la délégation de « DEMO-ASSIST-RH ».");
    assert.equal(messageFin({ genre: "terminee", nom: NOM }).texte, "L'assistant ne peut plus rien lire pour vous. Les demandes qu'il avait préparées et qui attendaient votre clic sont annulées.");
    assert.equal(messageFin({ genre: "coupee", nom: NOM }).attention, true);
    assert.equal(messageFin({ genre: "expiree", nom: NOM }).attention, false);
  });
  it("messages assistants et avertissement ecran restent en francais", () => {
    assert.equal(MESSAGE_INDISPONIBLE.titre, "Cet assistant n'est pas disponible.");
    assert.equal(MESSAGE_INDISPONIBLE.texte, "Il a peut-être été révoqué, être arrivé à échéance ou ne plus être autorisé pour votre profil. Choisissez-en un autre ou contactez l'informatique.");
    assert.equal(MESSAGE_AUCUN_ASSISTANT.titre, "Aucun assistant n'est disponible pour votre profil.");
    assert.equal(MESSAGE_AUCUN_ASSISTANT.texte, "Demandez à l'informatique d'autoriser un assistant pour votre rôle (page Intégrations, jetons assistant).");
    assert.equal(t("parcours.delegation.avertissement_ecran"), "Ne partagez pas votre écran et ne le photographiez pas.");
  });
});

describe("delegation.js : messages en anglais (en-GB)", () => {
  it("phraseSeuil passe en anglais, singulier et pluriel", () => {
    definirLangue("en");
    assert.equal(phraseSeuil(10, NOM), "10 minutes left before the delegation of DEMO-ASSIST-RH ends.");
    assert.equal(phraseSeuil(1, NOM), "1 minute left before the delegation of DEMO-ASSIST-RH ends.");
  });
  it("messageFin passe en anglais pour chaque motif, sans secret", () => {
    definirLangue("en");
    assert.equal(messageFin({ genre: "expiree", nom: NOM }).titre, "The delegation of \"DEMO-ASSIST-RH\" has ended.");
    assert.equal(messageFin({ genre: "expiree", nom: NOM }).texte, "The 30 minutes are up (or your session ended). The assistant can no longer read anything for you; its unapproved requests are cancelled.");
    assert.equal(messageFin({ genre: "coupee", nom: NOM }).titre, "The delegation of \"DEMO-ASSIST-RH\" was cut off.");
    assert.equal(messageFin({ genre: "coupee", nom: NOM }).texte, "Your session ended or the assistant was revoked. Nothing was written without your click.");
    assert.equal(messageFin({ genre: "terminee", nom: NOM }).titre, "You ended the delegation of \"DEMO-ASSIST-RH\".");
    assert.equal(messageFin({ genre: "terminee", nom: NOM }).texte, "The assistant can no longer read anything for you. The requests it had prepared and that awaited your click are cancelled.");
    for (const genre of ["expiree", "coupee", "terminee"]) {
      const m = messageFin({ genre, nom: NOM });
      assert.doesNotMatch(`${m.titre} ${m.texte}`, /kdg_|@/);
    }
  });
  it("messages assistants et avertissement ecran passent en anglais", () => {
    definirLangue("en");
    assert.equal(MESSAGE_INDISPONIBLE.titre, "This assistant is not available.");
    assert.equal(MESSAGE_INDISPONIBLE.texte, "It may have been revoked, reached its expiry date or no longer be authorised for your profile. Choose another one or contact IT.");
    assert.equal(MESSAGE_AUCUN_ASSISTANT.titre, "No assistant is available for your profile.");
    assert.equal(MESSAGE_AUCUN_ASSISTANT.texte, "Ask IT to authorise an assistant for your role (Integrations page, assistant tokens).");
    assert.equal(t("parcours.delegation.avertissement_ecran"), "Do not share your screen or take a photo of it.");
  });
  it("tempsRestant reste des unites neutres, identiques dans les deux langues", () => {
    assert.equal(tempsRestant(1450), "24 min 10 s");
    definirLangue("en");
    assert.equal(tempsRestant(1450), "24 min 10 s");
    assert.equal(tempsRestant(45), "45 s");
  });
});

describe("ecrans : les textes passent par t(), plus de francais en dur", () => {
  const delegationJsx = sansCommentaires(readFileSync(fileURLToPath(new URL("./components/DelegationAssistant.jsx", import.meta.url)), "utf8"));
  const demandeJsx = sansCommentaires(readFileSync(fileURLToPath(new URL("./components/DemandePoste.jsx", import.meta.url)), "utf8"));
  const delegationModule = sansCommentaires(readFileSync(fileURLToPath(new URL("./delegation.js", import.meta.url)), "utf8"));

  it("DelegationAssistant.jsx et DemandePoste.jsx importent le socle i18n", () => {
    assert.match(delegationJsx, /from "\.\.\/i18n\.js"/);
    assert.match(demandeJsx, /from "\.\.\/i18n\.js"/);
  });
  it("les anciens libelles francais ne sont plus ecrits en dur dans les deux ecrans", () => {
    for (const ancien of ["Votre assistant", "Copier le code", "Masquer le code", "Générer le code", "Confier à un assistant", "Mettre fin", "Délégation active"]) {
      assert.ok(!delegationJsx.includes(ancien), `libelle encore en dur : ${ancien}`);
    }
    for (const ancien of ["Demander un nouveau poste", "Envoyer la demande", "Vos demandes", "Aucune demande.", "Libellé proposé", "Annuler ma demande"]) {
      assert.ok(!demandeJsx.includes(ancien), `libelle encore en dur : ${ancien}`);
    }
    for (const ancien of ["Il reste", "a pris fin", "a été coupée", "Cet assistant n'est pas disponible", "Ne partagez pas votre écran"]) {
      assert.ok(!delegationModule.includes(ancien), `texte encore en dur : ${ancien}`);
    }
  });
  it("chaque cle t()/tn() des deux ecrans et de delegation.js existe en fr et en en", () => {
    const present = (dico, cle) => Object.hasOwn(dico, cle) || (Object.hasOwn(dico, `${cle}.one`) && Object.hasOwn(dico, `${cle}.other`));
    for (const cle of [...clesUtilisees(delegationJsx), ...clesUtilisees(demandeJsx), ...clesUtilisees(delegationModule)]) {
      assert.ok(present(fr, cle), `cle absente de fr : ${cle}`);
      assert.ok(present(en, cle), `cle absente de en : ${cle}`);
    }
  });
});

describe("parite des cles du lot (fr et en, memes parametres)", () => {
  const parametres = (texte) => [...texte.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
  const clesLot = Object.keys(fr).filter((k) => k.startsWith("parcours.delegation.") || k.startsWith("parcours.demande_poste."));
  it("les cles du lot existent et ont les memes parametres dans les deux langues", () => {
    assert.ok(clesLot.length > 30, "le lot ajoute ses cles de delegation et de demande de poste");
    for (const cle of clesLot) {
      assert.ok(Object.hasOwn(en, cle), `cle absente de en : ${cle}`);
      assert.deepEqual(parametres(en[cle]), parametres(fr[cle]), `parametres differents pour ${cle}`);
    }
  });
});

describe("menu (nav.js) : libelles traduits, droits inchanges", () => {
  it("en francais, les libelles du menu sont ceux d'aujourd'hui", () => {
    assert.equal(ACCUEIL.label, "Aujourd'hui");
    assert.equal(A_VALIDER.label, "À valider");
    assert.deepEqual(SECTIONS.map((s) => libelleSection(s)), ["Parc", "Personnes", "Support", "Cybersécurité", "Administration"]);
    assert.equal(libelleEntree(SECTIONS[0].items[0]), "Matériel");
    assert.equal(libelleEntree(SECTIONS.find((s) => s.id === "admin").items[0]), "Paramétrage");
  });
  it("en anglais, les libelles du menu passent en en-GB", () => {
    definirLangue("en");
    assert.equal(ACCUEIL.label, "Today");
    assert.equal(A_VALIDER.label, "To approve");
    assert.deepEqual(SECTIONS.map((s) => libelleSection(s)), ["Equipment", "People", "Support", "Cybersecurity", "Administration"]);
    assert.equal(libelleEntree(SECTIONS[0].items[0]), "Equipment");
    assert.equal(libelleEntree(SECTIONS.find((s) => s.id === "admin").items[0]), "Settings");
  });
  it("les entrees reservees a l'informatique restent masquees pour les autres roles, dans les deux langues", () => {
    const reservees = SECTIONS.flatMap((s) => s.items).filter((i) => i.roles);
    assert.ok(reservees.length > 0);
    for (const langue of ["fr", "en"]) {
      definirLangue(langue);
      for (const item of reservees) {
        assert.equal(visible(item, "informatique"), true, `${langue} ${item.to}`);
        for (const role of ["rh", "lecture", "demandeur"]) assert.equal(visible(item, role), false, `${langue} ${item.to} ${role}`);
      }
      for (const chemin of ["/tickets", "/parametres", "/comptes", "/rgpd", "/import", "/journal", "/stockage", "/renouvellements"]) {
        assert.equal(routeVisible(chemin, "informatique"), true, `${langue} ${chemin}`);
        for (const role of ["rh", "lecture", "demandeur"]) assert.equal(routeVisible(chemin, role), false, `${langue} ${chemin} ${role}`);
      }
    }
  });
});

describe("DemandePoste : statuts et avertissement deja traduits (postes.js)", () => {
  it("en francais, statuts et avertissement restent ceux d'aujourd'hui", () => {
    assert.equal(STATUTS_DEMANDE.en_attente, "en attente");
    assert.equal(STATUTS_DEMANDE.acceptee, "acceptée");
    assert.equal(avertissementMotif(), "Ne pas indiquer de nom de salarié ni aucune information personnelle : décrivez le besoin (nouvelle activité, nouveau site...), pas la personne.");
  });
  it("en anglais, statuts et avertissement passent en en-GB", () => {
    definirLangue("en");
    assert.equal(STATUTS_DEMANDE.en_attente, "pending");
    assert.equal(STATUTS_DEMANDE.acceptee, "accepted");
    assert.equal(avertissementMotif(), "Do not include an employee name or any personal information: describe the need (new activity, new site...), not the person.");
  });
});
