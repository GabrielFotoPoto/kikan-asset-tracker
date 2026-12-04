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
import { useNavigate, useParams } from "react-router-dom";
import { api, champErreur, downloadFile, errorText } from "../api.js";
import PolicyViewer from "../components/PolicyViewer.jsx";
import SignaturePad from "../components/SignaturePad.jsx";
import { Loading, MessageErreur, useFocusErreur } from "../components/State.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { declarationSignature } from "../cycle.js";
import { compter } from "../format.js";

const COLONNES_MATERIEL = [
  { cle: "type", titre: "Type", rendu: (a) => a.type || "-" },
  { cle: "marque", titre: "Marque", rendu: (a) => a.marque || "-" },
  { cle: "modele", titre: "Modèle", rendu: (a) => a.modele || "-" },
  { cle: "numero_serie", titre: "N° de série", rendu: (a) => (a.numero_serie ? <span className="k-id">{a.numero_serie}</span> : "-") },
  { cle: "identifiant_interne", titre: "Id interne", rendu: (a) => (a.identifiant_interne ? <span className="k-id">{a.identifiant_interne}</span> : "-") },
];

const COLONNES_ACCES = [
  { cle: "application", titre: "Application" },
  { cle: "niveau", titre: "Niveau / précision", rendu: (a) => a.niveau || "-" },
];

// Ecran de signature sur tablette : /signer/remise/:id (id d'affectation) ou /signer/restitution/:id (id salarie).
// Mode tablette (App) : sans menu, grandes zones tactiles ; une seule action principale, « Valider et signer ».
export default function Sign() {
  const { mode, id } = useParams();
  const navigate = useNavigate();
  const pad = useRef(null);
  const [recap, setRecap] = useState(null);
  const [consent, setConsent] = useState(false);
  const [empty, setEmpty] = useState(true);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);
  const [err, setErr] = useState(null);
  const [errEnvoi, setErrEnvoi] = useState(null);   // erreur de soumission seule : seule elle declenche le focus
  const [champErr, setChampErr] = useState(null);
  useFocusErreur(errEnvoi, champErr);

  const isRestitution = mode === "restitution";
  const retour = isRestitution ? "/sorties" : "/remises";

  const loadRecap = () => {
    const path = isRestitution ? `/lifecycle/recap/${id}` : `/assignments/${id}/recap`;
    return api.get(path).then(setRecap).catch((e) => setErr(e.message));
  };
  useEffect(() => { loadRecap(); }, [mode, id]);

  const submit = async () => {
    setErr(null); setErrEnvoi(null); setChampErr(null);
    setBusy(true);
    try {
      const needDraw = recap.signature_obligatoire;
      const payload = {
        consent,
        signature_image: !empty ? pad.current.toDataURL() : null,
        strokes: pad.current.stats().strokes,
        duration_ms: pad.current.stats().durationMs,
        // Empreinte de la liste d'acces affichee : le serveur refuse de signer si elle a change entre-temps.
        ...(!isRestitution && recap.acces_remise ? { acces_empreinte: recap.acces_remise.empreinte } : {}),
      };
      if (needDraw && empty) throw new Error("Veuillez signer dans le cadre.");
      const res = isRestitution
        ? await api.post("/lifecycle/restituer", { user_id: Number(id), ...payload })
        : await api.post(`/assignments/${id}/sign`, payload);
      setDone({ assignmentId: res.assignment_id, methode: res.methode });
    } catch (ex) {
      const m = errorText(ex);
      setErr(m); setErrEnvoi(m);
      setChampErr(champErreur(ex));
      if (/ont change/.test(m)) loadRecap();  // acces modifies pendant l'affichage : on recharge la liste
    } finally {
      setBusy(false);
    }
  };

  if (err && !recap) return <div><h1>Signature</h1><MessageErreur>{err}</MessageErreur></div>;
  if (!recap) return <div><h1>Signature</h1><Loading label="Chargement du récapitulatif" /></div>;

  const s = recap.salarie;
  const titre = isRestitution ? "Restitution de matériel" : "Remise de matériel";
  const telecharger = () => downloadFile(`/assignments/${id}/document`, `remise_${id}.pdf`);

  if (done) {
    return (
      <div>
        <h1>{titre}</h1>
        <section className="card k-pile" aria-labelledby="titre-signe">
          <h2 id="titre-signe">Document signé et scellé</h2>
          <p className="muted">
            Signature enregistrée pour {s.prenom} {s.nom}
            {done.methode === "confirmation" ? " (simple confirmation, sans signature manuscrite)." : "."}
          </p>
          <div className="k-rangee">
            {!isRestitution && <Bouton variante="principal" onClick={telecharger}>Télécharger le PDF scellé</Bouton>}
            <Bouton onClick={() => navigate(retour)}>Retour</Bouton>
          </div>
        </section>
      </div>
    );
  }

  if (!isRestitution && recap.deja_signe) {
    return (
      <div>
        <h1>{titre}</h1>
        <section className="card k-pile" aria-label="Remise déjà signée">
          <p>Cette remise est déjà signée.</p>
          <div className="k-rangee">
            <Bouton variante="principal" onClick={telecharger}>Télécharger le PDF scellé</Bouton>
            <Bouton onClick={() => navigate("/remises")}>Retour</Bouton>
          </div>
        </section>
      </div>
    );
  }

  if (isRestitution && recap.materiel.length === 0) {
    return (
      <div>
        <h1>{titre}</h1>
        <section className="card k-pile" aria-label="Rien à restituer">
          <p>Aucun matériel à restituer pour {s.prenom} {s.nom}.</p>
          <div className="k-rangee"><Bouton onClick={() => navigate("/sorties")}>Retour</Bouton></div>
        </section>
      </div>
    );
  }

  return (
    <div>
      <h1>{titre}</h1>
      <MessageErreur>{err}</MessageErreur>

      <section className="card" aria-labelledby="titre-salarie">
        <h2 id="titre-salarie">{s.prenom} {s.nom}</h2>
        <p className="muted">
          {[s.matricule && <span key="m">Matricule <span className="k-id">{s.matricule}</span></span>, s.entite, s.service]
            .filter(Boolean).map((m, i) => <span key={i}>{i > 0 && " - "}{m}</span>)}
        </p>
        <Tableau legende={isRestitution ? "Matériel restitué" : "Matériel remis"} colonnes={COLONNES_MATERIEL}
                 lignes={recap.materiel.map((a, i) => ({ ...a, rang: i }))} cleLigne={(a) => a.rang} empilable />
      </section>

      {!isRestitution && recap.acces_remise && (
        <section className="card" aria-labelledby="titre-acces-remise">
          <h2 id="titre-acces-remise">Accès applicatifs accordés</h2>
          <Tableau legende="Accès applicatifs accordés" legendeMasquee colonnes={COLONNES_ACCES}
                   lignes={recap.acces_remise.liste.map((a, i) => ({ ...a, rang: i }))} cleLigne={(a) => a.rang}
                   vide="Aucun accès applicatif enregistré à ce jour." empilable />
          <p className="muted">Cette liste sera reproduite dans le document signé.</p>
        </section>
      )}

      {!isRestitution && recap.charte && (
        <section className="card" aria-labelledby="titre-charte-remise">
          <h2 id="titre-charte-remise">{recap.charte.titre || "Charte informatique"} (version {recap.charte.version}
            {recap.charte.nb_pages ? `, ${compter(recap.charte.nb_pages, "page")}` : ""})</h2>
          <p className="muted">Faites défiler pour lire la charte avant de signer. Elle sera jointe au document signé.</p>
          {recap.charte.nb_pages
            ? <PolicyViewer policyId={recap.charte.id} nbPages={recap.charte.nb_pages} />
            : <div className="k-texte-charte" tabIndex={0} role="region" aria-label="Texte de la charte, défilable">{recap.charte.texte}</div>}
        </section>
      )}

      <section className="card k-pile" aria-labelledby="titre-signature">
        <h2 id="titre-signature">Signature</h2>
        <label className="k-case k-case-signature">
          <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
          <span>{declarationSignature(isRestitution, recap)}</span>
        </label>
        <p className="muted">
          {recap.signature_obligatoire ? "Signature de l'employé :" : "Signature de l'employé (facultative) :"}
        </p>
        <SignaturePad ref={pad} onChange={setEmpty} />
        <div className="k-rangee">
          <Bouton onClick={() => pad.current.clear()} disabled={busy || empty}>Effacer</Bouton>
          <Bouton variante="principal" onClick={submit} disabled={busy || !consent || (recap.signature_obligatoire && empty)}>
            {busy ? "Signature en cours…" : "Valider et signer"}
          </Bouton>
          <Bouton variante="discret" onClick={() => navigate(retour)} disabled={busy}>Annuler</Bouton>
        </div>
      </section>
    </div>
  );
}
