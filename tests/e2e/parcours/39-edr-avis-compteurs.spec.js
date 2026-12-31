/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini).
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

// Compteurs EDR dans "Avis a valider" (lot E5) : E5-01, E5-02, fiche non lue, source desactivee,
// erreur route compteurs non bloquante, axe-core clair/sombre et 3 captures 1280 px. Donnees fictives ZZ-TEST-*.
import AxeBuilder from "@axe-core/playwright";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "@playwright/test";

test.describe.configure({ mode: "serial" });

const SORTIE_CAPTURES = process.env.KIKAN_E2E_SORTIE
  ? join(process.env.KIKAN_E2E_SORTIE, "captures-edr-avis")
  : null;

async function capturer(page, nom, largeur = 1280, hauteur = 900) {
  if (!SORTIE_CAPTURES) return;
  mkdirSync(SORTIE_CAPTURES, { recursive: true });
  await page.setViewportSize({ width: largeur, height: hauteur });
  await page.screenshot({ path: join(SORTIE_CAPTURES, `${nom}-${largeur}.png`), animations: "disabled", fullPage: true });
}

const VEILLE_OK = {
  active: true,
  derniere_lecture: "2026-12-30T06:00:00Z",
  erreur: null,
  ignores: 0,
  non_lus: { nombre: 0, au_moins: false, references: [], url_liste: null },
  intervalle_heures: 6,
  conservation_jours: 90,
  conservation_sans_lecture_jours: 30,
};

const AVIS_A_VALIDER = [
  {
    reference: "CERTFR-2026-ALE-901",
    type: "alerte",
    titre: "ZZ-TEST Vulnerabilite critique Navigateur Demo",
    resume: "Faille fictive dans le moteur de rendu.",
    publie_le: "2026-12-25",
    lu_le: "2026-12-30T06:00:00Z",
    statut: "a_valider",
    traite_le: null,
    lien: "https://www.cert.ssi.gouv.fr/alerte/CERTFR-2026-ALE-901/",
  },
  {
    reference: "CERTFR-2026-AVI-9015",
    type: "avis",
    titre: "ZZ-TEST Vulnerabilite Pare-feu Materiel Demo",
    resume: "Faille fictive sur boitier reseau.",
    publie_le: "2026-12-24",
    lu_le: "2026-12-30T06:00:00Z",
    statut: "a_valider",
    traite_le: null,
    lien: "https://www.cert.ssi.gouv.fr/avis/CERTFR-2026-AVI-9015/",
  },
];

const AVIS_ECARTES = [
  {
    reference: "CERTFR-2026-AVI-9001",
    type: "avis",
    titre: "ZZ-TEST Avis ecarte fictif",
    resume: "Aucun badge EDR ne doit apparaitre ici.",
    publie_le: "2026-12-20",
    lu_le: "2026-12-21T06:00:00Z",
    statut: "ecarte",
    traite_le: "2026-12-22T08:00:00Z",
    lien: "https://www.cert.ssi.gouv.fr/avis/CERTFR-2026-AVI-9001/",
  },
];

test("E5 : cas normal (E5-01/E5-02 + axe clair/sombre), CVE non lue + produit, fiche non lue, cache apres ecarter, source desactivee, erreur 503 non bloquante", async ({ page }) => {
  let modeEdr = "normal";
  let appelsEcarter = 0;
  let appelsCompteurs = 0;
  let avisCourants = [...AVIS_A_VALIDER];

  await page.route("**/api/correctifs/avis?*", (route) => {
    const url = new URL(route.request().url());
    const statut = url.searchParams.get("statut");
    const lignes = statut === "ecarte" ? AVIS_ECARTES : avisCourants;
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ veille: VEILLE_OK, total: lignes.length, lignes }),
    });
  });

  await page.route("**/api/correctifs/avis/ecarter", (route) => {
    appelsEcarter += 1;
    const corps = route.request().postDataJSON();
    const aRetirer = new Set(corps?.references || []);
    avisCourants = avisCourants.filter((a) => !aRetirer.has(a.reference));
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ecartes: aRetirer.size }),
    });
  });

  await page.route("**/api/correctifs/avis/compteurs-edr", (route) => {
    appelsCompteurs += 1;
    if (modeEdr === "erreur") {
      return route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "indisponible" }) });
    }
    if (modeEdr === "cve_non_lue_produit") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          source_active: true,
          couverture_configuree: true,
          derniere_lecture_le: "2026-12-30T06:15:00Z",
          donnees_anciennes: false,
          sources_anciennes: [],
          seuil_alerte_heures: 48,
          seuil_obsolescence_jours: 7,
          etat_cves: "non_lue",
          etat_logiciels: "lue",
          machines_kikan_total: 48,
          machines_kikan_couvertes: 42,
          nb_hors_couverture: 6,
          nb_hors_inventaire: 1,
          compteurs: [
            {
              reference: "CERTFR-2026-ALE-901",
              etat_fiche: "lue",
              nb_concerne_cve: 0,
              nb_a_verifier_produit: 2,
              nb_hors_inventaire: 0,
              nb_sans_correspondance: 40,
              tronque: false,
              motifs_troncature: [],
              aucune_correspondance_fiable: false,
            },
            {
              reference: "CERTFR-2026-AVI-9015",
              etat_fiche: "vide",
              nb_concerne_cve: 0,
              nb_a_verifier_produit: 0,
              nb_hors_inventaire: 0,
              nb_sans_correspondance: 0,
              tronque: false,
              motifs_troncature: [],
              aucune_correspondance_fiable: false,
            },
          ],
        }),
      });
    }
    if (modeEdr === "desactivee") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          source_active: false,
          couverture_configuree: false,
          derniere_lecture_le: null,
          donnees_anciennes: false,
          sources_anciennes: [],
          seuil_alerte_heures: 48,
          seuil_obsolescence_jours: 7,
          etat_cves: null,
          etat_logiciels: null,
          machines_kikan_total: null,
          machines_kikan_couvertes: null,
          nb_hors_couverture: null,
          nb_hors_inventaire: 0,
          compteurs: [],
        }),
      });
    }
    if (modeEdr === "fiche_non_lue") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          source_active: true,
          couverture_configuree: true,
          derniere_lecture_le: "2026-12-30T06:15:00Z",
          donnees_anciennes: false,
          sources_anciennes: [],
          seuil_alerte_heures: 48,
          seuil_obsolescence_jours: 7,
          etat_cves: "lue",
          etat_logiciels: "lue",
          machines_kikan_total: 48,
          machines_kikan_couvertes: 42,
          nb_hors_couverture: 6,
          nb_hors_inventaire: 1,
          compteurs: [
            {
              reference: "CERTFR-2026-ALE-901",
              etat_fiche: "en_attente",
              nb_concerne_cve: 0,
              nb_a_verifier_produit: 0,
              nb_hors_inventaire: 0,
              nb_sans_correspondance: 0,
              tronque: false,
              motifs_troncature: [],
              aucune_correspondance_fiable: false,
            },
            {
              reference: "CERTFR-2026-AVI-9015",
              etat_fiche: "echec",
              nb_concerne_cve: 0,
              nb_a_verifier_produit: 0,
              nb_hors_inventaire: 0,
              nb_sans_correspondance: 0,
              tronque: false,
              motifs_troncature: [],
              aucune_correspondance_fiable: false,
            },
          ],
        }),
      });
    }
    if (modeEdr === "active_ancienne") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          source_active: true,
          couverture_configuree: true,
          derniere_lecture_le: "2026-12-20T06:15:00Z",
          donnees_anciennes: true,
          sources_anciennes: ["Machines", "CVE", "Logiciels"],
          seuil_alerte_heures: 48,
          seuil_obsolescence_jours: 7,
          etat_cves: "lue",
          etat_logiciels: "lue",
          machines_kikan_total: 48,
          machines_kikan_couvertes: 42,
          nb_hors_couverture: 6,
          nb_hors_inventaire: 2,
          compteurs: [
            {
              reference: "CERTFR-2026-ALE-901",
              etat_fiche: "lue",
              nb_concerne_cve: 3,
              nb_a_verifier_produit: 1,
              nb_hors_inventaire: 2,
              nb_sans_correspondance: 38,
              tronque: false,
              motifs_troncature: [],
              aucune_correspondance_fiable: false,
            },
            {
              reference: "CERTFR-2026-AVI-9015",
              etat_fiche: "lue",
              nb_concerne_cve: 0,
              nb_a_verifier_produit: 0,
              nb_hors_inventaire: 0,
              nb_sans_correspondance: 42,
              tronque: false,
              motifs_troncature: [],
              aucune_correspondance_fiable: true,
            },
          ],
        }),
      });
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        source_active: true,
        couverture_configuree: true,
        derniere_lecture_le: "2026-12-30T06:15:00Z",
        donnees_anciennes: false,
        sources_anciennes: [],
        seuil_alerte_heures: 48,
        seuil_obsolescence_jours: 7,
        etat_cves: "lue",
        etat_logiciels: "lue",
        machines_kikan_total: 48,
        machines_kikan_couvertes: 42,
        nb_hors_couverture: 6,
        nb_hors_inventaire: 1,
        compteurs: [
          {
            reference: "CERTFR-2026-ALE-901",
            etat_fiche: "lue",
            nb_concerne_cve: 3,
            nb_a_verifier_produit: 1,
            nb_hors_inventaire: 1,
            nb_sans_correspondance: 39,
            tronque: false,
            motifs_troncature: [],
            aucune_correspondance_fiable: false,
          },
          {
            reference: "CERTFR-2026-AVI-9015",
            etat_fiche: "lue",
            nb_concerne_cve: 0,
            nb_a_verifier_produit: 0,
            nb_hors_inventaire: 0,
            nb_sans_correspondance: 42,
            tronque: false,
            motifs_troncature: [],
            aucune_correspondance_fiable: true,
          },
        ],
      }),
    });
  });

  try {
    // 1. Cas normal (E5-01 et E5-02)
    await page.goto("/vulnerabilites");
    await expect(page.getByText("42 / 48 machines Kikan couvertes (6 hors couverture)")).toBeVisible();
    await expect(page.getByText("Aucune correspondance ne veut pas dire que la machine est à l'abri.")).toHaveCount(1);
    await expect(page.getByText("3 concernées (CVE trouvée)")).toBeVisible();
    await expect(page.getByText("1 à vérifier (produit présent)")).toBeVisible();
    await expect(page.getByText("Aucune correspondance (EDR)")).toBeVisible();

    // Liste ecartes : aucun badge EDR
    await page.locator("details summary").click();
    const listeEcartes = page.getByRole("list", { name: /Avis écartés/i });
    await expect(listeEcartes.locator(".k-avis-edr-ligne")).toHaveCount(0);
    await page.locator("details summary").click();

    await capturer(page, "edr-avis-normal");

    // Audit axe-core clair et sombre (WCAG 2.2 A/AA, 0 critique/grave)
    for (const scheme of ["light", "dark"]) {
      await page.emulateMedia({ colorScheme: scheme });
      const res = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
      const graves = res.violations.filter((v) => v.impact === "critical" || v.impact === "serious");
      expect(graves, `axe ${scheme} : ${JSON.stringify(graves.map((g) => g.id))}`).toEqual([]);
    }
    await page.emulateMedia({ colorScheme: "light" });

    // 1b. Lot B : CVE non lue a cote d'un resultat produit + fiche vide + pas de recalcul apres ecarter
    modeEdr = "cve_non_lue_produit";
    avisCourants = [...AVIS_A_VALIDER];
    await page.reload();
    await expect(page.getByText("2 à vérifier (produit présent)")).toBeVisible();
    await expect(page.getByText("CVE : Non lue")).toBeVisible();
    await expect(page.getByText("Fiche sans CVE ni produit (EDR)")).toBeVisible();
    await expect(page.getByText(/machines lues sans correspondance/)).toHaveCount(0);
    await capturer(page, "edr-avis-cve-non-lue-produit");

    const appelsAvantEcarter = appelsCompteurs;
    await page.getByRole("button", { name: /Écarter : CERTFR-2026-ALE-901/i }).click();
    await expect.poll(() => appelsEcarter).toBe(1);
    await expect(page.getByText("Fiche sans CVE ni produit (EDR)")).toBeVisible();
    expect(appelsCompteurs, "ecarter un avis ne doit pas relancer /compteurs-edr").toBe(appelsAvantEcarter);
    avisCourants = [...AVIS_A_VALIDER];

    // 2. Cas fiche non lue / illisible : jamais "Aucune correspondance (EDR)"
    modeEdr = "fiche_non_lue";
    await page.reload();
    await expect(page.getByText("Fiche pas encore lue (EDR)")).toBeVisible();
    await expect(page.getByText("Fiche illisible (EDR)")).toBeVisible();
    await expect(page.getByText("Aucune correspondance (EDR)")).toHaveCount(0);
    await capturer(page, "edr-avis-fiche-non-lue");

    // 3. Cas source desactivee
    modeEdr = "desactivee";
    await page.reload();
    await expect(page.getByText("Source EDR désactivée.")).toBeVisible();
    await expect(page.locator(".k-avis-edr-ligne")).toHaveCount(0);
    await capturer(page, "edr-avis-source-desactivee");

    // 4. Erreur 503 sur /compteurs-edr : liste et actions toujours utilisables
    modeEdr = "erreur";
    await page.reload();
    await expect(page.getByText(/Compteurs EDR indisponibles/i)).toBeVisible();
    await expect(page.getByText("ZZ-TEST Vulnerabilite critique Navigateur Demo")).toBeVisible();
    const ecarterAvant503 = appelsEcarter;
    await page.getByRole("button", { name: /Écarter : CERTFR-2026-ALE-901/i }).click();
    await expect.poll(() => appelsEcarter).toBe(ecarterAvant503 + 1);

    // 5. Ecran 360 px : source active (bandeau, badges, details, donnees anciennes) puis desactivee, 0 debordement
    avisCourants = [...AVIS_A_VALIDER];
    await page.setViewportSize({ width: 360, height: 800 });
    modeEdr = "active_ancienne";
    await page.reload();
    await expect(page.getByText("42 / 48 machines Kikan couvertes (6 hors couverture)")).toBeVisible();
    await expect(page.getByText("3 concernées (CVE trouvée)")).toBeVisible();
    await expect(page.getByText(/Machines, CVE, Logiciels/)).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
    await capturer(page, "edr-avis-active", 360, 800);

    modeEdr = "desactivee";
    await page.reload();
    await expect(page.getByText("Source EDR désactivée.")).toBeVisible();
    await expect(page.getByText("Aucune correspondance ne veut pas dire que la machine est à l'abri.")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
    await capturer(page, "edr-avis-desactivee", 360, 800);
  } finally {
    await page.unroute("**/api/correctifs/avis?*");
    await page.unroute("**/api/correctifs/avis/ecarter");
    await page.unroute("**/api/correctifs/avis/compteurs-edr");
  }
});
