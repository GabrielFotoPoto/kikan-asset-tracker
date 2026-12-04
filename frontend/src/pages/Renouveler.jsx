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
import { api, champErreur, downloadFile, errorText } from "../api.js";
import PolicyViewer from "../components/PolicyViewer.jsx";
import SelectionMateriel from "../components/SelectionMateriel.jsx";
import SignaturePad from "../components/SignaturePad.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { useFocusErreur } from "../components/State.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { compter, formaterDate } from "../format.js";
import { identifiantMateriel } from "../parc.js";

const DEVENIRS = { rendu: "Rendu (à traiter ensuite)", stock: "Retour en stock", reforme: "À réformer" };

const COLONNES_MATERIEL = [
  { cle: "type", titre: "Type", rendu: (a) => a.type || "-" },
  { cle: "marque", titre: "Marque", rendu: (a) => a.marque || "-" },
  { cle: "modele", titre: "Modèle", rendu: (a) => a.modele || "-" },
  { cle: "numero_serie", titre: "N° de série", rendu: (a) => (a.numero_serie ? <span className="k-id">{a.numero_serie}</span> : "-") },
  { cle: "identifiant_interne", titre: "Id interne", rendu: (a) => (a.identifiant_interne ? <span className="k-id">{a.identifiant_interne}</span> : "-") },
];

function Materiel({ a }) {
  return <>{[a.type, a.marque, a.modele].filter(Boolean).join(" ") || "-"} <span className="k-id muted">{identifiantMateriel(a)}</span></>;
}

// Renouvellement du materiel d'un salarie en poste : le nouveau materiel est remis et l'ancien restitue en une seule operation,
// avec un seul document signe sur la tablette. Reserve a l'informatique ; la date d'echeance n'est qu'un repere.
export default function Renouveler() {
  const [params] = useSearchParams();
  const pad = useRef(null);
  const [users, setUsers] = useState([]);
  const [stock, setStock] = useState([]);
  const [userId, setUserId] = useState(params.get("user") || "");
  const [recap, setRecap] = useState(null);
  const [anciens, setAnciens] = useState({});     // { idActif: devenir }
  const [nouveaux, setNouveaux] = useState([]);   // ids a remettre
  const [charte, setCharte] = useState(false);
  const [besoinIds, setBesoinIds] = useState([]);
  const [note, setNote] = useState("");
  const [etape, setEtape] = useState("preparer");
  const [consent, setConsent] = useState(false);
  const [vide, setVide] = useState(true);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);
  const [err, setErr] = useState(null);
  const [errEnvoi, setErrEnvoi] = useState(null);   // erreur de soumission seule : seule elle declenche le focus
  const [champErr, setChampErr] = useState(null);
  useFocusErreur(errEnvoi, champErr);

  useEffect(() => {
    api.get("/users").then((u) => setUsers(u.filter((x) => x.statut === "actif"))).catch((e) => setErr(errorText(e)));
    api.get("/assets?statut=stock").then(setStock).catch((e) => setErr(errorText(e)));
    const asset = params.get("asset");
    if (asset && !params.get("user")) {
      api.get(`/assignments/detenteur/${asset}`).then((d) => { setUserId(String(d.user_id)); setAnciens({ [Number(asset)]: "rendu" }); })
        .catch((e) => setErr(errorText(e)));
    } else if (asset) {
      setAnciens({ [Number(asset)]: "rendu" });
    }
  }, []);

  const chargerRecap = () => {
    if (!userId) { setRecap(null); return Promise.resolve(); }
    return api.get(`/assignments/echange/recap?user_id=${userId}`).then((r) => {
      setRecap(r);
      setBesoinIds(r.besoins.map((b) => b.id));
      setAnciens((cur) => Object.fromEntries(Object.entries(cur).filter(([id]) => r.detenus.some((d) => d.id === Number(id)))));
    }).catch((e) => { setRecap(null); setErr(errorText(e)); });
  };
  useEffect(() => { setErr(null); setErrEnvoi(null); setChampErr(null); setEtape("preparer"); chargerRecap(); }, [userId]);

  const basculerAncien = (id) => setAnciens((cur) => {
    if (id in cur) { const { [id]: _retire, ...reste } = cur; return reste; }
    return { ...cur, [id]: "rendu" };
  });
  const basculerNouveau = (id) => setNouveaux((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]));
  const basculerBesoin = (id) => setBesoinIds((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));
  const prets = Object.keys(anciens).length > 0 && nouveaux.length > 0;

  const valider = async () => {
    setErr(null); setErrEnvoi(null); setChampErr(null);
    setBusy(true);
    try {
      if (recap.signature_obligatoire && vide) throw new Error("Veuillez signer dans le cadre.");
      const res = await api.post("/assignments/echange", {
        user_id: Number(userId),
        nouveaux_ids: nouveaux,
        anciens: Object.entries(anciens).map(([id, destination]) => ({ asset_id: Number(id), destination })),
        joindre_charte: charte && !!recap.charte,
        policy_id: charte && recap.charte ? recap.charte.id : null,
        besoin_ids: besoinIds,
        note: note.trim() || null,
        consent,
        signature_image: !vide ? pad.current.toDataURL() : null,
        strokes: pad.current.stats().strokes,
        duration_ms: pad.current.stats().durationMs,
        ...(recap.acces_remise ? { acces_empreinte: recap.acces_remise.empreinte } : {}),
      });
      setDone({ assignmentId: res.assignment_id, methode: res.methode });
    } catch (ex) {
      const m = errorText(ex);
      setErr(m); setErrEnvoi(m);
      setChampErr(champErreur(ex));
      if (/ont change/.test(m)) chargerRecap();   // acces modifies pendant l'affichage : on recharge
    } finally {
      setBusy(false);
    }
  };

  if (done) {
    return (
      <div>
        <h1>Renouvellement du matériel</h1>
        <section className="card" aria-labelledby="titre-echange-signe">
          <h2 id="titre-echange-signe">Échange signé et scellé</h2>
          <p className="muted">
            Signature enregistrée pour {recap.salarie.prenom} {recap.salarie.nom}
            {done.methode === "confirmation" ? " (simple confirmation, sans signature manuscrite)." : "."} Le nouveau matériel est affecté, l'ancien est rendu comme indiqué.
          </p>
          <div className="k-rangee">
            <Bouton variante="principal" onClick={() => downloadFile(`/assignments/${done.assignmentId}/document?type=echange`, `echange_${done.assignmentId}.pdf`)}>Télécharger le PDF scellé</Bouton>
            <Link to="/materiel" className="k-btn k-btn-secondaire">Retour au matériel</Link>
          </div>
        </section>
      </div>
    );
  }

  const choisis = recap ? recap.detenus.filter((d) => d.id in anciens) : [];
  const remis = stock.filter((a) => nouveaux.includes(a.id));
  const s = recap?.salarie;

  return (
    <div>
      <h1>Renouveler le matériel d'un salarié</h1>
      <p className="k-intro">
        Le nouveau matériel est remis et l'ancien restitué en une seule opération, avec un seul document signé. L'échéance de renouvellement n'est
        qu'un repère : vous renouvelez quand vous le décidez, avant comme après.
      </p>
      <Feedback err={err} />

      <section className="card" aria-label="Salarié">
        <Champ libelle="Salarié en poste" element="select" className="k-champ-moyen" value={userId}
               onChange={(e) => { setUserId(e.target.value); setAnciens({}); setNouveaux([]); }}>
          <option value="">-</option>
          {users.map((u) => <option key={u.id} value={u.id}>{u.prenom} {u.nom}{u.matricule ? ` (${u.matricule})` : ""}</option>)}
        </Champ>
      </section>

      {recap && etape === "preparer" && (
        <>
          <div className="k-deux-colonnes">
            <section className="card" aria-labelledby="titre-a-recuperer">
              <h2 id="titre-a-recuperer">Matériel à récupérer</h2>
              {recap.detenus.length === 0 && <p className="muted">Ce salarié ne détient aucun matériel.</p>}
              <ul className="k-liste-cases">
                {recap.detenus.map((a) => (
                  <li key={a.id}>
                    <label className="k-case">
                      <input type="checkbox" checked={a.id in anciens} onChange={() => basculerAncien(a.id)} />
                      <span><Materiel a={a} />{a.echeance_renouvellement && <span className="muted"> - échéance le {formaterDate(a.echeance_renouvellement)}</span>}</span>
                    </label>
                    {a.id in anciens && (
                      <select className="k-saisie k-retrait" aria-label={`Devenir : ${a.type || ""} ${identifiantMateriel(a)}`} value={anciens[a.id]}
                              onChange={(e) => setAnciens({ ...anciens, [a.id]: e.target.value })}>
                        {Object.entries(DEVENIRS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                      </select>
                    )}
                  </li>
                ))}
              </ul>
            </section>

            <section className="card" aria-labelledby="titre-a-remettre">
              <h2 id="titre-a-remettre">Nouveau matériel à remettre</h2>
              <SelectionMateriel items={stock} choisis={nouveaux} onBasculer={basculerNouveau} onVider={() => setNouveaux([])} />
            </section>
          </div>

          <section className="card k-pile" aria-label="Besoins, charte et motif">
            {recap.besoins.length > 0 && (
              <fieldset className="k-groupe-cases">
                <legend>Besoins ouverts de ce salarié</legend>
                <p className="k-aide">Les cases cochées seront soldées par cet échange.</p>
                {recap.besoins.map((b) => (
                  <label key={b.id} className="k-case">
                    <input type="checkbox" checked={besoinIds.includes(b.id)} onChange={() => basculerBesoin(b.id)} />
                    {b.quantite} x {b.type}{b.gamme ? ` - gamme ${b.gamme}` : ""}{b.commentaire ? ` (${b.commentaire})` : ""}
                  </label>
                ))}
              </fieldset>
            )}
            {recap.charte ? (
              <label className="k-case">
                <input type="checkbox" checked={charte} onChange={(e) => setCharte(e.target.checked)} />
                Joindre la charte informatique ({recap.charte.titre}, version {recap.charte.version}) : utile si elle a changé depuis la remise précédente
              </label>
            ) : <p className="muted">Aucune charte ne s'applique à ce salarié.</p>}
            <Champ libelle="Motif du renouvellement (facultatif)" value={note} maxLength={500}
                   placeholder="ex. fin de garantie, besoin modifié, matériel défaillant" onChange={(e) => setNote(e.target.value)} />
            <div className="k-rangee">
              <Bouton variante="principal" disabled={!prets} onClick={() => { setErr(null); setConsent(false); setEtape("signer"); }}>Continuer vers la signature</Bouton>
              {!prets && <span className="muted">Choisissez au moins un matériel à récupérer et un matériel à remettre.</span>}
            </div>
          </section>
        </>
      )}

      {recap && etape === "signer" && (
        <>
          <section className="card" aria-labelledby="titre-salarie">
            <h2 id="titre-salarie">{s.prenom} {s.nom}</h2>
            <p className="muted">{[s.matricule && `Matricule ${s.matricule}`, s.entite, s.service].filter(Boolean).join(" - ")}</p>
            <Tableau legende="Matériel remis" colonnes={COLONNES_MATERIEL} lignes={remis} empilable />
            <Tableau legende="Matériel restitué" colonnes={COLONNES_MATERIEL} lignes={choisis} empilable />
          </section>
          {recap.acces_remise && (
            <section className="card" aria-labelledby="titre-acces-remise">
              <h2 id="titre-acces-remise">Accès applicatifs accordés</h2>
              <Tableau legende="Accès applicatifs reproduits dans le document signé" lignes={recap.acces_remise.liste} cleLigne={(a) => `${a.application}-${a.niveau || ""}`}
                       colonnes={[{ cle: "application", titre: "Application" }, { cle: "niveau", titre: "Niveau / précision", rendu: (a) => a.niveau || "-" }]}
                       vide="Aucun accès applicatif enregistré à ce jour." empilable />
              <p className="muted">Cette liste sera reproduite dans le document signé.</p>
            </section>
          )}
          {charte && recap.charte && (
            <section className="card" aria-labelledby="titre-charte-jointe">
              <h2 id="titre-charte-jointe">{recap.charte.titre || "Charte informatique"} (version {recap.charte.version}{recap.charte.nb_pages ? `, ${compter(recap.charte.nb_pages, "page")}` : ""})</h2>
              <p className="muted">Faites défiler pour lire la charte avant de signer. Elle sera jointe au document signé.</p>
              {recap.charte.nb_pages && <PolicyViewer policyId={recap.charte.id} nbPages={recap.charte.nb_pages} />}
            </section>
          )}
          <section className="card k-pile" aria-label="Signature">
            <label className="k-case">
              <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
              <span>
                Je reconnais avoir reçu le matériel remis et avoir restitué l'ancien matériel, tels qu'indiqués ci-dessus
                {recap.acces_remise ? " et avoir pris connaissance des accès applicatifs qui m'ont été accordés" : ""}
                {charte && recap.charte ? (recap.acces_remise ? "," : "") + " et j'accepte la charte informatique" : ""}.
              </span>
            </label>
            <p className="k-libelle">{recap.signature_obligatoire ? "Signature de l'employé :" : "Signature de l'employé (facultative) :"}</p>
            <SignaturePad ref={pad} onChange={setVide} />
            <div className="k-rangee">
              <Bouton onClick={() => pad.current.clear()} disabled={busy || vide}>Effacer</Bouton>
              <Bouton onClick={() => setEtape("preparer")} disabled={busy}>Retour</Bouton>
              <Bouton variante="principal" onClick={valider} disabled={busy || !consent || (recap.signature_obligatoire && vide)}>{busy ? "Enregistrement..." : "Valider l'échange"}</Bouton>
            </div>
            <p className="muted">Rien ne change tant que l'échange n'est pas validé : les statuts du matériel ne sont modifiés qu'à la signature.</p>
          </section>
        </>
      )}
    </div>
  );
}
