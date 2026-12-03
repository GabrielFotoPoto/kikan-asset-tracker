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
import { compter, pluriel } from "../format.js";
import { descriptionEmplacement, EMPLACEMENTS, etatSauvegarde, horodatageUtc, libelleEmplacement, mio, resultatTest, tailleSauvegarde } from "../pilotage.js";

const VUES = [["stockage", "Stockage"], ["sauvegarde", "Sauvegarde"]];

// Pages jumelles fusionnees en vues (refonte Nuit, lot B5) : une destination « Stockage et sauvegarde » dans l'espace
// Administration. L'ancienne adresse /sauvegarde redirige vers la vue Sauvegarde (App.jsx) ; la vue vit dans l'adresse
// (?vue=sauvegarde), comme les vues des statistiques (?tab=tickets).
export default function StockageSauvegarde() {
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const vue = searchParams.get("vue") === "sauvegarde" ? "sauvegarde" : "stockage";

  if (user.role !== "informatique") {
    return <div><h1>Stockage et sauvegarde</h1><p className="muted">Réservé au rôle informatique.</p></div>;
  }

  const changerVue = (v) => {
    const p = new URLSearchParams(searchParams);
    if (v === "sauvegarde") p.set("vue", "sauvegarde");
    else p.delete("vue");
    setSearchParams(p, { replace: true });
  };

  return (
    <div>
      <div className="k-entete-page">
        <h1>Stockage et sauvegarde</h1>
      </div>
      <Segmente libelle="Vue du stockage et de la sauvegarde" options={VUES} valeur={vue} onChange={changerVue} className="k-vues" />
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
      title: "Copier les documents vers le stockage actif ?",
      message: "Chaque copie est relue et comparée à l'empreinte enregistrée ; rien n'est supprimé de l'ancien emplacement.",
      confirmLabel: "Confirmer la copie",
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
          <h2 id="titre-stockage-actif">Stockage actif : {libelleEmplacement(status.active)}</h2>
          <p className="k-aide">
            Les PDF scellés sont rangés par année (AAAA/). La configuration se fait dans le fichier .env
            du serveur (KIKAN_STORAGE_BACKEND et variables associées), jamais dans l'interface.
          </p>
          {status.documents_seulement && (
            <p className="k-aide">
              Ce service ne reçoit que les <strong>PDF scellés</strong> (remises et restitutions) ; les chartes restent dans le volume local de Kikan.
            </p>
          )}
          <Description description={status.description} />
          <Tableau legende="Documents par emplacement" colonnes={[
            { cle: "emplacement", titre: "Emplacement", rendu: (l) => libelleEmplacement(l.id) },
            { cle: "nombre", titre: "Documents", classe: "k-nombre" },
          ]} lignes={lignesEmplacements} />
          {pending > 0 && (
            <p className="k-encadre attention k-espace-haut">
              {compter(pending, "document")} en attente de dépôt sur le partage ({pluriel(pending, "conservé")} en local).
            </p>
          )}
        </section>
      )}

      <section className="card" aria-labelledby="titre-actions-stockage">
        <h2 id="titre-actions-stockage">Actions</h2>
        <div className="k-rangee">
          <Bouton variante="principal" onClick={doTest} disabled={busy}>Tester la connexion</Bouton>
          <Bouton onClick={doSync} disabled={busy || pending === 0}>Reprendre les dépôts en attente</Bouton>
        </div>
        <ResultatTest test={test} />
        {sync && (
          <p className="k-aide k-espace-haut" role="status">
            Reprise : {sync.synced} {pluriel(sync.synced, "déposé")}, {compter(sync.failed, "échec")} sur {sync.pending} en attente.
            {sync.errors?.map((e, i) => <span key={i} className="k-msg-erreur"> [{e.signature_id || e.attachment_id}: {e.detail}]</span>)}
          </p>
        )}
        {status && status.active !== "local" && (
          <div className="k-pile k-espace-haut">
            <h3>Copier vers le stockage actif</h3>
            <p className="k-aide">
              Copie les documents rangés sur un autre emplacement distant (SMB, WebDAV...) vers le stockage actif. Chaque copie est relue et
              comparée à l'empreinte enregistrée ; rien n'est supprimé de l'ancien emplacement. Les anciens emplacements doivent rester configurés.
            </p>
            <div className="k-rangee">
              <Bouton onClick={() => doCopy(true)} disabled={busy}>Voir ce qui serait copié</Bouton>
              <Bouton onClick={copierMaintenant} disabled={busy}>Copier maintenant…</Bouton>
            </div>
            {copy && (
              <p className={copy.echecs ? "k-encadre danger" : "k-aide"} role="status">
                {copy.simulation ? `Simulation : ${compter(copy.a_copier, "document")} à copier.` : `Copie : ${compter(copy.copies, "document")} ${pluriel(copy.copies, "copié")}, ${compter(copy.echecs, "échec")} sur ${copy.a_copier}.`}
                {copy.erreurs?.map((e, i) => <span key={i}> [{e.signature_id ? `signature ${e.signature_id} : ` : ""}{e.detail}]</span>)}
              </p>
            )}
          </div>
        )}
      </section>

      {pj && (
        <section className="card" aria-labelledby="titre-stockage-pj">
          <h2 id="titre-stockage-pj">Stockage des pièces jointes : {libelleEmplacement(pj.active)}</h2>
          <p className="k-aide">
            Configuré indépendamment par <code>KIKAN_ATTACHMENTS_BACKEND</code> et <code>KIKAN_ATTACHMENTS_*</code> dans le fichier .env
            (local, SMB, WebDAV, SharePoint ou DocuWare). Volume utilisé : <strong>{mio(pj.volume_octets)}</strong> / <strong>{mio(pj.plafond_octets)}</strong> ({compter(pj.total, "fichier")}).
          </p>
          <Description description={pj.description} />
          {pjPending > 0 && (
            <p className="k-encadre attention k-espace-haut">{compter(pjPending, "pièce")} {pluriel(pjPending, "jointe")} en attente de dépôt sur le partage ({pluriel(pjPending, "conservée")} dans le tampon local).</p>
          )}
          <div className="k-rangee k-espace-haut">
            <Bouton onClick={doPjTest} disabled={busy}>Tester la connexion PJ</Bouton>
            <Bouton onClick={doPjSync} disabled={busy || pjPending === 0}>Reprendre les dépôts PJ</Bouton>
          </div>
          <ResultatTest test={pjTest} />
          {pjSync && (
            <p className="k-aide k-espace-haut" role="status">
              Reprise PJ : {pjSync.synced} {pluriel(pjSync.synced, "déposé")}, {compter(pjSync.failed, "échec")} sur {pjSync.pending} en attente.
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
      {!s && !err && <Loading label="Chargement de l'état de la sauvegarde" />}
      {s && (
        <section className="card" aria-labelledby="titre-sauvegarde">
          <div className="k-entete-liste">
            <h2 id="titre-sauvegarde">Dernière sauvegarde</h2>
            <BadgeStatut ton={etat.ton}>{etat.libelle}</BadgeStatut>
          </div>
          {!s.configure ? (
            <p className="k-encadre danger k-espace-haut">{s.message}</p>
          ) : (
            <dl className="k-liste-def k-espace-haut">
              <dt>Dernière sauvegarde réussie</dt>
              <dd>{horodatageUtc(s.dernier_succes)}{s.age_heures != null && ` - il y a ${s.age_heures} h`}</dd>
              <dt>Fichier</dt><dd><span className="k-id k-coupe">{s.fichier || "-"}</span> ({tailleSauvegarde(s.taille)})</dd>
              <dt>Destination</dt><dd>{s.destination || "-"}</dd>
              <dt>Rétention</dt><dd>{s.retention || "-"} ; {s.conserves ?? "-"} {pluriel(s.conserves, "sauvegarde")} {pluriel(s.conserves, "conservée")}</dd>
              <dt>Durée</dt><dd>{s.duree_s != null ? `${s.duree_s} s` : "-"}</dd>
              {s.dernier_echec && (
                <><dt>Dernier échec</dt><dd><BadgeStatut ton="danger">Échec</BadgeStatut> {horodatageUtc(s.dernier_echec)} : {s.message}</dd></>
              )}
            </dl>
          )}
          <p className="k-aide k-espace-haut">
            Alerte si la dernière sauvegarde date de plus de {s.seuil_heures} h ou si la dernière tentative a échoué. Kikan ne lance pas les
            sauvegardes : elles sont planifiées sur le serveur (docs/SAUVEGARDE.md). La clé privée de déchiffrement doit être conservée
            <strong> hors du serveur</strong> : sans elle, aucune sauvegarde ne peut être restaurée.
          </p>
        </section>
      )}
    </div>
  );
}
