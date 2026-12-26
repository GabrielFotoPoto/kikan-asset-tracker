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

import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, errorText } from "../api.js";
import { Feedback } from "../components/Notifications.jsx";
import { Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import CarteChiffre from "../components/charte/CarteChiffre.jsx";
import Champ from "../components/charte/Champ.jsx";
import Pagination from "../components/Pagination.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Segmente from "../components/charte/Segmente.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { formaterDate } from "../format.js";
import { t } from "../i18n.js";
import { dansTroisMois, horizonsRenouvellement, identifiantMateriel, situationEcheance } from "../parc.js";
import { paginer } from "../tableau.js";
import { useTableau } from "../useTableau.js";

// Renouvellements (informatique) : l'informatique decide quand renouveler ; l'echeance n'est qu'un repere. Elle peut renouveler
// avant ou apres, ou reporter (ou avancer) l'echeance, avec un motif facultatif, dans une feuille.
export default function Renouvellements() {
  const [data, setData] = useState(null);
  const [entites, setEntites] = useState([]);
  const [horizon, setHorizon] = useState(null);
  const [entiteId, setEntiteId] = useState("");
  const [report, setReport] = useState(null);   // { materiel, nouvelle, motif } : feuille de report ouverte
  const [errReport, setErrReport] = useState(null);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const titreListe = useRef(null);
  const [params, setParams] = useSearchParams();
  const { taille, page, changerTaille, changerPage } = useTableau(params, setParams, []);
  const pag = paginer(data?.items || [], page, taille);

  const charger = () => {
    const q = new URLSearchParams();
    if (horizon !== null) q.set("horizon_mois", String(horizon));
    if (entiteId) q.set("entite_id", entiteId);
    return api.get(`/renouvellements?${q}`).then((d) => {
      setData(d);
      if (horizon === null) setHorizon(d.horizon_mois);
    }).catch((e) => setErr(errorText(e)));
  };
  useEffect(() => { api.get("/entites").then(setEntites).catch(() => {}); }, []);
  useEffect(() => { setErr(null); charger(); }, [horizon, entiteId]);

  const ouvrirReport = (i) => { setErrReport(null); setReport({ materiel: i, nouvelle: dansTroisMois(), motif: "" }); };
  // nouvelle = null : aucun renouvellement prevu, l'echeance est supprimee.
  const reporter = async (nouvelle) => {
    setErrReport(null); setMsg(null);
    try {
      await api.post(`/renouvellements/${report.materiel.id}/reporter`, { nouvelle, motif: report.motif.trim() || null });
      setMsg(nouvelle
        ? t("materiel.renouvellements.msg_reportee", { date: formaterDate(nouvelle) })
        : t("materiel.renouvellements.msg_supprimee"));
      setReport(null);
      await charger();
      // Si la ligne sort de l'horizon, le bouton Reporter... qui reprenait le focus a disparu : le titre de la liste le reprend.
      requestAnimationFrame(() => { if (document.activeElement === document.body) titreListe.current?.focus(); });
    } catch (ex) { setErrReport(errorText(ex)); }
  };

  const aucuneDate = t("materiel.renouvellements.date_aucune");
  const colonnes = [
    {
      cle: "echeance", titre: t("materiel.renouvellements.col_echeance"), rendu: (i) => {
        const s = situationEcheance(i);
        return (
          <>
            <span className="chiffres">{formaterDate(i.echeance)}</span>{" "}
            <BadgeStatut ton={s.ton}>{s.libelle}</BadgeStatut>
            {i.dernier_report && (
              <div className="muted">
                {t("materiel.renouvellements.dernier_report", {
                  le: formaterDate(i.dernier_report.le),
                  ancienne: formaterDate(i.dernier_report.ancienne, aucuneDate),
                  nouvelle: formaterDate(i.dernier_report.nouvelle, aucuneDate),
                })}
                {i.dernier_report.motif ? ` : ${i.dernier_report.motif}` : ""}
              </div>
            )}
          </>
        );
      },
    },
    { cle: "materiel", titre: t("materiel.renouvellements.col_materiel"), rendu: (i) => <>{[i.type, i.marque, i.modele].filter(Boolean).join(" ")}<div className="k-id muted">{identifiantMateriel(i)}</div></> },
    { cle: "detenteur", titre: t("materiel.renouvellements.col_detenteur"), rendu: (i) => (i.detenteur ? i.detenteur.nom : <BadgeStatut domaine="materiel" code="stock" />) },
    { cle: "entite", titre: t("materiel.renouvellements.col_entite"), rendu: (i) => i.entite || "-" },
    {
      cle: "actions", titre: t("materiel.renouvellements.col_actions"), classe: "k-actions", rendu: (i) => (
        <div className="k-rangee">
          {i.detenteur && <Link to={`/renouveler?asset=${i.id}`} className="k-btn k-btn-secondaire k-btn-petit">{t("materiel.renouvellements.renouveler")}</Link>}
          <Bouton petit onClick={() => ouvrirReport(i)}>{t("materiel.renouvellements.reporter")}</Bouton>
        </div>
      ),
    },
  ];

  const totaux = data?.totaux;
  return (
    <div>
      <h1>{t("materiel.renouvellements.titre")}</h1>
      <p className="k-intro">{t("materiel.renouvellements.intro")}</p>
      <Feedback err={err} msg={msg} />

      <section className="card k-filtres" aria-label={t("materiel.renouvellements.filtres_aria")}>
        <div className="k-champ">
          <span className="k-libelle">{t("materiel.renouvellements.horizon")}</span>
          <Segmente libelle={t("materiel.renouvellements.horizon")}
            options={horizonsRenouvellement(data ? { defaut: data.horizon_defaut_mois, max: data.horizon_max_mois } : undefined)}
            valeur={horizon} onChange={(v) => { setHorizon(v); changerPage(1); }} />
          {data && <p className="k-aide">{t("materiel.renouvellements.horizon_aide", { defaut: data.horizon_defaut_mois, max: data.horizon_max_mois })}</p>}
        </div>
        <Champ libelle={t("materiel.renouvellements.entite")} element="select" value={entiteId} onChange={(e) => { setEntiteId(e.target.value); changerPage(1); }}>
          <option value="">{t("materiel.liste.toutes")}</option>
          {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
        </Champ>
      </section>

      {totaux && (
        <ul className="k-chiffres" aria-label={t("materiel.renouvellements.chiffres_aria")}>
          <CarteChiffre valeur={totaux.en_retard} libelle={t("materiel.renouvellements.depassees")} alerte={totaux.en_retard > 0} aide={totaux.en_retard > 0 ? t("materiel.renouvellements.en_retard_aide") : undefined} />
          <CarteChiffre valeur={totaux.ce_mois} libelle={t("materiel.renouvellements.ce_mois")} />
          <CarteChiffre valeur={totaux.a_venir} libelle={t("materiel.renouvellements.a_venir")} />
        </ul>
      )}

      <section className="card" aria-labelledby="titre-liste-renouvellements">
        <h2 id="titre-liste-renouvellements" ref={titreListe} tabIndex={-1}>{t("materiel.renouvellements.section")}</h2>
        {!data ? <Loading label={t("materiel.renouvellements.chargement")} /> : (
          <>
            <Tableau legende={t("materiel.renouvellements.legende")} legendeMasquee colonnes={colonnes} lignes={pag.tranche}
                     vide={t("materiel.renouvellements.vide")} empilable />
            <Pagination pag={pag} taille={taille} objet={t("materiel.pagination.materiel.one")}
                        objetPluriel={t("materiel.pagination.materiel.other")} onTaille={changerTaille} onPage={changerPage} />
          </>
        )}
      </section>

      <Feuille ouverte={!!report} onFermer={() => setReport(null)}
               titre={report ? t("materiel.renouvellements.feuille_titre", { identifiant: identifiantMateriel(report.materiel) }) : ""}>
        {report && (
          <form className="k-formulaire" onSubmit={(e) => { e.preventDefault(); reporter(report.nouvelle); }}>
            <p className="muted">
              {t("materiel.renouvellements.echeance_actuelle", {
                materiel: [report.materiel.type, report.materiel.marque, report.materiel.modele].filter(Boolean).join(" "),
                date: formaterDate(report.materiel.echeance),
              })}
            </p>
            <Champ libelle={t("materiel.renouvellements.nouvelle_echeance")} type="date" required value={report.nouvelle} min={data?.date}
                   onChange={(e) => setReport({ ...report, nouvelle: e.target.value })} />
            {data && <p className="k-aide">{t("materiel.renouvellements.echeance_max_aide", { mois: data.echeance_max_mois })}</p>}
            <Champ libelle={t("materiel.renouvellements.motif")} value={report.motif} maxLength={200} placeholder={t("materiel.renouvellements.motif_placeholder")}
                   onChange={(e) => setReport({ ...report, motif: e.target.value })} />
            {errReport && <p className="k-msg-erreur" role="alert">{`! ${errReport}`}</p>}
            <div className="k-rangee fin">
              <Bouton onClick={() => setReport(null)}>{t("commun.annuler")}</Bouton>
              <Bouton onClick={() => reporter(null)}>{t("materiel.renouvellements.aucun_prevu")}</Bouton>
              <Bouton variante="principal" type="submit" disabled={!report.nouvelle} raccourci="Ctrl Entrée">{t("commun.enregistrer")}</Bouton>
            </div>
          </form>
        )}
      </Feuille>
    </div>
  );
}
