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
import { formaterDate } from "../format.js";
import { t, tn } from "../i18n.js";

const FORMATS = () => ({ pdf: "PDF", markdown: "Markdown", docx: t("chartes.policies.format_word") });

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
  const [titre, setTitre] = useState(() => t("chartes.policies.titre_defaut"));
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
    setTitre(t("chartes.policies.titre_defaut")); setEntiteId(""); setFile(null); setRemplace(null); setErrFeuille(null);
    setFeuilleOuverte(true);
  };
  const fermer = () => { if (!busy) { setFeuilleOuverte(false); setErrFeuille(null); } };

  const activeDeLaPortee = () =>
    (items || []).find((p) => p.statut === "active" && String(p.entite_id ?? "") === String(entiteId));

  const deposer = async (e) => {
    e.preventDefault();
    if (busy) return;
    setErrFeuille(null); setErr(null); setMsg(null);
    if (!file) { setErrFeuille(t("chartes.policies.err_fichier_requis")); setChampErr(null); return; }
    const ancienne = activeDeLaPortee();
    if (ancienne && !remplace) { setRemplace(ancienne); return; }  // premier envoi : annoncer le remplacement
    setBusy(true);
    try {
      const form = new FormData();
      form.append("titre", titre);
      if (entiteId) form.append("entite_id", entiteId);
      form.append("file", file);
      const p = await postForm("/policies", form);
      setMsg(
        t("chartes.policies.msg_deposee", {
          titre: p.titre,
          version: p.version,
          portee: p.portee,
          pages: tn("chartes.commun.pages", p.nb_pages),
        }) + (p.avertissement ? t("chartes.policies.msg_attention", { avertissement: p.avertissement }) : ""),
      );
      setFeuilleOuverte(false);
      setPreview(p.id);
      await load();
    } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); } finally { setBusy(false); }
  };

  const archiver = async (p) => {
    setErr(null); setMsg(null);
    const ok = await confirmer({
      title: t("chartes.policies.confirmer_archiver_titre", { version: p.version, portee: p.portee }),
      message: t("chartes.policies.confirmer_archiver_msg"),
      confirmLabel: t("chartes.policies.archiver"),
    });
    if (!ok) return;
    try {
      await api.post(`/policies/${p.id}/archiver`, {});
      setMsg(t("chartes.policies.msg_archivee", { version: p.version, portee: p.portee }));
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

  const formats = FORMATS();
  const colonnes = [
    { cle: "portee", titre: t("chartes.policies.col_portee") },
    { cle: "titre", titre: t("chartes.policies.col_titre") },
    { cle: "version", titre: t("chartes.policies.col_version"), rendu: (p) => <span className="k-id">{p.version}</span> },
    { cle: "statut", titre: t("chartes.policies.col_statut"), rendu: (p) => <BadgeStatut domaine="charte" code={p.statut} /> },
    { cle: "format", titre: t("chartes.policies.col_format"), rendu: (p) => formats[p.format_source] || p.format_source },
    { cle: "pages", titre: t("chartes.policies.col_pages"), classe: "k-nombre", rendu: (p) => p.nb_pages },
    { cle: "depot", titre: t("chartes.policies.col_depot"), rendu: (p) => <><span className="chiffres">{formaterDate((p.depose_le || "").slice(0, 10))}</span> <span className="muted">{p.depose_par}</span></> },
    {
      cle: "actions", titre: t("chartes.commun.actions"), classe: "k-actions", rendu: (p) => (
        <div className="k-rangee">
          <Bouton petit aria-pressed={preview === p.id}
                  aria-label={t(preview === p.id ? "chartes.policies.aria_masquer" : "chartes.policies.aria_apercu", { version: p.version, portee: p.portee })}
                  onClick={() => basculerApercu(p)}>
            {preview === p.id ? t("chartes.policies.masquer") : t("chartes.policies.apercu")}
          </Bouton>
          <Bouton petit aria-label={t("chartes.policies.aria_pdf", { version: p.version, portee: p.portee })}
                  onClick={() => downloadFile(`/policies/${p.id}/fichier`, `charte_${p.id}_${p.version}.pdf`)}>PDF</Bouton>
          <Bouton petit aria-label={t("chartes.policies.aria_original", { version: p.version, portee: p.portee })}
                  onClick={() => downloadFile(`/policies/${p.id}/source`, p.source_nom || `charte_${p.id}`)}>{t("chartes.policies.original")}</Bouton>
          {writable && p.statut === "active" && (
            <Bouton petit aria-label={t("chartes.policies.aria_archiver", { version: p.version, portee: p.portee })} onClick={() => archiver(p)}>{t("chartes.policies.archiver_btn")}</Bouton>
          )}
        </div>
      ),
    },
  ];

  const lignesApplication = [
    { id: "global", entite: <em>{t("chartes.policies.sans_entite")}</em>, charte: applied.global },
    ...entites.map((x) => ({ id: x.id, entite: x.nom, charte: applied[x.id] })),
  ];
  const colonnesApplication = [
    { cle: "entite", titre: t("chartes.commun.entite") },
    { cle: "charte", titre: t("chartes.policies.col_charte_jointe"), rendu: (l) => libelleCharte(l.charte) || <span className="muted">{t("chartes.policies.aucune_charte")}</span> },
  ];

  return (
    <div>
      <div className="k-entete-page">
        <h1>{t("chartes.policies.titre_page")}</h1>
        {writable && <Bouton variante="principal" onClick={ouvrir}>{t("chartes.policies.deposer_btn")}</Bouton>}
      </div>
      <p className="k-intro">
        {t("chartes.policies.intro")}
      </p>
      <Feedback err={err} msg={msg} />

      <section className="card" aria-labelledby="titre-chartes">
        <div className="k-entete-liste">
          <h2 id="titre-chartes">{t("chartes.policies.titre_deposees")}</h2>
          {items && <p className="muted">{tn("chartes.policies.nb_chartes", items.length)}</p>}
        </div>
        {items === null ? <Loading label={t("chartes.policies.chargement")} />
          : <Tableau legende={t("chartes.policies.titre_deposees")} legendeMasquee colonnes={colonnes} lignes={items} empilable
                     vide={t("chartes.policies.vide")} />}
      </section>

      {previewed && (
        <section className="card" aria-labelledby="titre-apercu">
          <h2 id="titre-apercu" ref={apercuRef} tabIndex={-1}>
            {t("chartes.policies.titre_apercu", { titre: previewed.titre, version: previewed.version, pages: tn("chartes.commun.pages", previewed.nb_pages) })}
          </h2>
          <p className="muted">{t("chartes.policies.empreinte_sha256")}<span className="k-id k-coupe">{previewed.sha256}</span></p>
          <PolicyViewer policyId={previewed.id} nbPages={previewed.nb_pages} />
        </section>
      )}

      <section className="card" aria-labelledby="titre-application">
        <h2 id="titre-application">{t("chartes.policies.titre_application")}</h2>
        <Tableau legende={t("chartes.policies.legende_application")} legendeMasquee colonnes={colonnesApplication} lignes={lignesApplication} empilable />
      </section>

      {writable && (
        <Feuille ouverte={feuilleOuverte} onFermer={fermer} titre={t("chartes.policies.feuille_titre")}>
          <form className="k-formulaire" onSubmit={deposer}>
            <Champ libelle={t("chartes.policies.champ_portee")} element="select" value={entiteId} onChange={(e) => { setEntiteId(e.target.value); setRemplace(null); }}>
              <option value="">{t("chartes.policies.portee_globale")}</option>
              {entites.map((x) => <option key={x.id} value={x.id}>{t("chartes.policies.portee_entite", { nom: x.nom })}</option>)}
            </Champ>
            <Champ libelle={t("chartes.policies.champ_titre")} value={titre} maxLength={120} onChange={(e) => setTitre(e.target.value)} required />
            <Champ libelle={t("chartes.policies.champ_fichier")} type="file" accept=".docx,.pdf,.md,.markdown,.txt"
                   onChange={(e) => { setFile(e.target.files[0] || null); setRemplace(null); }} />
            {remplace && (
              <p className="k-encadre attention" role="status">
                <span>
                  {t("chartes.policies.remplacement_avant")}<strong className="k-id">{remplace.version}</strong>{t("chartes.policies.remplacement_apres", { portee: remplace.portee })}
                </span>
              </p>
            )}
            {errFeuille && <p className="k-msg-erreur" role="alert">{`! ${errFeuille}`}</p>}
            <div className="k-rangee fin">
              <Bouton onClick={fermer} disabled={busy}>{t("chartes.commun.annuler")}</Bouton>
              <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={busy}>
                {busy ? t("chartes.policies.depot_en_cours") : remplace ? t("chartes.policies.confirmer_remplacement") : t("chartes.policies.deposer")}
              </Bouton>
            </div>
          </form>
        </Feuille>
      )}
    </div>
  );
}
