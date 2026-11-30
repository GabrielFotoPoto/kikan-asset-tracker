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
import { Link } from "react-router-dom";
import { api, errorText } from "../api.js";
import { Feedback } from "../components/Notifications.jsx";
import { Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import CarteChiffre from "../components/charte/CarteChiffre.jsx";
import Champ from "../components/charte/Champ.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Segmente from "../components/charte/Segmente.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { formaterDate } from "../format.js";
import { HORIZONS, identifiantMateriel, situationEcheance } from "../parc.js";

const dansTroisMois = () => { const d = new Date(); d.setMonth(d.getMonth() + 3); return d.toISOString().slice(0, 10); };

// Renouvellements (informatique) : l'informatique decide quand renouveler ; l'echeance n'est qu'un repere. Elle peut renouveler
// avant ou apres, ou reporter (ou avancer) l'echeance, avec un motif facultatif, dans une feuille.
export default function Renouvellements() {
  const [data, setData] = useState(null);
  const [entites, setEntites] = useState([]);
  const [horizon, setHorizon] = useState(3);
  const [entiteId, setEntiteId] = useState("");
  const [report, setReport] = useState(null);   // { materiel, nouvelle, motif } : feuille de report ouverte
  const [errReport, setErrReport] = useState(null);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const titreListe = useRef(null);

  const charger = () => {
    const q = new URLSearchParams({ horizon_mois: String(horizon) });
    if (entiteId) q.set("entite_id", entiteId);
    return api.get(`/renouvellements?${q}`).then(setData).catch((e) => setErr(errorText(e)));
  };
  useEffect(() => { api.get("/entites").then(setEntites).catch(() => {}); }, []);
  useEffect(() => { setErr(null); charger(); }, [horizon, entiteId]);

  const ouvrirReport = (i) => { setErrReport(null); setReport({ materiel: i, nouvelle: dansTroisMois(), motif: "" }); };
  // nouvelle = null : aucun renouvellement prevu, l'echeance est supprimee.
  const reporter = async (nouvelle) => {
    setErrReport(null); setMsg(null);
    try {
      await api.post(`/renouvellements/${report.materiel.id}/reporter`, { nouvelle, motif: report.motif.trim() || null });
      setMsg(nouvelle ? `Échéance reportée au ${formaterDate(nouvelle)}.` : "Aucun renouvellement prévu : l'échéance est supprimée.");
      setReport(null);
      await charger();
      // Si la ligne sort de l'horizon, le bouton Reporter... qui reprenait le focus a disparu : le titre de la liste le reprend.
      requestAnimationFrame(() => { if (document.activeElement === document.body) titreListe.current?.focus(); });
    } catch (ex) { setErrReport(errorText(ex)); }
  };

  const colonnes = [
    {
      cle: "echeance", titre: "Échéance", rendu: (i) => {
        const s = situationEcheance(i);
        return (
          <>
            <span className="chiffres">{formaterDate(i.echeance)}</span>{" "}
            <BadgeStatut ton={s.ton}>{s.libelle}</BadgeStatut>
            {i.dernier_report && (
              <div className="muted">
                Échéance modifiée le {formaterDate(i.dernier_report.le)} ({formaterDate(i.dernier_report.ancienne, "aucune")} vers {formaterDate(i.dernier_report.nouvelle, "aucune")})
                {i.dernier_report.motif ? ` : ${i.dernier_report.motif}` : ""}
              </div>
            )}
          </>
        );
      },
    },
    { cle: "materiel", titre: "Matériel", rendu: (i) => <>{[i.type, i.marque, i.modele].filter(Boolean).join(" ")}<div className="k-id muted">{identifiantMateriel(i)}</div></> },
    { cle: "detenteur", titre: "Détenteur", rendu: (i) => (i.detenteur ? i.detenteur.nom : <BadgeStatut domaine="materiel" code="stock" />) },
    { cle: "entite", titre: "Entité", rendu: (i) => i.entite || "-" },
    {
      cle: "actions", titre: "Actions", classe: "k-actions", rendu: (i) => (
        <div className="k-rangee">
          {i.detenteur && <Link to={`/renouveler?asset=${i.id}`} className="k-btn k-btn-secondaire k-btn-petit">Renouveler</Link>}
          <Bouton petit onClick={() => ouvrirReport(i)}>Reporter…</Bouton>
        </div>
      ),
    },
  ];

  const t = data?.totaux;
  return (
    <div>
      <h1>Renouvellements</h1>
      <p className="k-intro">
        Vous décidez quand renouveler : l'échéance n'est qu'un repère. Renouvelez avant ou après, ou reportez l'échéance d'un matériel qui peut encore servir.
        Le renouvellement remet le nouveau matériel et récupère l'ancien en une seule opération, avec un seul document signé.
      </p>
      <Feedback err={err} msg={msg} />

      <section className="card k-filtres" aria-label="Filtres">
        <div className="k-champ">
          <span className="k-libelle">Horizon</span>
          <Segmente libelle="Horizon" options={HORIZONS} valeur={horizon} onChange={setHorizon} />
        </div>
        <Champ libelle="Filiale / entité (sous-entités incluses)" element="select" value={entiteId} onChange={(e) => setEntiteId(e.target.value)}>
          <option value="">Toutes</option>
          {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
        </Champ>
      </section>

      {t && (
        <ul className="k-chiffres" aria-label="Chiffres clés">
          <CarteChiffre valeur={t.en_retard} libelle="Échéances dépassées" alerte={t.en_retard > 0} aide={t.en_retard > 0 ? "En retard : à traiter" : undefined} />
          <CarteChiffre valeur={t.ce_mois} libelle="Ce mois-ci" />
          <CarteChiffre valeur={t.a_venir} libelle="À venir (dans l'horizon)" />
        </ul>
      )}

      <section className="card" aria-labelledby="titre-liste-renouvellements">
        <h2 id="titre-liste-renouvellements" ref={titreListe} tabIndex={-1}>Matériel à renouveler</h2>
        {!data ? <Loading label="Chargement des renouvellements" /> : (
          <Tableau legende="Matériel à renouveler, de l'échéance la plus ancienne à la plus lointaine" legendeMasquee colonnes={colonnes} lignes={data.items}
                   vide="Aucun matériel à renouveler sur cet horizon." empilable />
        )}
      </section>

      <Feuille ouverte={!!report} onFermer={() => setReport(null)}
               titre={report ? `Reporter l'échéance de ${identifiantMateriel(report.materiel)}` : ""}>
        {report && (
          <form className="k-formulaire" onSubmit={(e) => { e.preventDefault(); reporter(report.nouvelle); }}>
            <p className="muted">
              {[report.materiel.type, report.materiel.marque, report.materiel.modele].filter(Boolean).join(" ")}, échéance actuelle
              le {formaterDate(report.materiel.echeance)}.
            </p>
            <Champ libelle="Nouvelle échéance" type="date" required value={report.nouvelle} min={data?.date}
                   onChange={(e) => setReport({ ...report, nouvelle: e.target.value })} />
            <Champ libelle="Motif (facultatif)" value={report.motif} maxLength={200} placeholder="ex. matériel encore en bon état"
                   onChange={(e) => setReport({ ...report, motif: e.target.value })} />
            {errReport && <p className="k-msg-erreur" role="alert">{`! ${errReport}`}</p>}
            <div className="k-rangee fin">
              <Bouton onClick={() => setReport(null)}>Annuler</Bouton>
              <Bouton onClick={() => reporter(null)}>Aucun renouvellement prévu</Bouton>
              <Bouton variante="principal" type="submit" disabled={!report.nouvelle} raccourci="Ctrl Entrée">Enregistrer</Bouton>
            </div>
          </form>
        )}
      </Feuille>
    </div>
  );
}
