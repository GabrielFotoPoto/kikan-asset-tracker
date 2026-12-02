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
import { useSearchParams } from "react-router-dom";
import { api, errorText } from "../api.js";
import { resumeIntegrite } from "../auditIntegrite.js";
import { useAuth } from "../auth.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { ligneAuditAlerte } from "../confirmations.js";
import Pagination from "../components/Pagination.jsx";
import { Empty, Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { compter } from "../format.js";
import { horodatageAudit } from "../pilotage.js";
import { pagination } from "../tableau.js";
import { useTableau } from "../useTableau.js";

// Colonnes triables. Le journal est append-only et peut compter des milliers d'entrees : tri et pagination se font sur le
// serveur (GET /audit?limit&offset&tri&sens, nombre total dans X-Total-Count), la page ne charge que les lignes affichees.
// "Confirme par" et "Detail" ne sont pas triables. Sans tri choisi : les plus recentes d'abord.
// "Compte" est l'identite technique (api:<jeton> pour un assistant), "Confirme par" la personne qui a valide (lot 0c) ;
// les tentatives refusees et les demandes signalees portent un badge « Alerte » (le mot, pas seulement la couleur).
const COLONNES = [["ts", "Date (UTC)"], ["actor", "Compte"], ["action", "Action"], ["status", "Statut"], ["ip", "IP"]];

const colonnesTableau = [
  { cle: "ts", titre: "Date (UTC)", triable: true, rendu: (r) => <span className="chiffres">{horodatageAudit(r.ts)}</span> },
  { cle: "actor", titre: "Compte", triable: true, rendu: (r) => <span className="k-id k-coupe-mots">{r.actor}</span> },
  { cle: "confirme_par", titre: "Confirmé par", rendu: (r) => (r.confirme_par ? <span className="k-id">{r.confirme_par}</span> : "-") },
  { cle: "action", titre: "Action", triable: true, rendu: (r) => <span className="k-coupe">{r.action}{r.target ? ` (${r.target})` : ""}</span> },
  {
    cle: "status", titre: "Statut", triable: true, rendu: (r) => (
      <span className="k-badges">{r.status ?? "-"}{ligneAuditAlerte(r) && <BadgeStatut ton="danger">Alerte</BadgeStatut>}</span>
    ),
  },
  { cle: "ip", titre: "IP", triable: true, rendu: (r) => (r.ip ? <span className="k-id">{r.ip}</span> : "-") },
  { cle: "detail", titre: "Détail", rendu: (r) => <span className="k-coupe">{r.detail || ""}</span> },
];

export default function Audit() {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const { tri, sens, taille, page, changerTri, choisirTri, inverserSens, changerTaille, changerPage } = useTableau(params, setParams, COLONNES);
  // Filtres appliques (dans l'adresse) ; la saisie en cours reste locale jusqu'au bouton Filtrer ou a Entree.
  const compte = params.get("compte") || "";
  const action = params.get("action") || "";
  const confirmePar = params.get("confirme_par") || "";
  const confirmees = params.get("confirmees") === "1";
  const [saisieCompte, setSaisieCompte] = useState(compte);
  const [saisieAction, setSaisieAction] = useState(action);
  const [saisieConfirmePar, setSaisieConfirmePar] = useState(confirmePar);
  const [saisieConfirmees, setSaisieConfirmees] = useState(confirmees);
  const [rows, setRows] = useState(null);
  const [total, setTotal] = useState(0);
  const [err, setErr] = useState(null);
  const [integrite, setIntegrite] = useState(null);
  const [errIntegrite, setErrIntegrite] = useState(null);
  const [verifEnCours, setVerifEnCours] = useState(false);
  const demande = useRef(0);
  const demandeIntegrite = useRef(0);

  const chargerIntegrite = () => {
    const numero = ++demandeIntegrite.current;
    setVerifEnCours(true);
    api.get("/audit/integrite")
      .then((data) => {
        if (numero === demandeIntegrite.current) {
          setIntegrite(data);
          setErrIntegrite(null);
        }
      })
      .catch((e) => {
        if (numero === demandeIntegrite.current) setErrIntegrite(errorText(e));
      })
      .finally(() => {
        if (numero === demandeIntegrite.current) setVerifEnCours(false);
      });
  };

  useEffect(() => {
    if (user.role !== "informatique") return;
    chargerIntegrite();
  }, [user.role]);

  useEffect(() => {
    if (user.role !== "informatique") return;
    // Une reponse tardive d'une ancienne demande ne doit pas ecraser la plus recente.
    const numero = ++demande.current;
    const p = new URLSearchParams({ limit: String(taille), offset: String((page - 1) * taille) });
    if (compte) p.set("actor", compte);
    if (action) p.set("action", action);
    if (confirmePar) p.set("confirme_par", confirmePar);
    if (confirmees) p.set("confirmees", "true");
    if (tri) { p.set("tri", tri); p.set("sens", sens); }
    api.getPage("/audit?" + p.toString())
      .then(({ data, total: n }) => { if (numero === demande.current) { setRows(data); setTotal(n); setErr(null); } })
      .catch((e) => { if (numero === demande.current) setErr(errorText(e)); });
  }, [user.role, compte, action, confirmePar, confirmees, tri, sens, taille, page]);

  // Page au-dela de la fin (adresse ancienne ou filtre plus etroit) : retour a la derniere page existante.
  const pag = pagination(total, page, taille);
  useEffect(() => {
    if (rows && total > 0 && page > pag.pages) changerPage(pag.pages);
  }, [rows, total, page, taille]);

  const filtrer = (e) => {
    e.preventDefault();
    setParams((prev) => {
      const p = new URLSearchParams(prev);
      const c = saisieCompte.trim();
      const a = saisieAction.trim();
      const cp = saisieConfirmePar.trim();
      if (c) p.set("compte", c); else p.delete("compte");
      if (a) p.set("action", a); else p.delete("action");
      if (cp) p.set("confirme_par", cp); else p.delete("confirme_par");
      if (saisieConfirmees) p.set("confirmees", "1"); else p.delete("confirmees");
      p.delete("page");
      return p;
    }, { replace: true });
  };

  if (user.role !== "informatique") {
    return <div><h1>Journal d'audit</h1><p className="muted">Réservé au rôle informatique.</p></div>;
  }

  const vueIntegrite = resumeIntegrite(integrite);

  return (
    <div>
      <div className="k-entete-page">
        <h1>Journal d'audit</h1>
      </div>
      <Feedback err={err || errIntegrite} />
      <section className={vueIntegrite?.alerte ? "card k-carte-alerte" : "card"} aria-labelledby="titre-integrite-audit">
        <div className="k-entete-liste">
          <div className="k-badges">
            <h2 id="titre-integrite-audit">Intégrité du journal</h2>
            {vueIntegrite && <BadgeStatut ton={vueIntegrite.ton}>{vueIntegrite.libelle}</BadgeStatut>}
          </div>
          <Bouton onClick={chargerIntegrite} disabled={verifEnCours}>
            {verifEnCours ? "Vérification..." : "Revérifier"}
          </Bouton>
        </div>
        {vueIntegrite ? (
          <p className={vueIntegrite.alerte ? "err" : "muted"} role={vueIntegrite.alerte ? "alert" : "status"}>
            {vueIntegrite.detail}{vueIntegrite.siemTexte ? ` - ${vueIntegrite.siemTexte}` : ""}
          </p>
        ) : (
          <p className="muted" role="status">Vérification de la chaîne en cours...</p>
        )}
      </section>
      <section className="card" aria-labelledby="titre-filtres-audit">
        <h2 id="titre-filtres-audit">Filtrer le journal</h2>
        <form className="k-filtres" onSubmit={filtrer}>
          <Champ libelle="Compte" value={saisieCompte} onChange={(e) => setSaisieCompte(e.target.value)} />
          <Champ libelle="Confirmé par" value={saisieConfirmePar} onChange={(e) => setSaisieConfirmePar(e.target.value)} placeholder="compte qui a validé" />
          <Champ libelle="Action (début)" value={saisieAction} onChange={(e) => setSaisieAction(e.target.value)} placeholder="ex. : POST, login" />
          <label className="k-case k-filtre-case">
            <input type="checkbox" checked={saisieConfirmees} onChange={(e) => setSaisieConfirmees(e.target.checked)} />
            Seulement les écritures confirmées
          </label>
          <div className="k-filtre-case"><Bouton variante="principal" type="submit">Filtrer</Bouton></div>
        </form>
      </section>
      <section className="card" aria-labelledby="titre-entrees-audit">
        <div className="k-entete-liste">
          <h2 id="titre-entrees-audit">Entrées</h2>
          {rows && <p className="muted" role="status">{compter(total, "entrée")}</p>}
        </div>
        {rows === null ? <Loading label="Chargement du journal" />
          : rows.length === 0 ? <Empty title="Aucune entrée ne correspond" hint="Vérifiez le compte ou le début de l'action." />
          : (
          <>
            {/* Sur petit ecran (cartes, sans en-tetes de colonnes) : le tri se choisit ici. */}
            <div className="k-tri-mobile">
              <Champ libelle="Trier par" element="select" value={tri} onChange={(e) => choisirTri(e.target.value)}>
                <option value="">Plus récentes d'abord</option>
                {COLONNES.map(([cle, libelle]) => <option key={cle} value={cle}>{libelle}</option>)}
              </Champ>
              {tri && (
                <Bouton onClick={inverserSens} aria-label={sens === "asc" ? "Tri croissant, cliquer pour inverser" : "Tri décroissant, cliquer pour inverser"}>
                  <span aria-hidden="true">{sens === "asc" ? "▲ " : "▼ "}</span>{sens === "asc" ? "Croissant" : "Décroissant"}
                </Bouton>
              )}
            </div>
            <Tableau legende="Journal d'audit, page affichée" legendeMasquee colonnes={colonnesTableau} lignes={rows} empilable
                     tri={{ tri, sens, onTri: changerTri }} />
            <Pagination pag={pag} taille={taille} objet="entrée" onTaille={changerTaille} onPage={changerPage} />
          </>
          )}
      </section>
    </div>
  );
}
