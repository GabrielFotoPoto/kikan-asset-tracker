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
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, champErreur, errorText } from "../api.js";
import { Feedback } from "../components/Notifications.jsx";
import Pagination from "../components/Pagination.jsx";
import { Empty, Loading, useFocusErreur } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { CRITICITE_TICKET_LABELS, formaterDateHeure } from "../format.js";
import { t, tn } from "../i18n.js";
import { dernierePageDepassee, identifiantMateriel, materielPreselectionne, nomMateriel, pageValide, urlListeTickets } from "../support.js";
import { pagination } from "../tableau.js";
import { grouperParType } from "../ticketsMateriel.js";
import { useTableau } from "../useTableau.js";

const FORMULAIRE_VIDE = { nature_code: "", criticite: "moyenne", asset_id: "", titre: "", description: "", signaler_securite: false };

// Portail salarie, Mes tickets : liste de ses tickets (cartes sur telephone), ouverture d'un ticket dans une feuille.
// Le lien « Signaler un problème » de Mon materiel (?nouveau=1&asset=) ouvre la feuille, le materiel deja choisi s'il
// fait partie du materiel affecte au salarie (sinon le parametre est ignore).
export default function MesTickets() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { taille, page, changerTaille, changerPage } = useTableau(searchParams, setSearchParams, []);
  const pageDemandee = pageValide(page);
  const [items, setItems] = useState(null);
  const [total, setTotal] = useState(0);
  const [pageAffichee, setPageAffichee] = useState(pageDemandee);
  const [tailleAffichee, setTailleAffichee] = useState(taille);
  const [tentative, setTentative] = useState(0);
  const [natures, setNatures] = useState([]);
  const [materiel, setMateriel] = useState(null);
  const [err, setErr] = useState(null);
  const [feuilleOuverte, setFeuilleOuverte] = useState(false);
  const [form, setForm] = useState(FORMULAIRE_VIDE);
  const [errFeuille, setErrFeuille] = useState(null);
  const [champErr, setChampErr] = useState(null);
  useFocusErreur(errFeuille, champErr);
  const [envoi, setEnvoi] = useState(false);
  const demande = useRef(0);

  useEffect(() => {
    // Une reponse tardive d'une ancienne demande ne doit pas ecraser la plus recente.
    const numero = ++demande.current;
    api.get(urlListeTickets({ limit: taille, offset: (pageDemandee - 1) * taille }))
      .then((liste) => {
        if (numero !== demande.current) return;
        const n = Number(liste.total) || 0;
        const derniere = dernierePageDepassee(n, pageDemandee, taille);
        if (derniere !== null) {
          changerPage(derniere);
          return;
        }
        setItems(liste.items || []);
        setTotal(n);
        setPageAffichee(pageDemandee);
        setTailleAffichee(taille);
        setErr(null);
      })
      .catch((e) => {
        if (numero !== demande.current) return;
        setErr(errorText(e));
        setItems((x) => x ?? []);
      });
  }, [pageDemandee, taille, tentative]);

  useEffect(() => {
    Promise.all([api.get("/tickets/natures"), api.get("/mon-espace/materiel")])
      .then(([n, m]) => {
        setNatures(n || []);
        setMateriel(m || []);
      })
      .catch(() => {
        setMateriel((x) => x ?? []);
      });
  }, []);

  const allerPage = (n) => {
    if (n === pageDemandee) setTentative((c) => c + 1);
    else changerPage(n);
  };

  const pag = pagination(total, pageAffichee, tailleAffichee);

  const ouvrir = (assetId = "") => { setForm({ ...FORMULAIRE_VIDE, asset_id: assetId }); setErrFeuille(null); setFeuilleOuverte(true); };

  const nouveau = searchParams.get("nouveau");
  const assetParam = searchParams.get("asset");
  useEffect(() => {
    if (nouveau === "1" && materiel !== null) ouvrir(materielPreselectionne(assetParam, materiel));
  }, [nouveau, assetParam, materiel]);

  const fermer = () => {
    setFeuilleOuverte(false);
    setErrFeuille(null);
    if (nouveau) {
      setSearchParams((prev) => {
        const p = new URLSearchParams(prev);
        p.delete("nouveau");
        p.delete("asset");
        return p;
      }, { replace: true });
    }
  };

  const set = (cle) => (e) => setForm((f) => ({ ...f, [cle]: e.target.value }));
  const choisirNature = (e) => {
    const code = e.target.value;
    const nat = natures.find((n) => n.code === code);
    setForm((f) => ({ ...f, nature_code: code, signaler_securite: nat?.signale_securite ? true : f.signaler_securite }));
  };

  const envoyer = async (e) => {
    e.preventDefault();
    if (envoi) return;
    setErrFeuille(null);
    setEnvoi(true);
    try {
      const cree = await api.post("/tickets", {
        nature_code: form.nature_code,
        criticite: form.criticite,
        asset_id: form.asset_id ? Number(form.asset_id) : null,
        titre: form.titre,
        description: form.description || null,
        signaler_securite: form.signaler_securite,
      });
      setFeuilleOuverte(false);
      setSearchParams({});
      navigate(`/mes-tickets/${cree.id}`);
    } catch (ex) {
      setErrFeuille(errorText(ex));
      setChampErr(champErreur(ex));
    } finally {
      setEnvoi(false);
    }
  };

  const colonnes = [
    {
      cle: "objet", titre: t("tickets.portail.colonne.objet"), rendu: (tk) => (
        <div className="k-pile k-serre">
          <Link to={`/mes-tickets/${tk.id}`}><strong>{tk.titre}</strong></Link>
          <span className="muted">{tk.nature_libelle}</span>
        </div>
      ),
    },
    { cle: "reference", titre: t("tickets.portail.colonne.reference"), rendu: (tk) => <span className="k-id">{tk.reference}</span> },
    {
      cle: "statut", titre: t("tickets.portail.colonne.statut"), rendu: (tk) => (
        <span className="k-badges">
          <BadgeStatut domaine="ticket" code={tk.statut} />
          {tk.signalement_securite && <BadgeStatut ton="info">{t("tickets.portail.badge_signalement")}</BadgeStatut>}
        </span>
      ),
    },
    { cle: "maj", titre: t("tickets.portail.colonne.maj"), rendu: (tk) => <span className="chiffres">{formaterDateHeure(tk.maj_publique_le)}</span> },
  ];

  return (
    <div>
      <div className="k-entete-page">
        <h1>{t("tickets.portail.titre")}</h1>
        <Bouton variante="principal" onClick={() => ouvrir()}>{t("tickets.portail.ouvrir_bouton")}</Bouton>
      </div>
      <Feedback err={err} />

      <section className="card" aria-labelledby="titre-mes-tickets">
        <div className="k-entete-liste">
          <h2 id="titre-mes-tickets">{t("tickets.portail.section_titre")}</h2>
          {items && total > 0 && <p className="muted">{tn("tickets.liste.compteur", total)}</p>}
        </div>
        {items === null ? <Loading label={t("tickets.portail.chargement")} />
          : items.length === 0 ? <Empty title={t("tickets.portail.vide_titre")} hint={t("tickets.portail.vide_aide")} />
          : (
            <>
              <Tableau legende={t("tickets.portail.titre")} legendeMasquee colonnes={colonnes} lignes={items} empilable onOuvrir={(tk) => navigate(`/mes-tickets/${tk.id}`)} />
              <Pagination pag={pag} taille={tailleAffichee} objet={t("tickets.pagination.ticket.one")} objetPluriel={t("tickets.pagination.ticket.other")} onTaille={changerTaille} onPage={allerPage} />
            </>
          )}
      </section>

      <Feuille ouverte={feuilleOuverte} onFermer={fermer} titre={t("tickets.portail.feuille_titre")}>
        <form className="k-formulaire k-grille-form" onSubmit={envoyer}>
          <p className="k-aide k-pleine">{t("tickets.portail.feuille_aide")}</p>
          <Champ libelle={t("tickets.portail.champ_nature")} element="select" value={form.nature_code} onChange={choisirNature} required>
            <option value="">{t("tickets.liste.choisir")}</option>
            {natures.map((n) => <option key={n.code} value={n.code}>{n.libelle}</option>)}
          </Champ>
          <Champ libelle={t("tickets.portail.champ_urgence")} element="select" value={form.criticite} onChange={set("criticite")}>
            {Object.entries(CRITICITE_TICKET_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Champ>
          <Champ libelle={t("tickets.portail.champ_materiel")} aide={t("tickets.portail.champ_materiel_aide")} element="select" className="k-pleine"
                 value={form.asset_id} onChange={set("asset_id")}>
            <option value="">{t("tickets.portail.materiel_aucun")}</option>
            {grouperParType(materiel).map((g) => (
              <optgroup key={g.type} label={g.type}>
                {g.actifs.map((a) => <option key={a.id} value={a.id}>{a.type} - {nomMateriel(a)} ({identifiantMateriel(a)})</option>)}
              </optgroup>
            ))}
          </Champ>
          <Champ libelle={t("tickets.portail.champ_objet")} className="k-pleine" value={form.titre} onChange={set("titre")} maxLength={200} required />
          <Champ libelle={t("tickets.portail.champ_description")} element="textarea" rows={3} className="k-pleine" value={form.description} onChange={set("description")} maxLength={5000} />
          <label className="k-case k-pleine">
            <input type="checkbox" checked={form.signaler_securite} onChange={(e) => setForm((f) => ({ ...f, signaler_securite: e.target.checked }))} />
            {t("tickets.portail.case_securite")}
          </label>
          {form.signaler_securite && (
            <p className="k-encadre attention k-pleine">
              {t("tickets.portail.urgence_securite")}
            </p>
          )}
          {errFeuille && <p className="k-msg-erreur k-pleine" role="alert">{`! ${errFeuille}`}</p>}
          <div className="k-rangee fin k-pleine">
            <Bouton onClick={fermer}>{t("commun.annuler")}</Bouton>
            <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={envoi}>{t("tickets.portail.envoyer_ticket")}</Bouton>
          </div>
        </form>
      </Feuille>
    </div>
  );
}
