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

import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, errorText } from "../api.js";
import { useAuth } from "../auth.jsx";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Segmente from "../components/charte/Segmente.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { t, tn } from "../i18n.js";
import { avertissementSauvegarde, descriptionEmplacement, EMPLACEMENTS, etatSauvegarde, horodatageUtc, libelleEmplacement, mio, resultatTest, tailleSauvegarde } from "../pilotage.js";

// Pages jumelles fusionnees en vues (refonte Nuit, lot B5) : une destination « Stockage et sauvegarde » dans l'espace
// Administration. L'ancienne adresse /sauvegarde redirige vers la vue Sauvegarde (App.jsx) ; la vue vit dans l'adresse
// (?vue=sauvegarde), comme les vues des statistiques (?tab=tickets).
export default function StockageSauvegarde() {
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const vue = searchParams.get("vue") === "sauvegarde" ? "sauvegarde" : "stockage";

  if (user.role !== "informatique") {
    return <div><h1>{t("exploitation.stockage.titre")}</h1><p className="muted">{t("exploitation.stockage.reserve_it")}</p></div>;
  }

  const vues = [
    ["stockage", t("exploitation.stockage.vue_stockage")],
    ["sauvegarde", t("exploitation.stockage.vue_sauvegarde")],
  ];

  const changerVue = (v) => {
    const p = new URLSearchParams(searchParams);
    if (v === "sauvegarde") p.set("vue", "sauvegarde");
    else p.delete("vue");
    setSearchParams(p, { replace: true });
  };

  return (
    <div>
      <div className="k-entete-page">
        <h1>{t("exploitation.stockage.titre")}</h1>
      </div>
      <Segmente libelle={t("exploitation.stockage.vue_aria")} options={vues} valeur={vue} onChange={changerVue} className="k-vues" />
      {vue === "stockage" ? <VueStockage /> : <VueSauvegarde />}
    </div>
  );
}

// Emplacement d'un stockage (site, bibliotheque, dossier...) : paires libelle / valeur.
function Description({ description }) {
  const paires = descriptionEmplacement(description);
  if (!paires.length) return null;
  return (
    <dl className="k-liste-def k-espace-haut">
      {paires.map((p) => <div key={p.cle}><dt>{p.libelle}</dt><dd><strong>{p.valeur}</strong></dd></div>)}
    </dl>
  );
}

// Resultat d'un test de connexion : le mot (OK ou Echec) porte l'information, le cadre la renforce.
function ResultatTest({ test }) {
  if (!test) return null;
  return <p className={`k-encadre ${test.ok ? "ok" : "danger"} k-espace-haut`} role="status">{resultatTest(test)}</p>;
}

function VueStockage() {
  const confirmer = useConfirm();
  const [status, setStatus] = useState(null);
  const [test, setTest] = useState(null);
  const [sync, setSync] = useState(null);
  const [copy, setCopy] = useState(null);
  const [pjTest, setPjTest] = useState(null);
  const [pjSync, setPjSync] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);

  const load = () => api.get("/storage/status").then(setStatus).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, []);

  const run = async (fn) => {
    setErr(null); setBusy(true);
    try { await fn(); } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };

  const doTest = () => run(async () => { setTest(await api.post("/storage/test", {})); });
  const doSync = () => run(async () => { setSync(await api.post("/storage/sync", {})); await load(); });
  const doPjTest = () => run(async () => { setPjTest(await api.post("/storage/pieces-jointes/test", {})); });
  const doPjSync = () => run(async () => { setPjSync(await api.post("/storage/pieces-jointes/sync", {})); await load(); });

  const doCopy = (dry) => run(async () => { setCopy(await api.post(`/storage/migrer?dry_run=${dry}`, {})); if (!dry) await load(); });
  const copierMaintenant = async () => {
    const ok = await confirmer({
      title: t("exploitation.stockage.copier_confirm_titre"),
      message: t("exploitation.stockage.copier_confirm_msg"),
      confirmLabel: t("exploitation.stockage.copier_confirm_btn"),
    });
    if (ok) doCopy(false);
  };

  const pending = status?.documents?.en_attente_de_depot ?? 0;
  const pj = status?.pieces_jointes;
  const pjPending = pj?.en_attente_de_depot ?? 0;
  const lignesEmplacements = status ? Object.keys(EMPLACEMENTS).map((b) => ({ id: b, nombre: status.documents.par_backend[b] || 0 })) : [];

  return (
    <div>
      <Feedback err={err} />

      {status && (
        <section className="card" aria-labelledby="titre-stockage-actif">
          <h2 id="titre-stockage-actif">{t("exploitation.stockage.actif_titre", { emplacement: libelleEmplacement(status.active) })}</h2>
          <p className="k-aide">
            {t("exploitation.stockage.actif_aide")}
          </p>
          {status.documents_seulement && (
            <p className="k-aide">
              {t("exploitation.stockage.docs_seulement_avant")}{" "}<strong>{t("exploitation.stockage.docs_seulement_gras")}</strong>{t("exploitation.stockage.docs_seulement_apres")}
            </p>
          )}
          <Description description={status.description} />
          <Tableau legende={t("exploitation.stockage.legende_emplacements")} colonnes={[
            { cle: "emplacement", titre: t("exploitation.stockage.col_emplacement"), rendu: (l) => libelleEmplacement(l.id) },
            { cle: "nombre", titre: t("exploitation.stockage.col_documents"), classe: "k-nombre" },
          ]} lignes={lignesEmplacements} />
          {pending > 0 && (
            <p className="k-encadre attention k-espace-haut">
              {tn("exploitation.stockage.attente_depot", pending)}
            </p>
          )}
        </section>
      )}

      <section className="card" aria-labelledby="titre-actions-stockage">
        <h2 id="titre-actions-stockage">{t("exploitation.stockage.actions_titre")}</h2>
        <div className="k-rangee">
          <Bouton variante="principal" onClick={doTest} disabled={busy}>{t("exploitation.stockage.tester_connexion")}</Bouton>
          <Bouton onClick={doSync} disabled={busy || pending === 0}>{t("exploitation.stockage.reprendre_depots")}</Bouton>
        </div>
        <ResultatTest test={test} />
        {sync && (
          <p className="k-aide k-espace-haut" role="status">
            {t("exploitation.stockage.reprise_resultat", {
              deposes: tn("exploitation.stockage.n_deposes", sync.synced),
              echecs: tn("exploitation.stockage.n_echecs", sync.failed),
              pending: sync.pending,
            })}
            {sync.errors?.map((e, i) => <span key={i} className="k-msg-erreur"> [{e.signature_id || e.attachment_id}: {e.detail}]</span>)}
          </p>
        )}
        {status && status.active !== "local" && (
          <div className="k-pile k-espace-haut">
            <h3>{t("exploitation.stockage.copier_titre")}</h3>
            <p className="k-aide">
              {t("exploitation.stockage.copier_aide")}
            </p>
            <div className="k-rangee">
              <Bouton onClick={() => doCopy(true)} disabled={busy}>{t("exploitation.stockage.voir_copie")}</Bouton>
              <Bouton onClick={copierMaintenant} disabled={busy}>{t("exploitation.stockage.copier_maintenant")}</Bouton>
            </div>
            {copy && (
              <p className={copy.echecs ? "k-encadre danger" : "k-aide"} role="status">
                {copy.simulation
                  ? tn("exploitation.stockage.copie_simulation", copy.a_copier)
                  : t("exploitation.stockage.copie_resultat", {
                      copies: tn("exploitation.stockage.n_docs_copies", copy.copies),
                      echecs: tn("exploitation.stockage.n_echecs", copy.echecs),
                      total: copy.a_copier,
                    })}
                {copy.erreurs?.map((e, i) => (
                  <span key={i}> [{e.signature_id ? t("exploitation.stockage.erreur_signature", { id: e.signature_id, detail: e.detail }) : e.detail}]</span>
                ))}
              </p>
            )}
          </div>
        )}
      </section>

      {pj && (
        <section className="card" aria-labelledby="titre-stockage-pj">
          <h2 id="titre-stockage-pj">{t("exploitation.stockage.pj_titre", { emplacement: libelleEmplacement(pj.active) })}</h2>
          <p className="k-aide">
            {t("exploitation.stockage.pj_aide_1")}{" "}<code>KIKAN_ATTACHMENTS_BACKEND</code>{" "}{t("exploitation.stockage.pj_aide_2")}{" "}<code>KIKAN_ATTACHMENTS_*</code>{" "}
            {t("exploitation.stockage.pj_aide_3")}{" "}<strong>{mio(pj.volume_octets)}</strong> / <strong>{mio(pj.plafond_octets)}</strong> ({tn("exploitation.stockage.n_fichiers", pj.total)}).
          </p>
          <Description description={pj.description} />
          {pjPending > 0 && (
            <p className="k-encadre attention k-espace-haut">{tn("exploitation.stockage.pj_attente", pjPending)}</p>
          )}
          <div className="k-rangee k-espace-haut">
            <Bouton onClick={doPjTest} disabled={busy}>{t("exploitation.stockage.pj_tester")}</Bouton>
            <Bouton onClick={doPjSync} disabled={busy || pjPending === 0}>{t("exploitation.stockage.pj_reprendre")}</Bouton>
          </div>
          <ResultatTest test={pjTest} />
          {pjSync && (
            <p className="k-aide k-espace-haut" role="status">
              {t("exploitation.stockage.pj_reprise_resultat", {
                deposes: tn("exploitation.stockage.n_deposes", pjSync.synced),
                echecs: tn("exploitation.stockage.n_echecs", pjSync.failed),
                pending: pjSync.pending,
              })}
            </p>
          )}
        </section>
      )}
    </div>
  );
}

// Etat de la sauvegarde (lecture seule) : l'outil de sauvegarde ecrit son etat, Kikan l'affiche et alerte si elle est ancienne.
function VueSauvegarde() {
  const [s, setS] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => { api.get("/backup/status").then(setS).catch((e) => setErr(errorText(e))); }, []);
  const etat = etatSauvegarde(s);

  return (
    <div>
      <Feedback err={err} />
      {!s && !err && <Loading label={t("exploitation.sauvegarde.chargement")} />}
      {s && (
        <section className="card" aria-labelledby="titre-sauvegarde">
          <div className="k-entete-liste">
            <h2 id="titre-sauvegarde">{t("exploitation.sauvegarde.titre")}</h2>
            <BadgeStatut ton={etat.ton}>{etat.libelle}</BadgeStatut>
          </div>
          {avertissementSauvegarde(s) && (
            <p className="k-encadre danger k-espace-haut" role="alert">{t("exploitation.sauvegarde.avertissement_cle_en_clair")}</p>
          )}
          {!s.configure ? (
            <p className="k-encadre danger k-espace-haut">{s.message}</p>
          ) : (
            <dl className="k-liste-def k-espace-haut">
              <dt>{t("exploitation.sauvegarde.dernier_succes")}</dt>
              <dd>{horodatageUtc(s.dernier_succes)}{s.age_heures != null && ` - ${t("exploitation.sauvegarde.il_y_a_heures", { h: s.age_heures })}`}</dd>
              <dt>{t("exploitation.sauvegarde.fichier")}</dt><dd><span className="k-id k-coupe">{s.fichier || "-"}</span> ({tailleSauvegarde(s.taille)})</dd>
              <dt>{t("exploitation.sauvegarde.destination")}</dt><dd>{s.destination || "-"}</dd>
              <dt>{t("exploitation.sauvegarde.retention")}</dt>
              <dd>{t("exploitation.sauvegarde.retention_valeur", {
                retention: s.retention || "-",
                conserves: s.conserves != null ? tn("exploitation.sauvegarde.n_conservees", s.conserves) : t("exploitation.sauvegarde.conservees_inconnu"),
              })}</dd>
              <dt>{t("exploitation.sauvegarde.duree")}</dt><dd>{s.duree_s != null ? `${s.duree_s} s` : "-"}</dd>
              {s.dernier_echec && (
                <><dt>{t("exploitation.sauvegarde.dernier_echec")}</dt><dd><BadgeStatut ton="danger">{t("exploitation.sauvegarde.badge_echec")}</BadgeStatut> {t("exploitation.sauvegarde.echec_detail", { date: horodatageUtc(s.dernier_echec), message: s.message })}</dd></>
              )}
            </dl>
          )}
          <p className="k-aide k-espace-haut">
            {t("exploitation.sauvegarde.aide_avant", { h: s.seuil_heures })}{" "}
            <strong>{t("exploitation.sauvegarde.aide_gras")}</strong>{t("exploitation.sauvegarde.aide_apres")}
          </p>
        </section>
      )}
    </div>
  );
}
