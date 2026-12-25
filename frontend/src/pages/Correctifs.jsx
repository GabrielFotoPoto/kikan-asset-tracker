/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, errorText } from "../api.js";
import { Feedback } from "../components/Notifications.jsx";
import Pagination from "../components/Pagination.jsx";
import { Empty, Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { formaterDate } from "../format.js";
import { t, tn } from "../i18n.js";
import {
  corpsRechercheTickets, dernierePageDepassee, estTicketCorrectif,
  texteEcheanceCorrectif, tonEcheanceCorrectif,
} from "../support.js";
import { pagination } from "../tableau.js";
import { useTableau } from "../useTableau.js";

// Liste des tickets de suivi de correctif, alimentee par les donnees existantes (/tickets/natures et /tickets/recherche).
export default function Correctifs() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { taille, page: pageDemandee, changerTaille, changerPage } = useTableau(searchParams, setSearchParams, []);
  const [natures, setNatures] = useState(null);
  const [items, setItems] = useState(null);
  const [total, setTotal] = useState(0);
  const [pageAffichee, setPageAffichee] = useState(pageDemandee);
  const [tailleAffichee, setTailleAffichee] = useState(taille);
  const [tentative, setTentative] = useState(0);
  const [err, setErr] = useState(null);
  const demande = useRef(0);

  useEffect(() => {
    api.get("/tickets/natures")
      .then((n) => setNatures(n || []))
      .catch(() => setNatures([]));
  }, []);

  const load = useCallback(async () => {
    if (natures === null) return;
    const numero = ++demande.current;
    const naturesCorrectif = natures.filter((n) => n.suivi_correctif);
    const natureUnique = naturesCorrectif.length === 1 ? naturesCorrectif[0].code : "";
    try {
      const liste = await api.post("/tickets/recherche", corpsRechercheTickets({
        nature: natureUnique, limit: taille, offset: (pageDemandee - 1) * taille,
      }));
      if (numero !== demande.current) return;
      const bruts = liste.items || [];
      const filtres = natureUnique ? bruts : bruts.filter((tk) => estTicketCorrectif(tk, natures));
      const n = natureUnique ? (Number(liste.total) || 0) : filtres.length;
      const derniere = dernierePageDepassee(n, pageDemandee, taille);
      if (derniere !== null) {
        changerPage(derniere);
        return;
      }
      setItems(filtres);
      setTotal(n);
      setPageAffichee(pageDemandee);
      setTailleAffichee(taille);
      setErr(null);
    } catch (e) {
      if (numero !== demande.current) return;
      setErr(errorText(e));
      setItems((x) => x ?? []);
    }
  }, [natures, taille, pageDemandee, tentative]);

  useEffect(() => { load(); }, [load]);

  const actualiser = () => setTentative((c) => c + 1);
  const allerPage = (n) => {
    if (n === pageDemandee) actualiser();
    else changerPage(n);
  };
  const pag = pagination(total, pageAffichee, tailleAffichee);

  const colonnes = [
    { cle: "reference", titre: t("tickets.liste.colonne.reference"), rendu: (tk) => <Link to={`/tickets/${tk.id}`} className="k-id">{tk.reference}</Link> },
    {
      cle: "titre", titre: t("tickets.liste.colonne.titre"), rendu: (tk) => (
        <div className="k-pile k-serre">
          <strong>{tk.titre}</strong>
          <span className="muted">{tk.nature_libelle}</span>
        </div>
      ),
    },
    {
      cle: "importance", titre: t("tickets.correctifs.col_importance"),
      rendu: (tk) => <BadgeStatut domaine="ticket_criticite" code={tk.correctif?.importance_choisie || tk.criticite} />,
    },
    {
      cle: "echeance", titre: t("tickets.correctifs.col_echeance"), rendu: (tk) => {
        const txtCor = texteEcheanceCorrectif(tk.correctif);
        return (
          <div className="k-pile k-serre">
            {txtCor && <BadgeStatut ton={tonEcheanceCorrectif(tk.correctif)}>{txtCor}</BadgeStatut>}
            {tk.correctif?.echeance_le && <span className="muted">{formaterDate(tk.correctif.echeance_le)}</span>}
          </div>
        );
      },
    },
    { cle: "statut", titre: t("tickets.liste.colonne.statut"), rendu: (tk) => <BadgeStatut domaine="ticket" code={tk.statut} /> },
  ];

  return (
    <div>
      <div className="k-entete-page">
        <h1>{t("tickets.correctifs.titre")}</h1>
      </div>
      <Feedback err={err} />
      <section className="card" aria-labelledby="titre-liste-correctifs">
        <div className="k-entete-liste">
          <h2 id="titre-liste-correctifs">{t("tickets.correctifs.titre")}</h2>
          {items && <p className="muted" role="status"><strong>{tn("tickets.liste.compteur", total)}</strong></p>}
        </div>
        {items === null ? <Loading label={t("tickets.correctifs.chargement")} />
          : items.length === 0 ? <Empty title={t("tickets.correctifs.vide_titre")} hint={t("tickets.correctifs.vide_aide")} />
            : (
              <>
                <p className="muted">{t("tickets.correctifs.aide")}</p>
                <Tableau legende={t("tickets.correctifs.titre")} legendeMasquee colonnes={colonnes} lignes={items} empilable
                         onOuvrir={(tk) => navigate(`/tickets/${tk.id}`)} onActualiser={actualiser} />
                <Pagination pag={pag} taille={tailleAffichee} onTaille={changerTaille} onPage={allerPage} />
              </>
            )}
      </section>
    </div>
  );
}
