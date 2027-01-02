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
import { useNotify } from "../components/Notifications.jsx";
import PolicyViewer from "../components/PolicyViewer.jsx";
import SignaturePad from "../components/SignaturePad.jsx";
import { Loading, MessageErreur, useFocusErreur } from "../components/State.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { declarationSignature } from "../cycle.js";
import { t, tn } from "../i18n.js";
import { estErreurAccesModifies, messageSituationPreparation } from "../preparationsUi.js";

const colonnesMateriel = () => [
  { cle: "type", titre: t("chartes.sign.col_type"), rendu: (a) => a.type || "-" },
  { cle: "marque", titre: t("chartes.sign.col_marque"), rendu: (a) => a.marque || "-" },
  { cle: "modele", titre: t("chartes.sign.col_modele"), rendu: (a) => a.modele || "-" },
  { cle: "numero_serie", titre: t("chartes.sign.col_numero_serie"), rendu: (a) => (a.numero_serie ? <span className="k-id">{a.numero_serie}</span> : "-") },
  { cle: "identifiant_interne", titre: t("chartes.sign.col_id_interne"), rendu: (a) => (a.identifiant_interne ? <span className="k-id">{a.identifiant_interne}</span> : "-") },
];

const colonnesAcces = () => [
  { cle: "application", titre: t("chartes.commun.application") },
  { cle: "niveau", titre: t("chartes.sign.col_niveau"), rendu: (a) => a.niveau || "-" },
];

// Ecran de signature sur tablette : /signer/remise/:id (id d'affectation) ou /signer/restitution/:id (id salarie).
// Mode tablette (App) : sans menu, grandes zones tactiles ; une seule action principale, « Valider et signer ».
export default function Sign() {
  const { mode, id } = useParams();
  const navigate = useNavigate();
  const pad = useRef(null);
  const bandeauPrepRef = useRef(null);
  const [recap, setRecap] = useState(null);
  const [temoin, setTemoin] = useState("");
  const [consent, setConsent] = useState(false);
  const [empty, setEmpty] = useState(true);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);
  const notify = useNotify();
  const [err, setErr] = useState(null);
  const [errEnvoi, setErrEnvoi] = useState(null);   // erreur de soumission seule : seule elle declenche le focus
  const [champErr, setChampErr] = useState(null);
  const [rechargementEchoue, setRechargementEchoue] = useState(false);
  useFocusErreur(errEnvoi, champErr);

  const isPrepRestitution = mode === "preparation-restitution";
  const isRestitution = mode === "restitution" || isPrepRestitution;
  const retour = isPrepRestitution ? "/remises" : (isRestitution ? "/sorties" : "/remises");
  useEffect(() => {
    if (isPrepRestitution && recap?.situation_valide === false) bandeauPrepRef.current?.focus();
  }, [isPrepRestitution, recap?.situation_valide]);

  const loadRecap = () => {
    if (isPrepRestitution) {
      return api.get(`/assignments/preparations/${id}`).then((p) => {
        setRechargementEchoue(false);
        const next = {
          statut: p.statut,
          salarie: p.salarie_detail,
          materiel: p.anciens || [],
          signature_obligatoire: p.signature_obligatoire,
          situation_valide: p.situation_valide,
          erreur_situation: p.erreur_situation,
          deja_signe: p.statut === "signee",
        };
        setRecap(next);
        return next;
      }).catch((e) => { setErr(e.message); return null; });
    }
    const path = isRestitution ? `/lifecycle/recap/${id}` : `/assignments/${id}/recap`;
    return api.get(path).then((r) => { setRecap(r); return r; }).catch((e) => { setErr(e.message); return null; });
  };
  useEffect(() => {
    setRechargementEchoue(false);
    loadRecap();
    if (isPrepRestitution) {
      api.get("/auth/me").then((a) => setTemoin(a.username || "")).catch(() => {});
    }
  }, [mode, id]);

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
      if (needDraw && empty) throw new Error(t("chartes.sign.err_signer_cadre"));
      const res = isPrepRestitution
        ? await api.post(`/assignments/preparations/${id}/signer`, payload)
        : isRestitution
          ? await api.post("/lifecycle/restituer", { user_id: Number(id), ...payload })
          : await api.post(`/assignments/${id}/sign`, payload);
      setDone({ assignmentId: res.assignment_id, methode: res.methode });
    } catch (ex) {
      const m = errorText(ex);
      if (isPrepRestitution && ex?.status === 409) {
        const p = await loadRecap();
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
        loadRecap();  // acces modifies pendant l'affichage : on recharge la liste
        setConsent(false);
      }
      setErr(m); setErrEnvoi(m);
      setChampErr(champErreur(ex));
    } finally {
      setBusy(false);
    }
  };

  if (err && !recap) return <div><h1>{t("chartes.sign.titre_erreur")}</h1><MessageErreur>{err}</MessageErreur></div>;
  if (!recap) return <div><h1>{t("chartes.sign.titre_erreur")}</h1><Loading label={t("chartes.sign.chargement")} /></div>;

  const s = recap.salarie;
  const titre = isRestitution ? t("chartes.sign.titre_restitution") : t("chartes.sign.titre_remise");
  const telecharger = () => downloadFile(`/assignments/${id}/document`, `remise_${id}.pdf`).catch((e) => notify.err(errorText(e)));

  if (done) {
    return (
      <div>
        <h1>{titre}</h1>
        <section className="card k-pile" aria-labelledby="titre-signe">
          <h2 id="titre-signe">{t("chartes.sign.doc_signe")}</h2>
          <p className="muted">
            {t("chartes.sign.enregistree_pour", { prenom: s.prenom, nom: s.nom })}
            {done.methode === "confirmation" ? t("chartes.sign.simple_confirmation") : "."}
          </p>
          <div className="k-rangee">
            {!isRestitution && <Bouton variante="principal" onClick={telecharger}>{t("chartes.sign.telecharger_pdf")}</Bouton>}
            <Bouton onClick={() => navigate(retour)}>{t("chartes.commun.retour")}</Bouton>
          </div>
        </section>
      </div>
    );
  }

  if (!isRestitution && recap.deja_signe) {
    return (
      <div>
        <h1>{titre}</h1>
        <section className="card k-pile" aria-label={t("chartes.sign.aria_deja_signee")}>
          <p>{t("chartes.sign.deja_signee")}</p>
          <div className="k-rangee">
            <Bouton variante="principal" onClick={telecharger}>{t("chartes.sign.telecharger_pdf")}</Bouton>
            <Bouton onClick={() => navigate("/remises")}>{t("chartes.commun.retour")}</Bouton>
          </div>
        </section>
      </div>
    );
  }

  if (isRestitution && recap.materiel.length === 0) {
    return (
      <div>
        <h1>{titre}</h1>
        <section className="card k-pile" aria-label={t("chartes.sign.aria_rien_restituer")}>
          <p>{t("chartes.sign.rien_restituer", { prenom: s.prenom, nom: s.nom })}</p>
          <div className="k-rangee"><Bouton onClick={() => navigate("/sorties")}>{t("chartes.commun.retour")}</Bouton></div>
        </section>
      </div>
    );
  }

  return (
    <div>
      <h1>{titre}</h1>
      <MessageErreur>{err}</MessageErreur>
      {isPrepRestitution && recap.situation_valide === false && (
        <div ref={bandeauPrepRef} tabIndex={-1}>
          <MessageErreur>{messageSituationPreparation(recap.erreur_situation, t, recap.statut)}</MessageErreur>
          <div className="k-rangee"><Bouton onClick={() => navigate(retour)}>{t("chartes.commun.retour")}</Bouton></div>
        </div>
      )}

      <section className="card" aria-labelledby="titre-salarie">
        {isPrepRestitution && (
          <div className="k-rangee k-entre">
            <span>{t("chartes.sign.preparation_bandeau_restitution", { id })}</span>
            {temoin && <BadgeStatut ton="info">{t("materiel.renouveler.temoin", { compte: temoin })}</BadgeStatut>}
          </div>
        )}
        <h2 id="titre-salarie">{s.prenom} {s.nom}</h2>
        <p className="muted">
          {[s.matricule && <span key="m">{t("chartes.sign.matricule")}<span className="k-id">{s.matricule}</span></span>, s.entite, s.service]
            .filter(Boolean).map((m, i) => <span key={i}>{i > 0 && " - "}{m}</span>)}
        </p>
        <Tableau legende={isRestitution ? t("chartes.sign.legende_restitue") : t("chartes.sign.legende_remis")} colonnes={colonnesMateriel()}
                 lignes={recap.materiel.map((a, i) => ({ ...a, rang: i }))} cleLigne={(a) => a.rang} empilable />
      </section>

      {!isRestitution && recap.acces_remise && (
        <section className="card" aria-labelledby="titre-acces-remise">
          <h2 id="titre-acces-remise">{t("chartes.sign.acces_accordes")}</h2>
          <Tableau legende={t("chartes.sign.acces_accordes")} legendeMasquee colonnes={colonnesAcces()}
                   lignes={recap.acces_remise.liste.map((a, i) => ({ ...a, rang: i }))} cleLigne={(a) => a.rang}
                   vide={t("chartes.sign.acces_vide")} empilable />
          <p className="muted">{t("chartes.sign.acces_note")}</p>
        </section>
      )}

      {!isRestitution && recap.charte && (
        <section className="card" aria-labelledby="titre-charte-remise">
          <h2 id="titre-charte-remise">
            {t("chartes.sign.charte_entete", {
              titre: recap.charte.titre || t("chartes.policies.titre_defaut"),
              version: recap.charte.version,
              pages: recap.charte.nb_pages ? `, ${tn("chartes.commun.pages", recap.charte.nb_pages)}` : "",
            })}
          </h2>
          <p className="muted">{t("chartes.sign.charte_aide")}</p>
          {recap.charte.nb_pages
            ? <PolicyViewer policyId={recap.charte.id} nbPages={recap.charte.nb_pages} />
            : <div className="k-texte-charte" lang="fr" tabIndex={0} role="region" aria-label={t("chartes.sign.aria_texte_charte")}>{recap.charte.texte}</div>}
        </section>
      )}

      {!(isPrepRestitution && recap.situation_valide === false) && (
        <section className="card k-pile" aria-labelledby="titre-signature">
          <h2 id="titre-signature">{t("chartes.sign.titre_signature")}</h2>
          <label className="k-case k-case-signature">
            <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
            <span>{declarationSignature(isRestitution, recap)}</span>
          </label>
          <p className="muted">
            {recap.signature_obligatoire ? t("chartes.sign.signature_obligatoire") : t("chartes.sign.signature_facultative")}
          </p>
          <SignaturePad ref={pad} onChange={setEmpty} />
          <div className="k-rangee">
            <Bouton onClick={() => pad.current.clear()} disabled={busy || empty}>{t("chartes.sign.effacer")}</Bouton>
            <Bouton variante="principal" onClick={submit} disabled={busy || !consent || rechargementEchoue || (recap.signature_obligatoire && empty) || (isPrepRestitution && recap.situation_valide === false)}>
              {busy ? t("chartes.sign.en_cours") : t("chartes.sign.valider_signer")}
            </Bouton>
            <Bouton variante="discret" onClick={() => navigate(retour)} disabled={busy}>{t("chartes.commun.annuler")}</Bouton>
          </div>
        </section>
      )}
    </div>
  );
}
