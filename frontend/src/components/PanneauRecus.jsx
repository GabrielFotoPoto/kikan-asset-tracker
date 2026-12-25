/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Mistral, Mistral AI).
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
import { api, errorText } from "../api.js";
import { alertesAttente } from "../auditAttente.js";
import { resumeIntegrite } from "../auditIntegrite.js";
import { libelleAction } from "../formatAudit.js";
import { t } from "../i18n.js";
import { horodatageAudit } from "../pilotage.js";
import { etatChaine, phraseChaine, recusDepuis } from "../recus.js";
import { pagination } from "../tableau.js";
import Pagination from "./Pagination.jsx";
import { Empty, Loading, MessageErreur } from "./State.jsx";
import BadgeStatut from "./charte/BadgeStatut.jsx";
import Bouton from "./charte/Bouton.jsx";
import { IconeEtat } from "./charte/PastilleEtat.jsx";
import Tableau from "./charte/Tableau.jsx";

// Panneau « Reçus » (lot E3) : le journal d'audit chaine, relu comme des recus lisibles pour les demandes d'assistant.
// Aucune donnee nouvelle et aucun endpoint : GET /audit?assistant=true rend les lignes du jeton (`api:<nom>`) et la suite
// d'une demande preparee (cycle `confirmation_*`) ; GET /audit/integrite rend l'etat de la chaine. Reserve au role
// informatique par la page qui l'affiche (Journal d'audit) et par le serveur (require_roles sur /audit).
// Reutilisable tel quel dans une autre page (lot E1) : il ne depend d'aucune propriete.
const TAILLE_PAGE = 20;

function construireColonnes() {
  return [
    {
      cle: "demande",
      titre: t("exploitation.recus.col_demande"),
      rendu: (r) => {
        const libelle = libelleAction(r.action);
        return (
          <span className="k-recu-demande">
            <b>{r.type}</b>
            <span className="k-recu-sous">
              {libelle}{r.cible ? ` (${r.cible})` : ""} - {r.acteur}
              {libelle !== r.action && r.action ? <code className="k-action-code">{r.action}</code> : null}
            </span>
          </span>
        );
      },
    },
    { cle: "resultat", titre: t("exploitation.recus.col_resultat"), rendu: (r) => <BadgeStatut ton={r.ton}>{r.libelle}</BadgeStatut> },
    { cle: "date", titre: t("exploitation.recus.col_date"), rendu: (r) => <span className="k-id">{horodatageAudit(r.ts)}</span> },
    {
      cle: "empreinte",
      titre: t("exploitation.recus.col_empreinte"),
      rendu: (r) => (
        <span className="k-recu-empreinte">
          {r.empreinte}
          <span className="k-recu-sous">{t("exploitation.recus.precedent", { empreinte: r.empreintePrecedente })}</span>
        </span>
      ),
    },
  ];
}

export default function PanneauRecus() {
  const [recus, setRecus] = useState(null);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [taille, setTaille] = useState(TAILLE_PAGE);
  const [err, setErr] = useState(null);
  const [integrite, setIntegrite] = useState(null);
  const [integriteIndisponible, setIntegriteIndisponible] = useState(false);
  const [verification, setVerification] = useState(false);
  const demande = useRef(0);
  const demandeIntegrite = useRef(0);

  const verifierChaine = () => {
    const numero = ++demandeIntegrite.current;
    setVerification(true);
    api.get("/audit/integrite")
      .then((data) => {
        if (numero !== demandeIntegrite.current) return;
        setIntegrite(data);
        setIntegriteIndisponible(false);
      })
      .catch(() => { if (numero === demandeIntegrite.current) setIntegriteIndisponible(true); })
      .finally(() => { if (numero === demandeIntegrite.current) setVerification(false); });
  };

  useEffect(() => { verifierChaine(); }, []);

  useEffect(() => {
    // Une reponse tardive d'une ancienne demande ne doit pas ecraser la plus recente.
    const numero = ++demande.current;
    const p = new URLSearchParams({ assistant: "true", limit: String(taille), offset: String((page - 1) * taille) });
    api.getPage("/audit?" + p.toString())
      .then(({ data, total: n }) => {
        if (numero !== demande.current) return;
        setRecus(data);
        setTotal(n);
        setErr(null);
      })
      .catch((e) => { if (numero === demande.current) setErr(errorText(e)); });
  }, [page, taille]);

  const pag = pagination(total, page, taille);
  useEffect(() => {
    // Page au-dela de la fin (purge du journal, nouveau filtre) : retour a la derniere page existante.
    if (recus && total > 0 && page > pag.pages) setPage(pag.pages);
  }, [recus, total, page, taille]);

  const vue = resumeIntegrite(integrite);
  const etat = etatChaine(vue);
  const lignes = recusDepuis(recus);
  const colonnes = construireColonnes();

  return (
    <section className="card" aria-labelledby="titre-recus-assistant">
      <div className="k-entete-liste k-entete-recus">
        <div>
          <h2 id="titre-recus-assistant">{t("exploitation.recus.titre")}</h2>
          <p className="k-recu-phrase">{t("exploitation.recus.phrase")}</p>
        </div>
        <Bouton onClick={verifierChaine} disabled={verification}>
          {verification ? t("exploitation.recus.verification_en_cours") : t("exploitation.recus.verifier_chaine")}
        </Bouton>
      </div>

      {/* Un etat ancien ne doit pas passer pour l'etat actuel : sur echec, ni chaine ni bandeaux. */}
      {integriteIndisponible ? (
        <MessageErreur>{t("exploitation.attente.indisponible")}</MessageErreur>
      ) : etat ? (
        <>
          <p className="k-recu-chaine">
            <BadgeStatut ton={etat.ton}>
              <IconeEtat nom={etat.icone} />
              {etat.mot}
            </BadgeStatut>
            <span className="muted" role={etat.alerte ? "alert" : undefined}>{phraseChaine(vue)}</span>
          </p>
          {alertesAttente(integrite.attente).map((b) => (
            <div key={b.cle} className={`k-encadre k-alerte-attente ${b.ton}`} role={b.role}>
              <strong><span aria-hidden="true">{b.ton === "danger" ? "⚠ " : "ⓘ "}</span>{b.titre}</strong>
              <p>{b.texte}</p>
              <p className="k-alerte-a-faire">{b.aFaire}</p>
              {b.note && <p>{b.note}</p>}
            </div>
          ))}
        </>
      ) : (
        <p className="muted" role="status">{t("exploitation.recus.verification_chaine")}</p>
      )}

      <h3 className="k-recu-soustitre">{t("exploitation.recus.sous_titre")}</h3>
      <p className="muted k-recu-note">{t("exploitation.recus.note")}</p>
      <MessageErreur>{err}</MessageErreur>
      {recus === null ? <Loading label={t("exploitation.recus.chargement")} />
        : recus.length === 0 ? (
          <Empty illustration="recu" title={t("exploitation.recus.vide_titre")}
                 hint={t("exploitation.recus.vide_aide")} />
        ) : (
          <>
            <Tableau legende={t("exploitation.recus.legende")} legendeMasquee colonnes={colonnes}
                     lignes={lignes} cleLigne={(l) => l.id} empilable />
            <Pagination pag={pag} taille={taille} objet={t("exploitation.recus.pagination_objet")}
                        objetPluriel={t("exploitation.recus.pagination_objet_pluriel")} onPage={setPage}
                        onTaille={(n) => { setTaille(n); setPage(1); }} />
          </>
        )}
    </section>
  );
}
