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
import { api, champErreur, downloadFile, errorText, postForm } from "../api.js";
import { canWrite, useAuth } from "../auth.jsx";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { Feedback } from "../components/Notifications.jsx";
import PolicyViewer from "../components/PolicyViewer.jsx";
import { Loading, useFocusErreur } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { libelleCharte } from "../cycle.js";
import { compter, formaterDate } from "../format.js";

const FORMATS = { pdf: "PDF", markdown: "Markdown", docx: "Word" };

// Chartes informatiques : fichier depose par l'informatique dans une feuille, globale ou propre a une entite. Deposer une
// nouvelle version archive l'ancienne : la feuille l'annonce et demande de confirmer le remplacement.
export default function Policies() {
  const { user } = useAuth();
  const writable = canWrite(user.role, "chartes");
  const confirmer = useConfirm();
  const apercuRef = useRef(null);
  const [items, setItems] = useState(null);
  const [entites, setEntites] = useState([]);
  const [applied, setApplied] = useState({});
  const [titre, setTitre] = useState("Charte informatique");
  const [entiteId, setEntiteId] = useState("");
  const [file, setFile] = useState(null);
  const [remplace, setRemplace] = useState(null);   // charte active de la portee, a confirmer avant remplacement
  const [feuilleOuverte, setFeuilleOuverte] = useState(false);
  const [errFeuille, setErrFeuille] = useState(null);
  const [champErr, setChampErr] = useState(null);
  useFocusErreur(errFeuille, champErr);
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);

  const load = async () => {
    const [p, e] = await Promise.all([api.get("/policies"), api.get("/entites")]);
    setItems(p);
    setEntites(e);
    const pairs = await Promise.all(
      [null, ...e.map((x) => x.id)].map(async (id) => [
        id === null ? "global" : id,
        await api.get("/policies/applicable" + (id === null ? "" : `?entite_id=${id}`)),
      ]),
    );
    setApplied(Object.fromEntries(pairs));
  };
  useEffect(() => { load().catch((e) => { setErr(errorText(e)); setItems((x) => x ?? []); }); }, []);

  const ouvrir = () => {
    setTitre("Charte informatique"); setEntiteId(""); setFile(null); setRemplace(null); setErrFeuille(null);
    setFeuilleOuverte(true);
  };
  const fermer = () => { if (!busy) { setFeuilleOuverte(false); setErrFeuille(null); } };

  const activeDeLaPortee = () =>
    (items || []).find((p) => p.statut === "active" && String(p.entite_id ?? "") === String(entiteId));

  const deposer = async (e) => {
    e.preventDefault();
    if (busy) return;
    setErrFeuille(null); setErr(null); setMsg(null);
    if (!file) { setErrFeuille("Choisissez un fichier (PDF, Word ou Markdown)."); setChampErr(null); return; }
    const ancienne = activeDeLaPortee();
    if (ancienne && !remplace) { setRemplace(ancienne); return; }  // premier envoi : annoncer le remplacement
    setBusy(true);
    try {
      const form = new FormData();
      form.append("titre", titre);
      if (entiteId) form.append("entite_id", entiteId);
      form.append("file", file);
      const p = await postForm("/policies", form);
      setMsg(`Charte déposée : ${p.titre}, version ${p.version} (${p.portee}), ${compter(p.nb_pages, "page")}. Elle est maintenant jointe aux nouvelles remises.${p.avertissement ? ` Attention : ${p.avertissement}` : ""}`);
      setFeuilleOuverte(false);
      setPreview(p.id);
      await load();
    } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); } finally { setBusy(false); }
  };

  const archiver = async (p) => {
    setErr(null); setMsg(null);
    const ok = await confirmer({
      title: `Archiver la charte ${p.version} (${p.portee}) ?`,
      message: "Elle ne sera plus jointe aux nouvelles remises. Les documents déjà signés ne changent pas et la version archivée reste consultable.",
      confirmLabel: "Archiver",
    });
    if (!ok) return;
    try {
      await api.post(`/policies/${p.id}/archiver`, {});
      setMsg(`Charte ${p.version} archivée (${p.portee}).`);
      if (preview === p.id) setPreview(null);
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const basculerApercu = (p) => {
    const ouvre = preview !== p.id;
    setPreview(ouvre ? p.id : null);
    if (ouvre) requestAnimationFrame(() => apercuRef.current?.focus());
  };

  const previewed = (items || []).find((p) => p.id === preview);

  const colonnes = [
    { cle: "portee", titre: "Portée" },
    { cle: "titre", titre: "Titre" },
    { cle: "version", titre: "Version", rendu: (p) => <span className="k-id">{p.version}</span> },
    { cle: "statut", titre: "Statut", rendu: (p) => <BadgeStatut domaine="charte" code={p.statut} /> },
    { cle: "format", titre: "Format", rendu: (p) => FORMATS[p.format_source] || p.format_source },
    { cle: "pages", titre: "Pages", classe: "k-nombre", rendu: (p) => p.nb_pages },
    { cle: "depot", titre: "Dépôt", rendu: (p) => <><span className="chiffres">{formaterDate((p.depose_le || "").slice(0, 10))}</span> <span className="muted">{p.depose_par}</span></> },
    {
      cle: "actions", titre: "Actions", classe: "k-actions", rendu: (p) => (
        <div className="k-rangee">
          <Bouton petit aria-pressed={preview === p.id}
                  aria-label={`${preview === p.id ? "Masquer l'aperçu" : "Aperçu"} de la charte ${p.version} (${p.portee})`}
                  onClick={() => basculerApercu(p)}>
            {preview === p.id ? "Masquer" : "Aperçu"}
          </Bouton>
          <Bouton petit aria-label={`PDF de la charte ${p.version} (${p.portee})`}
                  onClick={() => downloadFile(`/policies/${p.id}/fichier`, `charte_${p.id}_${p.version}.pdf`)}>PDF</Bouton>
          <Bouton petit aria-label={`Fichier original de la charte ${p.version} (${p.portee})`}
                  onClick={() => downloadFile(`/policies/${p.id}/source`, p.source_nom || `charte_${p.id}`)}>Original</Bouton>
          {writable && p.statut === "active" && (
            <Bouton petit aria-label={`Archiver la charte ${p.version} (${p.portee})`} onClick={() => archiver(p)}>Archiver…</Bouton>
          )}
        </div>
      ),
    },
  ];

  const lignesApplication = [
    { id: "global", entite: <em>Sans entité</em>, charte: applied.global },
    ...entites.map((x) => ({ id: x.id, entite: x.nom, charte: applied[x.id] })),
  ];
  const colonnesApplication = [
    { cle: "entite", titre: "Entité" },
    { cle: "charte", titre: "Charte jointe à la remise", rendu: (l) => libelleCharte(l.charte) || <span className="muted">Aucune</span> },
  ];

  return (
    <div>
      <div className="k-entete-page">
        <h1>Chartes informatiques</h1>
        {writable && <Bouton variante="principal" onClick={ouvrir}>Déposer une charte…</Bouton>}
      </div>
      <p className="k-intro">
        Une charte globale s'applique à toutes les entités ; une entité peut avoir la sienne. À la remise, la charte de
        l'entité du salarié est jointe d'office (sinon celle de l'entité parente, sinon la charte globale). Pour mettre
        à jour une charte, déposez simplement le nouveau fichier : l'ancienne version est archivée et conservée.
      </p>
      <Feedback err={err} msg={msg} />

      <section className="card" aria-labelledby="titre-chartes">
        <div className="k-entete-liste">
          <h2 id="titre-chartes">Chartes déposées</h2>
          {items && <p className="muted">{compter(items.length, "charte")}</p>}
        </div>
        {items === null ? <Loading label="Chargement des chartes" />
          : <Tableau legende="Chartes déposées" legendeMasquee colonnes={colonnes} lignes={items} empilable
                     vide="Aucune charte déposée : les remises sont signées sans charte." />}
      </section>

      {previewed && (
        <section className="card" aria-labelledby="titre-apercu">
          <h2 id="titre-apercu" ref={apercuRef} tabIndex={-1}>
            Aperçu : {previewed.titre} ({previewed.version}, {compter(previewed.nb_pages, "page")})
          </h2>
          <p className="muted">Empreinte SHA-256 : <span className="k-id k-coupe">{previewed.sha256}</span></p>
          <PolicyViewer policyId={previewed.id} nbPages={previewed.nb_pages} />
        </section>
      )}

      <section className="card" aria-labelledby="titre-application">
        <h2 id="titre-application">Charte appliquée à chaque entité</h2>
        <Tableau legende="Charte appliquée à chaque entité" legendeMasquee colonnes={colonnesApplication} lignes={lignesApplication} empilable />
      </section>

      {writable && (
        <Feuille ouverte={feuilleOuverte} onFermer={fermer} titre="Déposer une charte">
          <form className="k-formulaire" onSubmit={deposer}>
            <Champ libelle="Portée" element="select" value={entiteId} onChange={(e) => { setEntiteId(e.target.value); setRemplace(null); }}>
              <option value="">Globale (toutes les entités)</option>
              {entites.map((x) => <option key={x.id} value={x.id}>Entité : {x.nom}</option>)}
            </Champ>
            <Champ libelle="Titre" value={titre} maxLength={120} onChange={(e) => setTitre(e.target.value)} required />
            <Champ libelle="Fichier (Word, PDF ou Markdown)" type="file" accept=".docx,.pdf,.md,.markdown,.txt"
                   onChange={(e) => { setFile(e.target.files[0] || null); setRemplace(null); }} />
            {remplace && (
              <p className="k-encadre attention" role="status">
                <span>
                  La version <strong className="k-id">{remplace.version}</strong> ({remplace.portee}) sera archivée et remplacée par ce
                  nouveau fichier. Les documents déjà signés ne changent pas.
                </span>
              </p>
            )}
            {errFeuille && <p className="k-msg-erreur" role="alert">{`! ${errFeuille}`}</p>}
            <div className="k-rangee fin">
              <Bouton onClick={fermer} disabled={busy}>Annuler</Bouton>
              <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={busy}>
                {busy ? "Dépôt en cours…" : remplace ? "Confirmer le remplacement" : "Déposer"}
              </Bouton>
            </div>
          </form>
        </Feuille>
      )}
    </div>
  );
}
