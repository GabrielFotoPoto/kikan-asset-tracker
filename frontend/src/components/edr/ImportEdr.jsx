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

import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorText } from "../../api.js";
import { useAuth } from "../../auth.jsx";
import { Feedback } from "../Notifications.jsx";
import { Loading, MessageErreur } from "../State.jsx";
import BadgeStatut from "../charte/BadgeStatut.jsx";
import Bouton from "../charte/Bouton.jsx";
import ImportCsvEdr from "./ImportCsvEdr.jsx";
import SynchroApiEdr from "./SynchroApiEdr.jsx";
import TableSourcesEdr from "./TableSourcesEdr.jsx";
import {
  derniereLectureSources,
  etatImportEdr,
  sourcesAnciennes,
  sourcesDuModeEdr,
} from "../../edrSource.js";
import { formaterDateHeure } from "../../format.js";
import { t } from "../../i18n.js";

const LIEN_SOURCE_EDR = "/parametres?theme=jetons&onglet=integrations#source-edr";

// Onglet EDR de la page Administration > Import (PR 2).
// Reserve au role informatique ; un echec de chargement n'affiche jamais les valeurs par defaut.
export default function ImportEdr() {
  const { user } = useAuth();
  const autorise = user?.role === "informatique";

  const [etat, setEtat] = useState("chargement"); // "chargement" | "pret" | "erreur"
  const [errChargement, setErrChargement] = useState(null);
  const [reglagesServeur, setReglagesServeur] = useState(null);
  const [etatApi, setEtatApi] = useState(null);
  const [sources, setSources] = useState([]);
  const [errRechargementSources, setErrRechargementSources] = useState(null);
  const [rechargementOccupe, setRechargementOccupe] = useState(false);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);

  const chargerTout = async () => {
    setEtat("chargement");
    setErrChargement(null);
    try {
      const [reg, srcs, apiEtat] = await Promise.all([
        api.get("/edr/reglages"),
        api.get("/edr/sources"),
        api.get("/edr/api/etat"),
      ]);
      setReglagesServeur(reg);
      setSources(Array.isArray(srcs) ? srcs : []);
      setEtatApi(apiEtat || null);
      setErrRechargementSources(null);
      setEtat("pret");
    } catch (ex) {
      setErrChargement(errorText(ex));
      setEtat("erreur");
    }
  };

  useEffect(() => {
    if (!autorise) return;
    chargerTout();
  }, [autorise]);

  if (!autorise) return null;

  if (etat === "chargement") {
    return (
      <section className="k-groupe" aria-label={t("jetons.edr.carte_reglages_titre")}>
        <div className="card">
          <Loading label={t("jetons.edr.chargement")} />
        </div>
      </section>
    );
  }

  if (etat === "erreur" || reglagesServeur === null) {
    return (
      <section className="k-groupe" aria-label={t("jetons.edr.carte_reglages_titre")}>
        <div className="card">
          <MessageErreur>{errChargement || t("jetons.edr.erreur_chargement")}</MessageErreur>
          <div className="k-rangee k-espace-haut">
            <Bouton onClick={chargerTout}>{t("jetons.edr.reessayer")}</Bouton>
          </div>
        </div>
      </section>
    );
  }

  const etatVue = etatImportEdr(reglagesServeur, etatApi);
  const sourcesMode = sourcesDuModeEdr(sources, etatVue.mode);
  const derniereLecture = derniereLectureSources(sourcesMode)
    || (etatVue.mode === "api" ? etatApi?.derniere_lecture_le || null : null);
  const anciennes = sourcesAnciennes(sourcesMode, reglagesServeur.seuil_alerte_heures);
  const listeDesynchronisee = Boolean(errRechargementSources);

  const rechargerSources = async () => {
    const [srcs, apiEtat] = await Promise.all([
      api.get("/edr/sources"),
      api.get("/edr/api/etat").catch(() => null),
    ]);
    setSources(Array.isArray(srcs) ? srcs : []);
    if (apiEtat) setEtatApi(apiEtat);
    setErrRechargementSources(null);
  };

  const reessayerRechargementSources = async () => {
    setRechargementOccupe(true);
    try {
      await rechargerSources();
    } catch (ex) {
      setErrRechargementSources(errorText(ex));
    } finally {
      setRechargementOccupe(false);
    }
  };

  const libelleMode = etatVue.mode === "api"
    ? t("jetons.edr.import_mode_api_court")
    : t("jetons.edr.import_mode_csv_court");

  return (
    <div className="k-cartes-parametres">
      <Feedback err={err} msg={msg} />

      <div className="k-pleine">
        <div className="k-encadre neutre k-encadre-liste k-edr-rappel">
          <p className="k-edr-rappel-intro">
            <strong>{t("jetons.edr.rappel_titre")}</strong> {t("jetons.edr.rappel_texte")}
          </p>
          <p className="k-edr-mention">
            <BadgeStatut ton="attention">{t("jetons.edr.mention_securite")}</BadgeStatut>
            <span className="k-aide">
              {derniereLecture
                ? t("jetons.edr.derniere_lecture_label", { date: formaterDateHeure(derniereLecture) })
                : t("jetons.edr.aucun_import_bandeau")}
            </span>
          </p>
        </div>

        {anciennes.length > 0 && (
          <p className="k-encadre attention k-espace-haut" role="status">
            {anciennes.length === 1
              ? t("jetons.edr.alerte_import_ancien", {
                nom: anciennes[0].nom,
                date: formaterDateHeure(anciennes[0].derniere_lecture_le),
                seuil: reglagesServeur.seuil_alerte_heures,
              })
              : t("jetons.edr.alerte_imports_anciens", {
                seuil: reglagesServeur.seuil_alerte_heures,
                liste: anciennes
                  .map((s) => t("jetons.edr.alerte_source_item", {
                    nom: s.nom,
                    date: formaterDateHeure(s.derniere_lecture_le),
                  }))
                  .join(", "),
              })}
          </p>
        )}

        {etatVue.avertissementDesactive ? (
          <div className="k-encadre attention k-espace-haut" role="status">
            <p className="k-edr-prop-p">
              <strong>{t("jetons.edr.import_desactivee_titre")}</strong>{" "}
              {t("jetons.edr.import_desactivee_texte", { jours: etatVue.conservationJours })}
            </p>
            <p className="k-edr-prop-p">
              <Link to={LIEN_SOURCE_EDR}>{t("jetons.edr.import_activer_lien")}</Link>
            </p>
          </div>
        ) : (
          <p className="k-rangee k-espace-haut">
            <span className="k-aide">{t("jetons.edr.import_mode_enregistre", { mode: libelleMode })}</span>
            <Link to={LIEN_SOURCE_EDR}>{t("jetons.edr.import_lien_reglages")}</Link>
          </p>
        )}
      </div>

      {etatVue.mode === "api" ? (
        <SynchroApiEdr
          reglagesServeur={reglagesServeur}
          etatApi={etatApi}
          onEtatApiChange={setEtatApi}
          onRechargerSources={rechargerSources}
          onErreurRechargementSources={setErrRechargementSources}
        />
      ) : (
        <ImportCsvEdr
          sources={sources}
          listeDesynchronisee={listeDesynchronisee}
          sourceDesactivee={etatVue.avertissementCsvDesactive}
          conservationJours={etatVue.conservationJours}
          onRechargerSources={rechargerSources}
          onErreurRechargementSources={setErrRechargementSources}
          setErr={setErr}
          setMsg={setMsg}
        />
      )}

      <TableSourcesEdr
        sources={sources}
        mode={etatVue.mode}
        etatApi={etatApi}
        errRechargementSources={errRechargementSources}
        rechargementOccupe={rechargementOccupe}
        onReessayerRechargement={reessayerRechargementSources}
        lienParametrage
      />
    </div>
  );
}
