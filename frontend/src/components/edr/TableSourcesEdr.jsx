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

import { Link } from "react-router-dom";
import CarteParametre from "../parametres/CarteParametre.jsx";
import Bouton from "../charte/Bouton.jsx";
import Tableau from "../charte/Tableau.jsx";
import { Donnee } from "../../donnee.js";
import {
  derniereLectureSources,
  sourcesDuModeEdr,
  totauxSources,
} from "../../edrSource.js";
import { formaterDateHeure } from "../../format.js";
import { t } from "../../i18n.js";

const LIEN_SOURCE_EDR = "/parametres?theme=jetons&onglet=integrations#source-edr";

// Etat et synthese des sources EDR (tuiles et tableau, lecture seule si onSupprimerSource absent).
export default function TableSourcesEdr({
  sources,
  mode,
  etatApi,
  errRechargementSources,
  rechargementOccupe = false,
  onReessayerRechargement,
  onSupprimerSource,
  titre = null,
  sansTuiles = false,
  lienParametrage = false,
}) {
  const modeEffectif = mode === "api" ? "api" : "csv";
  const sourcesMode = sourcesDuModeEdr(sources, modeEffectif);
  const derniereLecture = derniereLectureSources(sourcesMode)
    || (modeEffectif === "api" ? etatApi?.derniere_lecture_le || null : null);
  const totaux = totauxSources(sourcesMode);
  const actives = Math.max(0, totaux.nb_machines - totaux.nb_disparues);
  const cvesTuile = modeEffectif === "api" && etatApi?.etat_cves === "non_lue"
    ? t("jetons.edr.api_non_lue")
    : totaux.nb_cves;
  const logicielsTuile = modeEffectif === "api" && etatApi?.etat_logiciels === "non_lue"
    ? t("jetons.edr.api_non_lue")
    : totaux.nb_logiciels;

  const colonnesSources = [
    { cle: "nom", titre: t("jetons.edr.col_nom"), classe: "k-edr-col-nom", rendu: (s) => <Donnee>{s.nom}</Donnee> },
    { cle: "derniere_lecture_le", titre: t("jetons.edr.col_derniere_lecture"), rendu: (s) => formaterDateHeure(s.derniere_lecture_le, t("jetons.edr.aucun_import")) },
    { cle: "nb_machines", titre: t("jetons.edr.col_machines"), classe: "k-nombre", rendu: (s) => `${Math.max(0, s.nb_machines - s.nb_disparues)} / ${s.nb_machines}` },
    {
      cle: "nb_cves",
      titre: t("jetons.edr.col_cves"),
      classe: "k-nombre",
      rendu: (s) => (s.mode === "api" && etatApi?.etat_cves === "non_lue" ? t("jetons.edr.api_non_lue") : s.nb_cves),
    },
    {
      cle: "nb_logiciels",
      titre: t("jetons.edr.col_logiciels"),
      classe: "k-nombre",
      rendu: (s) => (s.mode === "api" && etatApi?.etat_logiciels === "non_lue" ? t("jetons.edr.api_non_lue") : s.nb_logiciels),
    },
  ];

  if (typeof onSupprimerSource === "function") {
    colonnesSources.push({
      cle: "actions",
      titre: t("jetons.edr.col_actions"),
      classe: "k-actions",
      rendu: (s) => (
        <Bouton variante="danger-discret" className="k-edr-btn-supprimer" onClick={() => onSupprimerSource(s)}>
          {t("jetons.edr.btn_supprimer")}
        </Bouton>
      ),
    });
  }

  return (
    <CarteParametre titre={titre || t("jetons.edr.carte_etat_titre")}>
      {errRechargementSources && (
        <div className="k-encadre attention k-edr-rechargement" role="alert">
          <span>{t("jetons.edr.erreur_rechargement_sources", { detail: errRechargementSources })}</span>
          <Bouton onClick={onReessayerRechargement} disabled={rechargementOccupe}>
            {t("jetons.edr.reessayer")}
          </Bouton>
        </div>
      )}
      {!sansTuiles && (
        <>
          <div className="k-edr-tuiles">
            <div className="k-edr-tuile">
              <span className="k-edr-tuile-valeur">
                {derniereLecture ? formaterDateHeure(derniereLecture) : t("jetons.edr.aucun_import")}
              </span>
              <span className="k-edr-tuile-libelle">{t("jetons.edr.tuile_derniere_lecture")}</span>
            </div>
            <div className="k-edr-tuile">
              <span className="k-edr-tuile-valeur">{actives}</span>
              <span className="k-edr-tuile-libelle">{t("jetons.edr.tuile_machines_actives")}</span>
            </div>
            <div className="k-edr-tuile">
              <span className="k-edr-tuile-valeur">{totaux.nb_disparues}</span>
              <span className="k-edr-tuile-libelle">{t("jetons.edr.tuile_machines_disparues")}</span>
            </div>
            <div className="k-edr-tuile">
              <span className="k-edr-tuile-valeur">{cvesTuile}</span>
              <span className="k-edr-tuile-libelle">{t("jetons.edr.tuile_cves")}</span>
            </div>
            <div className="k-edr-tuile">
              <span className="k-edr-tuile-valeur">{logicielsTuile}</span>
              <span className="k-edr-tuile-libelle">{t("jetons.edr.tuile_logiciels")}</span>
            </div>
          </div>
          <p className="k-aide">{t("jetons.edr.mention_minimisation")}</p>
        </>
      )}
      <Tableau
        legende={t("jetons.edr.sources_legende")}
        legendeMasquee
        colonnes={colonnesSources}
        lignes={sources}
        cleLigne={(s) => s.id}
        empilable
        vide={t("jetons.edr.sources_vide")}
      />
      {lienParametrage && (
        <p className="k-aide k-espace-haut">
          {t("jetons.edr.import_supprimer_lien_avant")}
          <Link to={LIEN_SOURCE_EDR}>{t("jetons.edr.import_supprimer_lien")}</Link>.
        </p>
      )}
    </CarteParametre>
  );
}
