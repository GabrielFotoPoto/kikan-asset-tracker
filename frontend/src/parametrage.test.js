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

// Domaine Pilotage et administration (lot 5 de la charte), ecran Parametrage en reglages : sections et adresse, etats
// affiches en libelles avec un ton, et absence de style en ligne dans ses ecrans (preparation du retrait de
// 'unsafe-inline' de la CSP). Donnees fictives.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { TONS } from "./statuts.js";
import {
  ETATS_EXPORT_GLPI, ETATS_IMPORT_GLPI, SECTIONS_PARAMETRAGE, adresseSection, adresseTheme, clesDe, empreinte, estModifie, etatGlpi,
  etatJeton, fusionnerCles, libelleSection, sectionDeAdresse, texteResume, themeDeAdresse, tonDemande, tonMode, tonUsage, vueDeAdresse,
} from "./parametrage.js";
import { STATUTS_DEMANDE } from "./postes.js";

const ici = dirname(fileURLToPath(import.meta.url));

test("sections : 17 cles uniques, celles visees par la palette et les autres ecrans", () => {
  const cles = SECTIONS_PARAMETRAGE.map(([k]) => k);
  assert.equal(cles.length, 17);
  assert.equal(new Set(cles).size, cles.length);
  for (const cle of ["types", "postes", "couts", "tickets", "revue-acces", "mail", "accueil", "integrations", "evenements-sortants", "auth", "etat", "previsions"]) assert.ok(cles.includes(cle), cle);
});

test("section lue dans l'adresse : cle connue, sinon la premiere ; retour d'un test SSO vers Authentification", () => {
  assert.equal(sectionDeAdresse("?onglet=postes"), "postes");
  assert.equal(sectionDeAdresse(""), "types");
  assert.equal(sectionDeAdresse(undefined), "types");
  assert.equal(sectionDeAdresse("?onglet=inconnue"), "types");
  assert.equal(sectionDeAdresse("?onglet=<script>"), "types");
  assert.equal(sectionDeAdresse("?sso_test=ok"), "auth");
  assert.equal(sectionDeAdresse("?onglet=mail&sso_test=refuse&motif=mfa"), "auth");
});

test("theme lu dans l'adresse : ?theme= seul ouvre sa premiere section, ?onglet= l'emporte, inconnu = premier theme", () => {
  assert.deepEqual(vueDeAdresse("?theme=jetons"), { theme: "jetons", section: "integrations" });
  assert.deepEqual(vueDeAdresse("?theme=connexion"), { theme: "connexion", section: "auth" });
  assert.deepEqual(vueDeAdresse("?theme=inconnu"), { theme: "referentiels", section: "types" });
  assert.deepEqual(vueDeAdresse("?theme=jetons&onglet=mail"), { theme: "support", section: "mail" });
  assert.equal(themeDeAdresse("?onglet=apparence"), "connexion");
  assert.equal(themeDeAdresse(""), "referentiels");
  assert.equal(sectionDeAdresse("?theme=support"), "tickets");
});

test("etat d'une carte de reglages : modifiee des que ses valeurs quittent la derniere empreinte", () => {
  const reference = empreinte({ serveur: "smtp.exemple.test", port: 25 });
  assert.equal(estModifie(reference, { serveur: "smtp.exemple.test", port: 25 }), false);
  assert.equal(estModifie(reference, { serveur: "smtp.exemple.test", port: 587 }), true);
  assert.equal(estModifie(null, { port: 25 }), false, "avant le chargement, rien a enregistrer");
});

test("enregistrement par carte : une carte n'envoie que ses cles, les brouillons des autres cartes restent", () => {
  const serveur = { actif: false, hote: "smtp.exemple.test", port: 25, rapport: true, rapport_jour: 1 };
  // L'utilisateur a coche « Activer l'envoi » et change le port, sans avoir enregistre la carte Envoi.
  const brouillon = { actif: true, hote: "smtp.exemple.test", port: 587, rapport: false, rapport_jour: 5 };
  const carteSmtp = ["hote", "port"];

  const corps = fusionnerCles(serveur, brouillon, carteSmtp);
  assert.deepEqual(corps, { actif: false, hote: "smtp.exemple.test", port: 587, rapport: true, rapport_jour: 1 }, "schema complet, carte SMTP seule");
  assert.equal(corps.actif, false, "enregistrer SMTP n'active pas l'envoi");
  assert.equal(corps.rapport_jour, 1, "enregistrer SMTP ne change pas le rapport mensuel");

  // Reprise apres un enregistrement reussi : seules les cles de la carte viennent du serveur.
  const apres = fusionnerCles(brouillon, { ...serveur, port: 587 }, carteSmtp);
  assert.deepEqual(apres, { actif: true, hote: "smtp.exemple.test", port: 587, rapport: false, rapport_jour: 5 });

  // Annuler une carte : elle reprend ses cles du serveur et laisse le brouillon des autres.
  const annule = fusionnerCles(brouillon, serveur, carteSmtp);
  assert.deepEqual(annule, { actif: true, hote: "smtp.exemple.test", port: 25, rapport: false, rapport_jour: 5 });

  assert.deepEqual(clesDe(brouillon, ["actif"]), { actif: true });
  assert.deepEqual(clesDe(serveur, []), {});
});

test("adresse et libelle d'une section", () => {
  assert.equal(adresseSection("revue-acces"), "/parametres?theme=support&onglet=revue-acces");
  assert.equal(adresseTheme("jetons"), "/parametres?theme=jetons");
  for (const [cle, libelle] of SECTIONS_PARAMETRAGE) {
    assert.equal(sectionDeAdresse(adresseSection(cle).split("?")[1]), cle);
    assert.equal(libelleSection(cle), libelle);
  }
  assert.equal(libelleSection("inconnue"), "");
});

test("etat d'un jeton : revoque l'emporte sur expire, sinon actif", () => {
  assert.deepEqual(etatJeton({ actif: false, expire: true }), { libelle: "révoqué", ton: "danger" });
  assert.deepEqual(etatJeton({ actif: true, expire: true }), { libelle: "expiré", ton: "danger" });
  assert.deepEqual(etatJeton({ actif: true, expire: false }), { libelle: "actif", ton: "ok" });
});

test("mode et usage d'un jeton : un ton de la charte", () => {
  assert.equal(tonMode(true), "ok");
  assert.equal(tonMode(false), "attention");
  assert.equal(tonUsage("assistant"), "info");
  assert.equal(tonUsage("outil"), "neutre");
});

test("etats GLPI : chaque etat a un libelle et un ton de la charte ; un code inconnu reste lisible", () => {
  for (const table of [ETATS_IMPORT_GLPI, ETATS_EXPORT_GLPI]) {
    for (const [libelle, ton] of Object.values(table)) {
      assert.ok(libelle.length > 0);
      assert.ok(TONS.includes(ton), ton);
    }
  }
  assert.deepEqual(etatGlpi(ETATS_IMPORT_GLPI, "homonyme"), { libelle: "Homonyme dans Kikan", ton: "danger" });
  assert.deepEqual(etatGlpi(ETATS_EXPORT_GLPI, "code_futur"), { libelle: "code_futur", ton: "neutre" });
});

test("resume d'une execution GLPI", () => {
  assert.equal(texteResume({ cree: 2, deja_lie: 1 }), "cree = 2 ; deja : lie = 1");
  assert.equal(texteResume({}), "");
  assert.equal(texteResume(undefined), "");
});

test("demandes d'ajout de poste : chaque statut a un ton de la charte", () => {
  for (const code of Object.keys(STATUTS_DEMANDE)) assert.ok(TONS.includes(tonDemande(code)), code);
  assert.equal(tonDemande("en_attente"), "attention");
  assert.equal(tonDemande("inconnu"), "neutre");
});

// Ecrans du groupe Parametrage migres a la charte : aucun style en ligne (attribut style de React) ni classe d'avant,
// ni bouton, tableau ou confirmation d'avant. « danger » n'est admis que comme ton d'un encadre (k-encadre danger).
const ECRANS_PARAMETRAGE = [
  "pages/Parametres.jsx", "pages/ParametresJetons.jsx", "pages/AssistantNouveauJeton.jsx", "pages/CartesPermissionsJeton.jsx",
  "pages/Glpi.jsx", "pages/ParametresPostes.jsx", "pages/ParametresRevue.jsx", "pages/DemandesPostes.jsx",
  "pages/ImportPostes.jsx", "components/Reglages.jsx",
  "pages/parametres/ThemeReferentiels.jsx", "pages/parametres/ThemeSupport.jsx", "pages/parametres/ThemeConnexion.jsx",
  "pages/parametres/ThemeJetons.jsx", "components/parametres/CarteParametre.jsx",
];
const CLASSES_AVANT = /className=[{`"][^"`]*(?<=["`\s])(ghost|tiles|tile|row|check|grid|badge|warn|chip|err|n|l|btn-petit|depot-fichier|filtres|table-scroll|badge-group|policy-page)(?=["`\s])/;

for (const fichier of ECRANS_PARAMETRAGE) {
  test(`${fichier} : ni style en ligne ni classe d'avant`, () => {
    const source = readFileSync(join(ici, fichier), "utf-8");
    assert.ok(!/\bstyle=\{/.test(source), "attribut style={...} trouvé");
    assert.ok(!CLASSES_AVANT.test(source), "classe d'avant trouvée");
    assert.ok(!/className="(?!k-encadre )[^"]*\bdanger\b/.test(source), "classe danger hors d'un encadre");
    assert.ok(!/<button\b/.test(source), "bouton natif : utiliser le composant Bouton");
    assert.ok(!/<table\b/.test(source), "tableau natif : utiliser le composant Tableau");
    assert.ok(!/ConfirmButton/.test(source), "ConfirmButton : utiliser le dialogue de suppression ou la confirmation commune");
    assert.ok(!/window\.confirm/.test(source), "window.confirm : utiliser la confirmation commune");
  });
}

test("Parametrage : les sections sont des liens de l'adresse ?onglet=, avec la section courante annoncee", () => {
  const source = readFileSync(join(ici, "pages/Parametres.jsx"), "utf-8");
  assert.ok(/aria-label=\{t\("parametrage\.page\.sections_aria"/.test(source), "liste des sections nommee");
  assert.ok(/aria-current=\{section === k \? "page" : undefined\}/.test(source), "section courante annoncee");
  assert.ok(/<Link to=\{adresseSection\(k\)\}/.test(source), "section en lien");
  assert.ok(/<Onglets libelle=\{t\("parametrage\.page\.themes_libelle"\)\}/.test(source), "themes en onglets");
});

test("Parametrage : un jeton ou un secret n'est jamais reaffiche apres sa creation", () => {
  const parametrage = readFileSync(join(ici, "pages/Parametres.jsx"), "utf-8");
  const jetons = readFileSync(join(ici, "pages/ParametresJetons.jsx"), "utf-8");
  const assistant = readFileSync(join(ici, "pages/AssistantNouveauJeton.jsx"), "utf-8");
  // Le secret d'un jeton ne vient que de la reponse de creation ; la liste ne porte que le prefixe.
  assert.ok(/setSecret\(\{ nom: r\.nom, jeton: r\.jeton/.test(assistant));
  assert.ok(!/\Wt\.jeton\b/.test(parametrage), "secret lu dans Parametres.jsx");
  assert.ok(!/\Wt\.jeton\b/.test(jetons), "secret lu dans la liste des jetons");
  // GLPI : seuls les indicateurs « defini » viennent du serveur, jamais la valeur d'un jeton.
  const glpi = readFileSync(join(ici, "pages/Glpi.jsx"), "utf-8");
  assert.ok(!/data\.(jeton|jeton_application|user_token|app_token)\b(?!_defini)/.test(glpi), "valeur d'un jeton GLPI affichee");
});

test("Parametrage (critere 16) : les cartes disposent d'une navigation gardee hors section (replace sentinelle, Ctrl+clic preserve)", () => {
  const parametrage = readFileSync(join(ici, "pages/Parametres.jsx"), "utf-8");
  const carte = readFileSync(join(ici, "components/parametres/CarteParametre.jsx"), "utf-8");
  assert.match(carte, /export function useSuivreLienParametrage\b/);
  assert.match(parametrage, /suivreLien=\{suivreVers\}/);
  assert.match(parametrage, /const quitterVers = async \(adresse\) =>/);
  assert.match(parametrage, /naviguer\(adresse, \{ replace: estSurSentinelle\(\) \}\)/);
});
