/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

import { readFileSync } from "node:fs";
import { afterEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import fr from "./i18n/fr.js";
import en from "./i18n/en.js";
import frParametrage from "./i18n/fr/parametrage.js";
import { LANGUE_DEFAUT, definirLangue, t, tn } from "./i18n.js";
import { ETATS_EXPORT_GLPI, ETATS_IMPORT_GLPI, SECTIONS_PARAMETRAGE, etatGlpi, etatJeton, libelleSection } from "./parametrage.js";
import { THEMES_PARAMETRAGE, libelleTheme, resumeTheme } from "./parametrageThemes.js";
import {
  avertissementChangement, badgeEtat, badgeEtatApplication, libellePeriode, libellePeriodeApplication, messageEncadre, texteEcheance,
} from "./revuePeriode.js";

afterEach(() => definirLangue(LANGUE_DEFAUT));

const FICHIERS_L11 = [
  "./avisVeille.js",
  "./dureesConnexion.js",
  "./parametrage.js",
  "./parametrageThemes.js",
  "./revuePeriode.js",
  "./components/parametres/CarteParametre.jsx",
  "./pages/Parametres.jsx",
  "./pages/ParametresPostes.jsx",
  "./pages/ParametresRevue.jsx",
  "./pages/parametres/ThemeConnexion.jsx",
  "./pages/parametres/ThemeReferentiels.jsx",
  "./pages/parametres/ThemeSupport.jsx",
];

describe("i18n lot L11 - domaine parametrage", () => {
  it("themes, sections, etats jeton et GLPI basculent en en-GB et restent identiques en fr", () => {
    assert.equal(libelleTheme("referentiels"), "Référentiels métier");
    assert.equal(libelleSection("postes"), "Postes");
    assert.equal(libelleSection("revue-acces"), "Revue des accès");
    assert.equal(libelleSection("accueil"), "Page d'accueil");
    assert.deepEqual(etatJeton({ actif: false, expire: true }), { libelle: "révoqué", ton: "danger" });
    assert.deepEqual(etatGlpi(ETATS_IMPORT_GLPI, "homonyme"), { libelle: "Homonyme dans Kikan", ton: "danger" });

    definirLangue("en");
    assert.equal(libelleTheme("referentiels"), "Business lists");
    assert.equal(libelleTheme("connexion"), "Sign-in and directory");
    assert.match(resumeTheme("support"), /access review, emails, documents and sealing/);
    assert.equal(THEMES_PARAMETRAGE[0][1], "Business lists");
    assert.equal(libelleSection("postes"), "Job roles");
    assert.equal(libelleSection("services"), "Departments");
    assert.equal(libelleSection("revue-acces"), "Access review");
    assert.equal(libelleSection("accueil"), "Home page");
    assert.equal(SECTIONS_PARAMETRAGE[0][1], "Equipment types");
    assert.deepEqual(etatJeton({ actif: false, expire: true }), { libelle: "revoked", ton: "danger" });
    assert.deepEqual(etatJeton({ actif: true, expire: true }), { libelle: "expired", ton: "danger" });
    assert.deepEqual(etatJeton({ actif: true, expire: false }), { libelle: "active", ton: "ok" });
    assert.deepEqual(etatGlpi(ETATS_IMPORT_GLPI, "homonyme"), { libelle: "Namesake in Kikan", ton: "danger" });
    assert.deepEqual(etatGlpi(ETATS_EXPORT_GLPI, "a_creer"), { libelle: "To create in GLPI", ton: "ok" });
  });

  it("revuePeriode.js bascule en en-GB et garde ses formulations francaises par defaut", () => {
    assert.equal(libellePeriode(12), "12 mois (1 an)");
    assert.equal(badgeEtat("en_retard", -5).texte, "en retard de 5 jours");
    assert.equal(texteEcheance(null), "dès maintenant (aucune revue complète)");

    definirLangue("en");
    assert.equal(libellePeriode(12), "12 months (1 year)");
    assert.equal(libellePeriode(1), "1 month");
    assert.equal(libellePeriode(3), "3 months");
    assert.equal(libellePeriodeApplication(null, 6), "Global (6 months)");
    assert.equal(badgeEtat("en_retard", -5).texte, "overdue by 5 days");
    assert.equal(badgeEtat("bientot_due", 0).texte, "due today");
    assert.equal(badgeEtat("bientot_due", 1).texte, "due soon (1 day)");
    assert.equal(badgeEtat("a_jour", 10).texte, "up to date (in 10 days)");
    assert.equal(badgeEtat("a_jour", 100).texte, "up to date");
    assert.equal(badgeEtatApplication("aucune", null).texte, "no review covering it");
    assert.equal(texteEcheance(null), "due immediately (no full review)");
    assert.match(messageEncadre({ etat: "aucune", echeance: null }).texte, /No full review has been closed yet/);
    assert.match(
      avertissementChangement(3, 12, { echeance: "2026-12-15", etat: "a_jour" }, { echeance: "2027-09-15", etat: "a_jour" }).texte,
      /delays the next review by 274 days/,
    );
  });

  it("pluriels tn() du parametrage : 0 au singulier en fr, au pluriel en en-GB", () => {
    assert.equal(tn("parametrage.liste.msg_renomme", 0), "Renommé : 0 fiche mise à jour.");
    assert.equal(tn("parametrage.postes.nb_salaries", 1), "1 salarié");
    assert.equal(tn("parametrage.fusion.confirmer_btn", 2), "Fusionner 2 matériels");

    definirLangue("en");
    assert.equal(tn("parametrage.liste.msg_renomme", 0), "Renamed: 0 records updated.");
    assert.equal(tn("parametrage.liste.msg_renomme", 1), "Renamed: 1 record updated.");
    assert.equal(tn("parametrage.postes.nb_salaries", 0), "0 employees");
    assert.equal(tn("parametrage.postes.nb_salaries", 2), "2 employees");
    assert.equal(tn("parametrage.fusion.confirmer_btn", 1), "Merge 1 item");
    assert.equal(tn("parametrage.fusion.confirmer_btn", 3), "Merge 3 items");
    assert.equal(t("parametrage.carte.modifie"), "Unsaved changes");
    assert.equal(t("parametrage.page.titre"), "Settings");
  });

  it("chaque cle appelee dans les fichiers L11 existe dans les dictionnaires, aucune cle morte, ni compter/pluriel, et Donnee est utilise", () => {
    const utilisees = new Set();
    let avecDonnee = 0;
    for (const chemin of FICHIERS_L11) {
      const src = readFileSync(new URL(chemin, import.meta.url), "utf8");
      assert.doesNotMatch(src, /\b(compter|pluriel)\s*\(/, `${chemin} utilise encore compter() ou pluriel()`);
      if (/<Donnee\b/.test(src)) avecDonnee += 1;
      for (const m of src.matchAll(/\bt\("([^"]+)"/g)) {
        assert.ok(m[1] in fr && m[1] in en, `${chemin} : cle t("${m[1]}") absente du dictionnaire`);
        if (m[1].startsWith("parametrage.")) utilisees.add(m[1]);
      }
      for (const m of src.matchAll(/\bt\([^)]*?\?\s*"(parametrage\.[^"]+)"\s*:\s*"(parametrage\.[^"]+)"/g)) {
        for (const cle of [m[1], m[2]]) {
          assert.ok(cle in fr && cle in en, `${chemin} : cle "${cle}" absente du dictionnaire`);
          utilisees.add(cle);
        }
      }
      for (const m of src.matchAll(/\btn\("([^"]+)"/g)) {
        assert.ok(`${m[1]}.one` in fr && `${m[1]}.other` in fr, `${chemin} : cle tn("${m[1]}") absente du dictionnaire`);
        utilisees.add(`${m[1]}.one`);
        utilisees.add(`${m[1]}.other`);
      }
    }
    assert.ok(avecDonnee >= 3, "les ecrans du parametrage enveloppent les donnees saisies dans <Donnee>");

    // Cles dynamiques (theme.*, section.*, glpi.*, sso.motif.*, liste.{kind}.*, tickets.delai_*)
    for (const cle of Object.keys(frParametrage)) {
      if (/^parametrage\.(theme\.|section\.|glpi\.|sso\.motif\.|liste\.(types|categories-besoin|services)\.|tickets\.delai_)/.test(cle)) {
        utilisees.add(cle);
      }
    }
    const mortes = Object.keys(frParametrage).filter((k) => !utilisees.has(k));
    assert.deepEqual(mortes, [], `cles mortes dans parametrage.js : ${mortes.join(", ")}`);
  });
});
