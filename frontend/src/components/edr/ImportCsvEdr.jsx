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

import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { errorText, postForm } from "../../api.js";
import CarteParametre from "../parametres/CarteParametre.jsx";
import BadgeStatut from "../charte/BadgeStatut.jsx";
import Bouton from "../charte/Bouton.jsx";
import Champ from "../charte/Champ.jsx";
import {
  NOUVELLE_SOURCE,
  avecVerrouSynchrone,
  champsImportEdr,
  executerAvecRechargementSources,
  peutLancerApercuEdr,
  peutValiderImportEdr,
} from "../../edrSource.js";
import { t, tn } from "../../i18n.js";

function sourceParDefaut(listeSources) {
  const csv = (listeSources || []).filter((s) => s.mode === "csv");
  return csv.length === 1 ? String(csv[0].id) : NOUVELLE_SOURCE;
}

const LIEN_CHANGEMENTS_EDR = "/materiel?vue=changements-edr";

// Carte d'import CSV EDR (selection de source, apercu, avertissement de reduction et validation).
export default function ImportCsvEdr({
  sources,
  listeDesynchronisee = false,
  sourceDesactivee = false,
  conservationJours = 30,
  onRechargerSources,
  onErreurRechargementSources,
  setErr,
  setMsg,
}) {
  const verrouImportRef = useRef(false);
  const [fichier, setFichier] = useState(null);
  const [importCfg, setImportCfg] = useState(() => ({
    source: sourceParDefaut(sources),
    nom: "",
    confirmer: false,
  }));
  const [apercu, setApercu] = useState(null);
  const [errImport, setErrImport] = useState(null);
  const [importOccupe, setImportOccupe] = useState(false);

  useEffect(() => {
    setImportCfg((cur) => {
      if (cur.source !== NOUVELLE_SOURCE && !(sources || []).some((s) => String(s.id) === String(cur.source))) {
        return { ...cur, source: sourceParDefaut(sources), confirmer: false };
      }
      return cur;
    });
  }, [sources]);

  const envoyerImport = (chemin, file, cfg, attendu = null) => {
    const fd = new FormData();
    Object.entries(champsImportEdr(cfg, attendu)).forEach(([k, v]) => fd.append(k, v));
    fd.append("file", file);
    return postForm(chemin, fd);
  };

  const perimerApercu = () => setApercu((vu) => (vu ? { ...vu, empreinte: null } : null));

  const choisirFichier = (file) => {
    setFichier(file);
    setApercu(null);
    setErrImport(null);
    setImportCfg((cur) => ({ ...cur, confirmer: false }));
  };

  const lancerApercu = async () => {
    if (!peutLancerApercuEdr(fichier, { occupe: importOccupe, listeDesynchronisee })) return;
    await avecVerrouSynchrone(verrouImportRef, async () => {
      setErrImport(null);
      setErr?.(null);
      setMsg?.(null);
      setImportOccupe(true);
      try {
        const vu = await envoyerImport("/edr/import/apercu", fichier, { ...importCfg, confirmer: false });
        setApercu(vu);
        setImportCfg((cur) => ({
          ...cur,
          source: vu.source?.id ? String(vu.source.id) : NOUVELLE_SOURCE,
          nom: vu.source?.id ? "" : (cur.nom || vu.source?.nom || ""),
          confirmer: false,
        }));
      } catch (ex) {
        setErrImport(errorText(ex));
        setApercu(null);
      } finally {
        setImportOccupe(false);
      }
    });
  };

  const validerImport = async () => {
    if (!fichier || !apercu?.empreinte || importOccupe || listeDesynchronisee) return;
    await avecVerrouSynchrone(verrouImportRef, async () => {
      setErrImport(null);
      onErreurRechargementSources?.(null);
      setErr?.(null);
      setMsg?.(null);
      setImportOccupe(true);
      try {
        const { resultat: fait, erreurRechargement } = await executerAvecRechargementSources(
          () => envoyerImport("/edr/import", fichier, importCfg, apercu.empreinte),
          () => onRechargerSources?.(),
        );
        setApercu(null);
        setFichier(null);
        setImportCfg((cur) => ({
          source: fait.source?.id ? String(fait.source.id) : cur.source,
          nom: "",
          confirmer: false,
        }));
        setMsg?.(tn("jetons.edr.msg_import_ok", fait.compte.lues, { nom: fait.source.nom }));
        if (erreurRechargement) onErreurRechargementSources?.(errorText(erreurRechargement));
      } catch (ex) {
        setErrImport(errorText(ex));
        perimerApercu();
      } finally {
        setImportOccupe(false);
      }
    });
  };

  const sourcesCsv = (sources || []).filter((s) => s.mode === "csv");
  const c = apercu?.compte;
  const peutApercu = peutLancerApercuEdr(fichier, { occupe: importOccupe, listeDesynchronisee });
  const validePourEnvoi = peutValiderImportEdr(apercu, importCfg, { listeDesynchronisee });

  return (
    <CarteParametre
      titre={t("jetons.edr.carte_import_titre")}
      aide={t("jetons.edr.carte_import_aide")}
    >
      {sourceDesactivee && (
        <p className="k-aide">{t("jetons.edr.import_csv_note_desactivee", { jours: conservationJours })}</p>
      )}
      <p className="k-aide">{t("jetons.edr.colonnes_aide")}</p>
      <p className="k-aide">{t("jetons.edr.colonnes_ignorees_note")}</p>

      <div className="k-grille-form">
        <Champ
          libelle={t("jetons.edr.champ_source")}
          element="select"
          value={importCfg.source}
          disabled={importOccupe}
          onChange={(e) => {
            setImportCfg((cur) => ({ ...cur, source: e.target.value, nom: "", confirmer: false }));
            perimerApercu();
          }}
        >
          <option value={NOUVELLE_SOURCE}>{t("jetons.edr.nouvelle_source")}</option>
          {sourcesCsv.map((s) => (
            <option key={s.id} value={String(s.id)}>{s.nom}</option>
          ))}
        </Champ>
        {importCfg.source === NOUVELLE_SOURCE && (
          <Champ
            libelle={t("jetons.edr.champ_nom_source")}
            aide={t("jetons.edr.aide_nom_source")}
            maxLength={120}
            value={importCfg.nom}
            disabled={importOccupe}
            onChange={(e) => {
              setImportCfg((cur) => ({ ...cur, nom: e.target.value, confirmer: false }));
              perimerApercu();
            }}
          />
        )}
      </div>

      <div className="k-rangee">
        <label className={`k-btn k-btn-secondaire k-depot${importOccupe ? " k-depot-occupe" : ""}`}>
          <input
            type="file"
            className="visually-hidden"
            disabled={importOccupe}
            accept=".csv,text/csv"
            aria-label={t("jetons.edr.fichier_aria")}
            onChange={(e) => { choisirFichier(e.target.files[0] || null); e.target.value = ""; }}
          />
          {t("jetons.edr.choisir_fichier")}
        </label>
        <a href="/modele-source-edr.csv" download>{t("jetons.edr.telecharger_modele")}</a>
        {fichier && <span className="k-coupe">{fichier.name}</span>}
      </div>

      <div className="k-rangee">
        <Bouton onClick={lancerApercu} disabled={!peutApercu}>
          {t("jetons.edr.btn_apercu")}
        </Bouton>
        <Bouton variante="principal" onClick={validerImport} disabled={!validePourEnvoi || importOccupe}>
          {t("jetons.edr.btn_valider")}
        </Bouton>
      </div>

      {importOccupe && <p className="muted" role="status">{t("jetons.edr.import_en_cours")}</p>}
      {errImport && <p className="k-encadre danger" role="alert">{errImport}</p>}

      {apercu && c && (
        <div className="k-edr-apercu" role="region" aria-label={t("jetons.edr.apercu_titre")}>
          <h4>{t("jetons.edr.apercu_titre")}</h4>
          <div className="k-badges" role="status">
            <BadgeStatut ton="info">{tn("jetons.edr.nb_lues", c.lues)}</BadgeStatut>
            <BadgeStatut ton="ok">{tn("jetons.edr.nb_nouvelles", c.nouvelles)}</BadgeStatut>
            <BadgeStatut ton="neutre">{tn("jetons.edr.nb_maj", c.mises_a_jour)}</BadgeStatut>
            <BadgeStatut ton={c.disparues > 0 ? "attention" : "neutre"}>{tn("jetons.edr.nb_disparues", c.disparues)}</BadgeStatut>
            {c.reapparues > 0 && <BadgeStatut ton="ok">{tn("jetons.edr.nb_reapparues", c.reapparues)}</BadgeStatut>}
            <BadgeStatut ton="info">{tn("jetons.edr.nb_cves", c.cves)}</BadgeStatut>
            {c.cves_ignorees > 0 && <BadgeStatut ton="attention">{tn("jetons.edr.nb_cves_ignorees", c.cves_ignorees)}</BadgeStatut>}
            <BadgeStatut ton="neutre">{tn("jetons.edr.nb_logiciels", c.logiciels)}</BadgeStatut>
            {c.colonnes_ignorees > 0 && <BadgeStatut ton="neutre">{tn("jetons.edr.nb_colonnes_ignorees", c.colonnes_ignorees)}</BadgeStatut>}
            {c.sans_date > 0 && <BadgeStatut ton="attention">{tn("jetons.edr.nb_sans_date", c.sans_date)}</BadgeStatut>}
          </div>

          {apercu.alerte_reduction && (
            <p className="k-encadre attention k-espace-haut" role="alert">
              {apercu.alerte_reduction.code === "fichier_vide"
                ? tn("jetons.edr.alerte_reduction_vide", apercu.alerte_reduction.disparues, {
                  actives: apercu.alerte_reduction.actives,
                })
                : tn("jetons.edr.alerte_reduction_chute", apercu.alerte_reduction.disparues, {
                  actives: apercu.alerte_reduction.actives,
                })}
            </p>
          )}

          {apercu.confirmation_requise && (
            <label className="k-case k-encadre attention k-espace-haut">
              <input
                type="checkbox"
                checked={importCfg.confirmer}
                onChange={(e) => setImportCfg((cur) => ({ ...cur, confirmer: e.target.checked }))}
              />
              <span>{tn("jetons.edr.confirmer_disparitions", c.disparues)}</span>
            </label>
          )}

          {importCfg.source === NOUVELLE_SOURCE && !importCfg.nom.trim() && (
            <p className="k-aide k-espace-haut">{t("jetons.edr.nom_requis_pour_valider")}</p>
          )}
          {!apercu.empreinte && (
            <p className="k-aide k-espace-haut">{t("jetons.edr.apercu_a_relancer")}</p>
          )}
        </div>
      )}

      <p className="k-aide k-espace-haut">{t("jetons.edr.import_csv_non_annulable")}</p>
      <p className="k-espace-haut">
        <Link to={LIEN_CHANGEMENTS_EDR}>{t("jetons.edr.import_voir_changements")}</Link>
      </p>
    </CarteParametre>
  );
}
