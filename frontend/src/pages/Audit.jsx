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
import { useAuth } from "../auth.jsx";
import PanneauRecus from "../components/PanneauRecus.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { ligneAuditAlerte } from "../confirmations.js";
import Pagination from "../components/Pagination.jsx";
import { Empty, Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { acteurAudit, filtreActeurAudit } from "../acteurAudit.js";
import { detailAudit, libelleAction } from "../formatAudit.js";
import { t, tn } from "../i18n.js";
import { horodatageAudit } from "../pilotage.js";
import { pagination } from "../tableau.js";
import { useTableau } from "../useTableau.js";

// Colonnes triables. Le journal est append-only et peut compter des milliers d'entrees : tri et pagination se font sur le
// serveur (GET /audit?limit&offset&tri&sens, nombre total dans X-Total-Count), la page ne charge que les lignes affichees.
// "Confirme par" et "Detail" ne sont pas triables. Sans tri choisi : les plus recentes d'abord.
// "Compte" est l'identite technique (api:<jeton> pour un assistant), "Confirme par" la personne qui a valide (lot 0c) ;
// les tentatives refusees et les demandes signalees portent un badge « Alerte » (le mot, pas seulement la couleur).

export default function Audit() {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const colonnesTri = [
    ["ts", t("exploitation.audit.col_date")],
    ["actor", t("exploitation.audit.col_compte")],
    ["action", t("exploitation.audit.col_action")],
    ["status", t("exploitation.audit.col_statut")],
    ["ip", t("exploitation.audit.col_ip")],
  ];
  const colonnesTableau = [
    { cle: "ts", titre: t("exploitation.audit.col_date"), triable: true, rendu: (r) => <span className="chiffres">{horodatageAudit(r.ts)}</span> },
    { cle: "actor", titre: t("exploitation.audit.col_compte"), triable: true, rendu: (r) => <span className="k-id k-coupe-mots">{acteurAudit(r.actor)}</span> },
    { cle: "confirme_par", titre: t("exploitation.audit.col_confirme_par"), rendu: (r) => (r.confirme_par ? <span className="k-id">{r.confirme_par}</span> : "-") },
    {
      cle: "action", titre: t("exploitation.audit.col_action"), triable: true, rendu: (r) => {
        const libelle = libelleAction(r.action);
        return (
          <span className="k-action-audit k-coupe">
            <span>{libelle}{r.target ? ` (${r.target})` : ""}</span>
            {libelle !== r.action && r.action ? <code className="k-action-code">{r.action}</code> : null}
          </span>
        );
      },
    },
    {
      cle: "status", titre: t("exploitation.audit.col_statut"), triable: true, rendu: (r) => (
        <span className="k-badges">{r.status ?? "-"}{ligneAuditAlerte(r) && <BadgeStatut ton="danger">{t("exploitation.audit.badge_alerte")}</BadgeStatut>}</span>
      ),
    },
    { cle: "ip", titre: t("exploitation.audit.col_ip"), triable: true, rendu: (r) => (r.ip ? <span className="k-id">{r.ip}</span> : "-") },
    // Libelle lisible a l'affichage seulement (critere RGAA 13.5) : le format stocke reste brut (chaine d'audit inchangee).
    { cle: "detail", titre: t("exploitation.audit.col_detail"), rendu: (r) => <span className="k-coupe">{detailAudit(r.detail)}</span> },
  ];
  const { tri, sens, taille, page, changerTri, choisirTri, inverserSens, changerTaille, changerPage } = useTableau(params, setParams, colonnesTri);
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
  const demande = useRef(0);

  useEffect(() => {
    if (user.role !== "informatique") return;
    // Une reponse tardive d'une ancienne demande ne doit pas ecraser la plus recente.
    const numero = ++demande.current;
    const p = new URLSearchParams({ limit: String(taille), offset: String((page - 1) * taille) });
    if (compte) p.set("actor", filtreActeurAudit(compte));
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
    return <div><h1>{t("exploitation.audit.titre")}</h1><p className="muted">{t("exploitation.audit.reserve_it")}</p></div>;
  }

  return (
    <div>
      <div className="k-entete-page">
        <h1>{t("exploitation.audit.titre")}</h1>
      </div>
      <Feedback err={err} />
      {/* Lot E3 : le journal chaine relu comme des recus de demandes d'assistant, avec la verification de la chaine. */}
      <PanneauRecus />
      <section className="card" aria-labelledby="titre-filtres-audit">
        <h2 id="titre-filtres-audit">{t("exploitation.audit.filtres_titre")}</h2>
        <form className="k-filtres" onSubmit={filtrer}>
          <Champ libelle={t("exploitation.audit.col_compte")} value={saisieCompte} onChange={(e) => setSaisieCompte(e.target.value)} />
          <Champ libelle={t("exploitation.audit.col_confirme_par")} value={saisieConfirmePar} onChange={(e) => setSaisieConfirmePar(e.target.value)} placeholder={t("exploitation.audit.placeholder_confirme_par")} />
          <Champ libelle={t("exploitation.audit.filtre_action")} value={saisieAction} onChange={(e) => setSaisieAction(e.target.value)} placeholder={t("exploitation.audit.placeholder_action")} />
          <label className="k-case k-filtre-case">
            <input type="checkbox" checked={saisieConfirmees} onChange={(e) => setSaisieConfirmees(e.target.checked)} />
            {t("exploitation.audit.filtre_confirmees")}
          </label>
          <div className="k-filtre-case"><Bouton variante="principal" type="submit">{t("exploitation.audit.filtrer")}</Bouton></div>
        </form>
      </section>
      <section className="card" aria-labelledby="titre-entrees-audit">
        <div className="k-entete-liste">
          <h2 id="titre-entrees-audit">{t("exploitation.audit.entrees_titre")}</h2>
          {rows && <p className="muted" role="status">{tn("exploitation.audit.entrees", total)}</p>}
        </div>
        {rows === null ? <Loading label={t("exploitation.audit.chargement")} />
          : rows.length === 0 ? <Empty title={t("exploitation.audit.vide_titre")} hint={t("exploitation.audit.vide_aide")} />
          : (
          <>
            {/* Sur petit ecran (cartes, sans en-tetes de colonnes) : le tri se choisit ici. */}
            <div className="k-tri-mobile">
              <Champ libelle={t("exploitation.audit.trier_par")} element="select" value={tri} onChange={(e) => choisirTri(e.target.value)}>
                <option value="">{t("exploitation.audit.plus_recentes")}</option>
                {colonnesTri.map(([cle, libelle]) => <option key={cle} value={cle}>{libelle}</option>)}
              </Champ>
              {tri && (
                <Bouton onClick={inverserSens} aria-label={sens === "asc" ? t("exploitation.audit.tri_croissant_aria") : t("exploitation.audit.tri_decroissant_aria")}>
                  <span aria-hidden="true">{sens === "asc" ? "▲ " : "▼ "}</span>{sens === "asc" ? t("exploitation.audit.croissant") : t("exploitation.audit.decroissant")}
                </Bouton>
              )}
            </div>
            <Tableau legende={t("exploitation.audit.legende")} legendeMasquee colonnes={colonnesTableau} lignes={rows} empilable
                     tri={{ tri, sens, onTri: changerTri }} />
            <Pagination pag={pag} taille={taille} objet={t("exploitation.audit.pagination_objet")} objetPluriel={t("exploitation.audit.pagination_objet_pluriel")} onTaille={changerTaille} onPage={changerPage} />
          </>
          )}
      </section>
    </div>
  );
}
