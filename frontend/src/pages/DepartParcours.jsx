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
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, errorText } from "../api.js";
import { useAuth } from "../auth.jsx";
import { EncartProchaineAction, EtapesParcours, JournalParcours, PastilleParcours } from "../components/EtapesParcours.jsx";
import { ErrorState, Loading } from "../components/State.jsx";
import { formaterDate } from "../format.js";
import { MOTIFS_NON_RESTITUTION, formaterQuand, libelleMotif } from "../parcours.js";

// Parcours de depart d'un salarie (SPEC.md 6.3bis) : parcours calcule par GET /parcours/depart/{id}.
// Voie d'exception : constat de non-restitution (informatique) et cloture sans materiel (RH/informatique).
const ACTIONS_DEPART = {
  depart: "Déclarer le départ",
  restitution: "Restituer et signer",
  sorti: "Clôturer le départ",
};

export default function DepartParcours() {
  const { id } = useParams();
  const { user } = useAuth();
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [err, setErr] = useState(null);

  // Etat du constat de non-restitution (informatique)
  const [constatOpen, setConstatOpen] = useState(false);
  const [selAssets, setSelAssets] = useState(new Set());
  const [motif, setMotif] = useState("perte");
  const [confirmeConstat, setConfirmeConstat] = useState(false);
  const [busyConstat, setBusyConstat] = useState(false);
  const [errConstat, setErrConstat] = useState(null);
  const constatRef = useRef(null);
  const btnConstatRef = useRef(null);
  const origineConstatRef = useRef(null);

  // Etat de la cloture sans materiel (RH ou informatique)
  const [clotureOpen, setClotureOpen] = useState(false);
  const [busyCloture, setBusyCloture] = useState(false);
  const [errCloture, setErrCloture] = useState(null);
  const clotureRef = useRef(null);
  const origineClotureRef = useRef(null);

  const load = () => {
    setErr(null);
    api.get(`/parcours/depart/${id}`).then(setData).catch((e) => setErr(errorText(e)));
  };
  useEffect(() => { setData(null); load(); }, [id]);

  useEffect(() => {
    if (constatOpen && constatRef.current) {
      constatRef.current.focus();
    } else if (!constatOpen && origineConstatRef.current) {
      const cible = btnConstatRef.current || origineConstatRef.current;
      origineConstatRef.current = null;
      if (cible && typeof cible.focus === "function") {
        cible.focus();
      }
    }
  }, [constatOpen]);

  useEffect(() => {
    if (clotureOpen && clotureRef.current) {
      clotureRef.current.focus();
    } else if (!clotureOpen && origineClotureRef.current) {
      const cible = origineClotureRef.current;
      origineClotureRef.current = null;
      if (typeof cible.focus === "function") {
        cible.focus();
      }
    }
  }, [clotureOpen]);

  if (err) return <div><h1>Parcours de départ</h1><ErrorState message={err} onRetry={load} /></div>;
  if (!data) return <div><h1>Parcours de départ</h1><Loading label="Chargement du parcours" /></div>;

  const s = data.salarie;
  const mats = data.materiel_a_recuperer || [];
  const nr = data.materiels_non_restitues || [];
  const estEnDepart = s.statut === "en_depart";
  const peutConstater = user.role === "informatique" && estEnDepart && mats.length > 0;

  const ouvrirConstat = () => {
    origineConstatRef.current = document.activeElement;
    setSelAssets(new Set());
    setMotif("perte");
    setConfirmeConstat(false);
    setErrConstat(null);
    setConstatOpen(true);
  };

  const fermerConstat = () => {
    setConstatOpen(false);
  };

  const ouvrirCloture = () => {
    origineClotureRef.current = document.activeElement;
    setErrCloture(null);
    setClotureOpen(true);
  };

  const fermerCloture = () => {
    setClotureOpen(false);
  };

  const toggleAsset = (aid) => {
    const next = new Set(selAssets);
    if (next.has(aid)) next.delete(aid);
    else next.add(aid);
    setSelAssets(next);
  };

  const validerConstat = async (e) => {
    e.preventDefault();
    if (selAssets.size === 0 || !confirmeConstat) return;
    setBusyConstat(true);
    setErrConstat(null);
    try {
      await api.post("/lifecycle/non-restitue", {
        user_id: Number(id),
        asset_ids: Array.from(selAssets),
        motif,
      });
      setConstatOpen(false);
      load();
    } catch (ex) {
      setErrConstat(errorText(ex));
    } finally {
      setBusyConstat(false);
    }
  };

  const validerCloture = async () => {
    setBusyCloture(true);
    setErrCloture(null);
    try {
      await api.post(`/lifecycle/depart/${id}/cloturer`);
      setClotureOpen(false);
      load();
    } catch (ex) {
      setErrCloture(errorText(ex));
    } finally {
      setBusyCloture(false);
    }
  };

  return (
    <div>
      <div className="row entete-parcours">
        <div>
          <h1 className="mb4">Départ de {s.prenom} {s.nom}</h1>
          <p className="muted m0">
            {[s.service, s.date_sortie ? `sortie prévue le ${formaterDate(s.date_sortie)}` : "aucune date de sortie déclarée", `statut ${s.statut}`].filter(Boolean).join(" - ")}
          </p>
        </div>
        <PastilleParcours etapes={data.etapes} etapeCourante={data.etape_courante} reserves={data.reserves} action={data.prochaine_action} />
      </div>

      <EtapesParcours etapes={data.etapes} etapeCourante={data.etape_courante} />

      {clotureOpen && (
        <section
          className="card panneau-confirmation"
          aria-labelledby="titre-cloture"
          tabIndex={-1}
          ref={clotureRef}
          onKeyDown={(e) => {
            if (e.key === "Escape" && !busyCloture) fermerCloture();
          }}
        >
          <h2 id="titre-cloture">Clôturer le départ de {s.prenom} {s.nom} ?</h2>
          <p className="muted constat-bloc">
            Ce salarié ne détient plus aucun matériel. La clôture passera définitivement son statut à Sorti.
          </p>
          {errCloture && <p className="err constat-bloc" role="alert">{errCloture}</p>}
          <div className="row">
            <button type="button" onClick={validerCloture} disabled={busyCloture} aria-busy={busyCloture}>
              {busyCloture ? "Clôture en cours..." : "Confirmer la clôture"}
            </button>
            <button type="button" className="ghost" onClick={fermerCloture} disabled={busyCloture}>
              Annuler
            </button>
          </div>
        </section>
      )}

      {constatOpen && (
        <section
          className="card panneau-constat"
          aria-labelledby="titre-constat"
          tabIndex={-1}
          ref={constatRef}
          onKeyDown={(e) => {
            if (e.key === "Escape" && !busyConstat) fermerConstat();
          }}
        >
          <h2 id="titre-constat">Constat de non-restitution (informatique seule)</h2>
          <p className="muted constat-bloc">
            Action exceptionnelle constatée pour un salarié parti avec du matériel qui ne sera pas récupéré. L'actif passe au statut non restitué et sort des renouvellements.
          </p>

          <form onSubmit={validerConstat}>
            <div className="constat-bloc">
              <strong>Sélectionner les matériels non restitués :</strong>
              <div className="constat-actifs">
                {mats.map((a) => (
                  <label key={a.id} className="constat-choix">
                    <input
                      type="checkbox"
                      checked={selAssets.has(a.id)}
                      onChange={() => toggleAsset(a.id)}
                    />
                    <span>
                      <strong>{a.type}</strong> {[a.marque, a.modele].filter(Boolean).join(" ")}
                      {a.numero_serie ? <span className="muted">{` - S/N ${a.numero_serie}`}</span> : null}
                      {a.identifiant_interne ? <span className="badge">{a.identifiant_interne}</span> : null}
                    </span>
                  </label>
                ))}
              </div>
            </div>

            <div className="constat-bloc">
              <label htmlFor="motif-select">
                <strong>Motif de non-restitution (obligatoire) :</strong>
              </label>
              <select
                id="motif-select"
                className="constat-motif"
                value={motif}
                onChange={(e) => setMotif(e.target.value)}
              >
                {MOTIFS_NON_RESTITUTION.map((m) => (
                  <option key={m.code} value={m.code}>{m.label}</option>
                ))}
              </select>
            </div>

            <div className="warn constat-bloc">
              <p className="m0">
                <strong>Récapitulatif :</strong> {selAssets.size} matériel(s) sélectionné(s).
                {selAssets.size === 0
                  ? " Cochez au moins un matériel à constater non restitué."
                  : selAssets.size === mats.length
                  ? " Tous les matériels étant traités, le salarié passera automatiquement au statut Sorti avec réserve."
                  : " Il restera du matériel affecté à ce salarié."}
              </p>
            </div>

            <label className="constat-consent">
              <input
                type="checkbox"
                id="confirme-constat"
                checked={confirmeConstat}
                onChange={(e) => setConfirmeConstat(e.target.checked)}
              />
              <span>
                Je confirme le constat d'impossibilité de restitution pour ce(s) matériel(s). Cette action est irréversible et consignée au journal d'audit.
              </span>
            </label>

            {errConstat && <p className="err constat-bloc" role="alert">{errConstat}</p>}

            <div className="row">
              <button type="submit" disabled={selAssets.size === 0 || !confirmeConstat || busyConstat} aria-busy={busyConstat}>
                {busyConstat ? "Enregistrement en cours..." : "Valider le constat"}
              </button>
              <button type="button" className="ghost" onClick={fermerConstat} disabled={busyConstat}>
                Annuler
              </button>
            </div>
          </form>
        </section>
      )}

      <div className="deux-colonnes">
        <div className="card">
          <div className="row entete-carte">
            <h2 className="m0">Matériel à récupérer ({mats.length})</h2>
            {peutConstater && !constatOpen && (
              <button type="button" className="ghost btn-petit" ref={btnConstatRef} onClick={ouvrirConstat}>
                Constater une non-restitution...
              </button>
            )}
          </div>

          {mats.length === 0 ? (
            <p className="muted mt8">Aucun matériel actuellement détenu par ce salarié.</p>
          ) : (
            <ul className="liste-simple mt8">
              {mats.map((a) => (
                <li key={a.id}>
                  <span>
                    <strong>{a.type}</strong> {[a.marque, a.modele].filter(Boolean).join(" ")}
                    {a.numero_serie ? <span className="muted">{` - S/N ${a.numero_serie}`}</span> : null}
                  </span>
                  {a.identifiant_interne ? <span className="badge">{a.identifiant_interne}</span> : null}
                </li>
              ))}
            </ul>
          )}

          {user.role === "informatique" && nr.length > 0 && (
            <div className="bloc-non-restitues">
              <h3>Matériel(s) non restitué(s) ({nr.length})</h3>
              <ul className="liste-simple">
                {nr.map((a) => (
                  <li key={a.id}>
                    <span>
                      <strong>{a.type}</strong> {[a.marque, a.modele].filter(Boolean).join(" ")}
                      {a.numero_serie ? <span className="muted">{` - S/N ${a.numero_serie}`}</span> : null}
                      <span className="muted">{` - Motif : ${libelleMotif(a.motif)}`}</span>
                      {a.constate_le ? <span className="muted">{` (${formaterQuand(a.constate_le)})`}</span> : null}
                    </span>
                    <span className="badge warn">non restitué</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <p className="muted mt12 m0">
            {data.acces_restants > 0 ? (
              <>
                <strong>{data.acces_restants} accès applicatif(s) actif(s)</strong> à retirer (étape informative) -{" "}
                <Link to="/acces">ouvrir Accès applicatifs</Link>.
              </>
            ) : (
              "Aucun accès applicatif actif."
            )}
          </p>
        </div>
        <JournalParcours journal={data.journal} />
      </div>

      <EncartProchaineAction
        action={data.prochaine_action}
        role={user.role}
        libellesBouton={ACTIONS_DEPART}
        onNaviguer={navigate}
        onAction={(actId) => {
          if (actId === "cloturer_depart") {
            ouvrirCloture();
          }
        }}
        reserves={data.reserves}
        texteTermine="matériel restitué et salarié sorti."
      />
    </div>
  );
}
