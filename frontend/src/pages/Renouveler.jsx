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
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { api, champErreur, downloadFile, errorText } from "../api.js";
import PolicyViewer from "../components/PolicyViewer.jsx";
import SelectionMateriel from "../components/SelectionMateriel.jsx";
import SignaturePad from "../components/SignaturePad.jsx";
import { Feedback, useNotify } from "../components/Notifications.jsx";
import { useFocusErreur } from "../components/State.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Champ from "../components/charte/Champ.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { formaterDate } from "../format.js";
import { t, tn } from "../i18n.js";
import { identifiantMateriel } from "../parc.js";
import { cleDevenirPreparation, estErreurAccesModifies, filtrerBesoinsOuverts, lignesEchangePrepare, messageSituationPreparation, tonDevenirPreparation } from "../preparationsUi.js";

const DEVENIRS = [
  ["rendu", "materiel.renouveler.devenir_rendu"],
  ["stock", "materiel.renouveler.devenir_stock"],
  ["reforme", "materiel.renouveler.devenir_reforme"],
];

const colonnesMateriel = () => [
  { cle: "type", titre: t("materiel.col.type"), rendu: (a) => a.type || "-" },
  { cle: "marque", titre: t("materiel.col.marque"), rendu: (a) => a.marque || "-" },
  { cle: "modele", titre: t("materiel.col.modele"), rendu: (a) => a.modele || "-" },
  { cle: "numero_serie", titre: t("materiel.col.numero_serie"), rendu: (a) => (a.numero_serie ? <span className="k-id">{a.numero_serie}</span> : "-") },
  { cle: "identifiant_interne", titre: t("materiel.col.id_interne"), rendu: (a) => (a.identifiant_interne ? <span className="k-id">{a.identifiant_interne}</span> : "-") },
];

const colonnesPreparation = () => [
  {
    cle: "mouvement",
    titre: t("materiel.renouveler.col_mouvement"),
    rendu: (a) => (
      <BadgeStatut ton={a.mouvement === "remis" ? "ok" : "attention"}>
        {t(a.mouvement === "remis" ? "materiel.renouveler.mouvement_remis" : "materiel.renouveler.mouvement_restitue")}
      </BadgeStatut>
    ),
  },
  { cle: "type", titre: t("materiel.col.type"), rendu: (a) => a.type || "-" },
  { cle: "modele", titre: t("materiel.renouveler.col_modele"), rendu: (a) => [a.marque, a.modele].filter(Boolean).join(" ") || "-" },
  { cle: "numero_serie", titre: t("materiel.col.numero_serie"), rendu: (a) => (a.numero_serie ? <span className="k-id">{a.numero_serie}</span> : "-") },
  { cle: "identifiant_interne", titre: t("materiel.col.id_interne"), rendu: (a) => (a.identifiant_interne ? <span className="k-id">{a.identifiant_interne}</span> : "-") },
  {
    cle: "devenir",
    titre: t("materiel.renouveler.col_devenir"),
    rendu: (a) => (a.mouvement === "remis"
      ? t("materiel.renouveler.devenir_affecte")
      : <BadgeStatut ton={tonDevenirPreparation(a.devenir)}>{t(cleDevenirPreparation(a.devenir))}</BadgeStatut>),
  },
];

function Materiel({ a }) {
  return <>{[a.type, a.marque, a.modele].filter(Boolean).join(" ") || "-"} <span className="k-id muted">{identifiantMateriel(a)}</span></>;
}

// Renouvellement du materiel d'un salarie en poste : le nouveau materiel est remis et l'ancien restitue en une seule operation,
// avec un seul document signe sur la tablette. Reserve a l'informatique ; la date d'echeance n'est qu'un repere.
export default function Renouveler() {
  const location = useLocation();
  const [params] = useSearchParams();
  const preEchange = location.state?.prefillEchange;
  const navigate = useNavigate();
  const prepId = params.get("preparation");
  const pad = useRef(null);
  const [users, setUsers] = useState([]);
  const [stock, setStock] = useState([]);
  const [userId, setUserId] = useState(
    preEchange?.userId ? String(preEchange.userId) : (params.get("user") || ""),
  );
  const [recap, setRecap] = useState(null);
  const [prepData, setPrepData] = useState(null);
  const [temoin, setTemoin] = useState("");
  const [anciens, setAnciens] = useState(
    preEchange?.assetId ? { [Number(preEchange.assetId)]: "rendu" } : {},
  );     // { idActif: devenir }
  const [nouveaux, setNouveaux] = useState([]);   // ids a remettre
  const [charte, setCharte] = useState(false);
  const [besoinIds, setBesoinIds] = useState([]);
  const [note, setNote] = useState("");
  const [etape, setEtape] = useState(prepId ? "signer" : "preparer");
  const [consent, setConsent] = useState(false);
  const [vide, setVide] = useState(true);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);
  const notify = useNotify();
  const [err, setErr] = useState(null);
  const [errEnvoi, setErrEnvoi] = useState(null);   // erreur de soumission seule : seule elle declenche le focus
  const [champErr, setChampErr] = useState(null);
  const bandeauPrepRef = useRef(null);
  const [rechargementEchoue, setRechargementEchoue] = useState(false);
  useFocusErreur(errEnvoi, champErr);
  const prepInvalide = !!(prepData && prepData.situation_valide === false);
  useEffect(() => {
    if (prepInvalide) bandeauPrepRef.current?.focus();
  }, [prepInvalide]);

  const chargerPreparation = () => {
    if (!prepId) return Promise.resolve();
    return api.get(`/assignments/preparations/${prepId}`).then((p) => {
      setRechargementEchoue(false);
      setPrepData(p);
      setCharte(!!p.joindre_charte);
      setNote(p.note || "");
      setRecap({
        signature_obligatoire: p.signature_obligatoire,
        salarie: p.salarie_detail,
        detenus: p.anciens || [],
        charte: p.charte,
        acces_remise: p.acces_remise,
        besoins: p.besoins || [],
      });
      setEtape("signer");
      return p;
    }).catch((e) => { setErr(errorText(e)); return null; });
  };

  useEffect(() => {
    setRechargementEchoue(false);
    if (prepId) {
      chargerPreparation();
      api.get("/auth/me").then((a) => setTemoin(a.username || "")).catch(() => {});
      return;
    }
    api.get("/users").then((u) => setUsers(u.filter((x) => x.statut === "actif"))).catch((e) => setErr(errorText(e)));
    api.get("/assets?statut=stock").then(setStock).catch((e) => setErr(errorText(e)));
    const asset = params.get("asset");
    if (asset && !params.get("user")) {
      api.get(`/assignments/detenteur/${asset}`).then((d) => { setUserId(String(d.user_id)); setAnciens({ [Number(asset)]: "rendu" }); })
        .catch((e) => setErr(errorText(e)));
    } else if (asset) {
      setAnciens({ [Number(asset)]: "rendu" });
    }
  }, [prepId]);

  const chargerRecap = ({ conserverBesoins = false } = {}) => {
    if (prepId) return chargerPreparation();
    if (!userId) { setRecap(null); return Promise.resolve(); }
    return api.get(`/assignments/echange/recap?user_id=${userId}`).then((r) => {
      setRecap(r);
      setBesoinIds((cur) => (conserverBesoins ? filtrerBesoinsOuverts(cur, r.besoins) : r.besoins.map((b) => b.id)));
      setAnciens((cur) => Object.fromEntries(Object.entries(cur).filter(([id]) => r.detenus.some((d) => d.id === Number(id)))));
    }).catch((e) => { setRecap(null); setErr(errorText(e)); });
  };
  useEffect(() => {
    if (prepId) return;
    setErr(null); setErrEnvoi(null); setChampErr(null); setEtape("preparer"); chargerRecap();
  }, [userId]);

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
      if (recap.signature_obligatoire && vide) throw new Error(t("materiel.renouveler.signer_cadre"));
      const sigPayload = {
        consent,
        signature_image: !vide ? pad.current.toDataURL() : null,
        strokes: pad.current.stats().strokes,
        duration_ms: pad.current.stats().durationMs,
        ...(recap.acces_remise ? { acces_empreinte: recap.acces_remise.empreinte } : {}),
      };
      const res = prepId
        ? await api.post(`/assignments/preparations/${prepId}/signer`, sigPayload)
        : await api.post("/assignments/echange", {
            user_id: Number(userId),
            nouveaux_ids: nouveaux,
            anciens: Object.entries(anciens).map(([id, destination]) => ({ asset_id: Number(id), destination })),
            joindre_charte: charte && !!recap.charte,
            policy_id: charte && recap.charte ? recap.charte.id : null,
            besoin_ids: besoinIds,
            note: note.trim() || null,
            ...sigPayload,
          });
      setDone({ assignmentId: res.assignment_id, methode: res.methode });
    } catch (ex) {
      const m = errorText(ex);
      if (prepId && ex?.status === 409) {
        const p = await chargerPreparation();
        if (!p) {
          setRechargementEchoue(true);
          setErr(m);
          setErrEnvoi(m);
          setChampErr(champErreur(ex));
          return;
        }
        if (p.situation_valide === false || p.statut !== "a_signer") {
          setErr(null);
          setErrEnvoi(null);
          return;
        }
        setConsent(false);
      } else if (estErreurAccesModifies(ex)) {
        chargerRecap({ conserverBesoins: true });   // acces modifies pendant l'affichage : on recharge sans recocher les besoins decoches
        setConsent(false);
      }
      setErr(m); setErrEnvoi(m);
      setChampErr(champErreur(ex));
    } finally {
      setBusy(false);
    }
  };

  if (done) {
    return (
      <div>
        <h1>{t("materiel.renouveler.titre_done")}</h1>
        <section className="card" aria-labelledby="titre-echange-signe">
          <h2 id="titre-echange-signe">{t("materiel.renouveler.echange_signe")}</h2>
          <p className="muted">
            {t("materiel.renouveler.done_texte", {
              prenom: recap.salarie.prenom,
              nom: recap.salarie.nom,
              suite: done.methode === "confirmation" ? t("materiel.renouveler.done_confirmation") : ".",
            })}
          </p>
          <div className="k-rangee">
            <Bouton variante="principal" onClick={() => downloadFile(`/assignments/${done.assignmentId}/document?type=echange`, `echange_${done.assignmentId}.pdf`).catch((e) => notify.err(errorText(e)))}>{t("materiel.renouveler.telecharger_pdf")}</Bouton>
            <Link to="/materiel" className="k-btn k-btn-secondaire">{t("materiel.renouveler.retour_materiel")}</Link>
          </div>
        </section>
      </div>
    );
  }

  const choisis = prepData ? (prepData.anciens || []) : (recap ? recap.detenus.filter((d) => d.id in anciens) : []);
  const remis = prepData ? (prepData.nouveaux || []) : stock.filter((a) => nouveaux.includes(a.id));
  const s = recap?.salarie;
  const colsMateriel = colonnesMateriel();

  return (
    <div>
      <h1>{t("materiel.renouveler.titre")}</h1>
      <p className="k-intro">{t("materiel.renouveler.intro")}</p>
      <Feedback err={err} />

      {!prepId && (
        <section className="card" aria-label={t("materiel.renouveler.salarie_aria")}>
          <Champ libelle={t("materiel.renouveler.salarie_en_poste")} element="select" className="k-champ-moyen" value={userId}
                 onChange={(e) => { setUserId(e.target.value); setAnciens({}); setNouveaux([]); }}>
            <option value="">-</option>
            {users.map((u) => <option key={u.id} value={u.id}>{u.prenom} {u.nom}{u.matricule ? ` (${u.matricule})` : ""}</option>)}
          </Champ>
        </section>
      )}

      {prepData && prepInvalide && (
        <section ref={bandeauPrepRef} tabIndex={-1} className="card k-pile" aria-label={t("materiel.renouveler.preparation_bandeau", { id: prepData.id })}>
          <p className="k-msg-erreur" role="alert">
            <strong>{messageSituationPreparation(prepData.erreur_situation, t, prepData.statut)}</strong>
          </p>
          <div className="k-rangee">
            {prepData.statut === "a_signer" && (
              <Bouton
                variante="danger"
                onClick={async () => {
                  try {
                    await api.post(`/assignments/preparations/${prepData.id}/annuler`);
                    navigate("/remises");
                  } catch (ex) {
                    setErr(errorText(ex));
                  }
                }}
              >
                {t("materiel.renouveler.preparation_annuler_btn", { id: prepData.id })}
              </Bouton>
            )}
            <Bouton onClick={() => navigate("/remises")}>{t("materiel.renouveler.retour")}</Bouton>
          </div>
        </section>
      )}

      {recap && etape === "preparer" && (
        <>
          <div className="k-deux-colonnes">
            <section className="card" aria-labelledby="titre-a-recuperer">
              <h2 id="titre-a-recuperer">{t("materiel.renouveler.a_recuperer")}</h2>
              {recap.detenus.length === 0 && <p className="muted">{t("materiel.renouveler.aucun_detenu")}</p>}
              <ul className="k-liste-cases">
                {recap.detenus.map((a) => (
                  <li key={a.id}>
                    <label className="k-case">
                      <input type="checkbox" checked={a.id in anciens} onChange={() => basculerAncien(a.id)} />
                      <span><Materiel a={a} />{a.echeance_renouvellement && <span className="muted">{t("materiel.renouveler.echeance_le", { date: formaterDate(a.echeance_renouvellement) })}</span>}</span>
                    </label>
                    {a.id in anciens && (
                      <select className="k-saisie k-retrait" aria-label={t("materiel.renouveler.devenir_aria", { type: a.type || "", identifiant: identifiantMateriel(a) })} value={anciens[a.id]}
                              onChange={(e) => setAnciens({ ...anciens, [a.id]: e.target.value })}>
                        {DEVENIRS.map(([k, cle]) => <option key={k} value={k}>{t(cle)}</option>)}
                      </select>
                    )}
                  </li>
                ))}
              </ul>
            </section>

            <section className="card" aria-labelledby="titre-a-remettre">
              <h2 id="titre-a-remettre">{t("materiel.renouveler.a_remettre")}</h2>
              <SelectionMateriel items={stock} choisis={nouveaux} onBasculer={basculerNouveau} onVider={() => setNouveaux([])} />
            </section>
          </div>

          <section className="card k-pile" aria-label={t("materiel.renouveler.options_aria")}>
            {recap.besoins.length > 0 && (
              <fieldset className="k-groupe-cases">
                <legend>{t("materiel.renouveler.besoins_titre")}</legend>
                <p className="k-aide">{t("materiel.renouveler.besoins_aide")}</p>
                {recap.besoins.map((b) => (
                  <label key={b.id} className="k-case">
                    <input type="checkbox" checked={besoinIds.includes(b.id)} onChange={() => basculerBesoin(b.id)} />
                    {b.quantite} x {b.type}{b.gamme ? t("materiel.cycle.besoin_gamme", { gamme: b.gamme }) : ""}{b.commentaire ? ` (${b.commentaire})` : ""}
                  </label>
                ))}
              </fieldset>
            )}
            {recap.charte ? (
              <label className="k-case">
                <input type="checkbox" checked={charte} onChange={(e) => setCharte(e.target.checked)} />
                {t("materiel.renouveler.joindre_charte", { titre: recap.charte.titre, version: recap.charte.version })}
              </label>
            ) : <p className="muted">{t("materiel.renouveler.aucune_charte")}</p>}
            <Champ libelle={t("materiel.renouveler.motif")} value={note} maxLength={500}
                   placeholder={t("materiel.renouveler.motif_placeholder")} onChange={(e) => setNote(e.target.value)} />
            <div className="k-rangee">
              <Bouton variante="principal" disabled={!prets} onClick={() => { setErr(null); setConsent(false); setEtape("signer"); }}>{t("materiel.renouveler.continuer_signature")}</Bouton>
              {!prets && <span className="muted">{t("materiel.renouveler.prets_aide")}</span>}
            </div>
          </section>
        </>
      )}

      {recap && etape === "signer" && (
        <>
          <section className="card" aria-labelledby="titre-salarie">
            {prepData && (
              <div className="k-rangee k-entre">
                <span>{t("materiel.renouveler.preparation_bandeau_echange", { id: prepData.id })}</span>
                {temoin && <BadgeStatut ton="info">{t("materiel.renouveler.temoin", { compte: temoin })}</BadgeStatut>}
              </div>
            )}
            <h2 id="titre-salarie">{s.prenom} {s.nom}</h2>
            <p className="muted">{[s.matricule && t("materiel.renouveler.matricule", { matricule: s.matricule }), s.entite, s.service].filter(Boolean).join(" - ")}</p>
            {prepData ? (
              <div className="k-prep-echange-tableau">
                <Tableau
                  legende={t("materiel.renouveler.preparation_tableau_legende")}
                  colonnes={colonnesPreparation()}
                  lignes={lignesEchangePrepare(remis, choisis)}
                  cleLigne={(a) => a.cleLigne}
                  empilable
                />
              </div>
            ) : (
              <>
                <Tableau legende={t("materiel.renouveler.materiel_remis")} colonnes={colsMateriel} lignes={remis} empilable />
                <Tableau legende={t("materiel.renouveler.materiel_restitue")} colonnes={colsMateriel} lignes={choisis} empilable />
              </>
            )}
          </section>
          {recap.acces_remise && (
            <section className="card" aria-labelledby="titre-acces-remise">
              <h2 id="titre-acces-remise">{t("materiel.renouveler.acces_titre")}</h2>
              <Tableau legende={t("materiel.renouveler.acces_legende")} lignes={recap.acces_remise.liste} cleLigne={(a) => `${a.application}-${a.niveau || ""}`}
                       colonnes={[{ cle: "application", titre: t("materiel.renouveler.col_application") }, { cle: "niveau", titre: t("materiel.renouveler.col_niveau"), rendu: (a) => a.niveau || "-" }]}
                       vide={t("materiel.renouveler.acces_vide")} empilable />
              <p className="muted">{t("materiel.renouveler.acces_aide")}</p>
            </section>
          )}
          {charte && recap.charte && (
            <section className="card" aria-labelledby="titre-charte-jointe">
              <h2 id="titre-charte-jointe">
                {t("materiel.renouveler.charte_titre", {
                  titre: recap.charte.titre || t("materiel.renouveler.charte_defaut"),
                  version: recap.charte.version,
                  pages: recap.charte.nb_pages ? `, ${tn("materiel.nb.page", recap.charte.nb_pages)}` : "",
                })}
              </h2>
              <p className="muted">{t("materiel.renouveler.charte_aide")}</p>
              {recap.charte.nb_pages && <PolicyViewer policyId={recap.charte.id} nbPages={recap.charte.nb_pages} />}
            </section>
          )}
          {!prepInvalide && (
            <section className="card k-pile" aria-label={t("materiel.renouveler.signature_aria")}>
              <label className="k-case">
                <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
                <span>
                  {t("materiel.renouveler.consent_base")}
                  {recap.acces_remise ? t("materiel.renouveler.consent_acces") : ""}
                  {charte && recap.charte ? (recap.acces_remise ? "," : "") + t("materiel.renouveler.consent_charte") : ""}.
                </span>
              </label>
              <p className="k-libelle">{recap.signature_obligatoire ? t("materiel.renouveler.signature_obligatoire") : t("materiel.renouveler.signature_facultative")}</p>
              <SignaturePad ref={pad} onChange={setVide} />
              <div className="k-rangee">
                <Bouton onClick={() => pad.current.clear()} disabled={busy || vide}>{t("materiel.renouveler.effacer")}</Bouton>
                <Bouton onClick={() => (prepId ? navigate("/remises") : setEtape("preparer"))} disabled={busy}>{t("materiel.renouveler.retour")}</Bouton>
                <Bouton variante="principal" onClick={valider} disabled={busy || !consent || prepInvalide || rechargementEchoue || (recap.signature_obligatoire && vide)}>{busy ? t("materiel.renouveler.enregistrement") : t("materiel.renouveler.valider")}</Bouton>
              </div>
              <p className="muted">{t("materiel.renouveler.note_validation")}</p>
            </section>
          )}
        </>
      )}
    </div>
  );
}
