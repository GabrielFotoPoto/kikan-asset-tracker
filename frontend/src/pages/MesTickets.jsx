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

import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, champErreur, errorText } from "../api.js";
import { Feedback } from "../components/Notifications.jsx";
import { Empty, Loading, useFocusErreur } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { CRITICITE_TICKET_LABELS, compter, formaterDateHeure } from "../format.js";
import { identifiantMateriel, materielPreselectionne, nomMateriel } from "../support.js";
import { grouperParType } from "../ticketsMateriel.js";

const FORMULAIRE_VIDE = { nature_code: "", criticite: "moyenne", asset_id: "", titre: "", description: "", signaler_securite: false };

// Portail salarie, Mes tickets : liste de ses tickets (cartes sur telephone), ouverture d'un ticket dans une feuille.
// Le lien « Signaler un problème » de Mon materiel (?nouveau=1&asset=) ouvre la feuille, le materiel deja choisi s'il
// fait partie du materiel affecte au salarie (sinon le parametre est ignore).
export default function MesTickets() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [items, setItems] = useState(null);
  const [natures, setNatures] = useState([]);
  const [materiel, setMateriel] = useState(null);
  const [err, setErr] = useState(null);
  const [feuilleOuverte, setFeuilleOuverte] = useState(false);
  const [form, setForm] = useState(FORMULAIRE_VIDE);
  const [errFeuille, setErrFeuille] = useState(null);
  const [champErr, setChampErr] = useState(null);
  useFocusErreur(errFeuille, champErr);
  const [envoi, setEnvoi] = useState(false);

  const load = useCallback(async () => {
    try {
      const [t, n, m] = await Promise.all([api.get("/tickets"), api.get("/tickets/natures"), api.get("/mon-espace/materiel")]);
      setItems(t.items || []);
      setNatures(n || []);
      setMateriel(m || []);
    } catch (e) {
      setErr(errorText(e));
      setItems((x) => x ?? []);
      setMateriel((x) => x ?? []);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const ouvrir = (assetId = "") => { setForm({ ...FORMULAIRE_VIDE, asset_id: assetId }); setErrFeuille(null); setFeuilleOuverte(true); };

  const nouveau = searchParams.get("nouveau");
  const assetParam = searchParams.get("asset");
  useEffect(() => {
    if (nouveau === "1" && materiel !== null) ouvrir(materielPreselectionne(assetParam, materiel));
  }, [nouveau, assetParam, materiel]);

  const fermer = () => {
    setFeuilleOuverte(false);
    setErrFeuille(null);
    if (nouveau) setSearchParams({});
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
      cle: "objet", titre: "Objet", rendu: (t) => (
        <div className="k-pile k-serre">
          <Link to={`/mes-tickets/${t.id}`}><strong>{t.titre}</strong></Link>
          <span className="muted">{t.nature_libelle}</span>
        </div>
      ),
    },
    { cle: "reference", titre: "Référence", rendu: (t) => <span className="k-id">{t.reference}</span> },
    {
      cle: "statut", titre: "Statut", rendu: (t) => (
        <span className="k-badges">
          <BadgeStatut domaine="ticket" code={t.statut} />
          {t.signalement_securite && <BadgeStatut ton="info">Signalement de sécurité pris en compte</BadgeStatut>}
        </span>
      ),
    },
    { cle: "maj", titre: "Dernière mise à jour", rendu: (t) => <span className="chiffres">{formaterDateHeure(t.maj_publique_le)}</span> },
  ];

  return (
    <div>
      <div className="k-entete-page">
        <h1>Mes tickets</h1>
        <Bouton variante="principal" onClick={() => ouvrir()}>Ouvrir un ticket…</Bouton>
      </div>
      <Feedback err={err} />

      <section className="card" aria-labelledby="titre-mes-tickets">
        <div className="k-entete-liste">
          <h2 id="titre-mes-tickets">Vos demandes</h2>
          {items && items.length > 0 && <p className="muted">{compter(items.length, "ticket")}</p>}
        </div>
        {items === null ? <Loading label="Chargement de vos tickets" />
          : items.length === 0 ? <Empty title="Vous n'avez aucun ticket pour le moment" hint="Ouvrez un ticket pour signaler un problème ou faire une demande à l'informatique." />
          : <Tableau legende="Mes tickets" legendeMasquee colonnes={colonnes} lignes={items} empilable onOuvrir={(t) => navigate(`/mes-tickets/${t.id}`)} />}
      </section>

      <Feuille ouverte={feuilleOuverte} onFermer={fermer} titre="Ouvrir un ticket">
        <form className="k-formulaire k-grille-form" onSubmit={envoyer}>
          <p className="k-aide k-pleine">Ne saisissez jamais de mot de passe ni de donnée personnelle non nécessaire.</p>
          <Champ libelle="Nature de la demande" element="select" value={form.nature_code} onChange={choisirNature} required>
            <option value="">Choisir…</option>
            {natures.map((n) => <option key={n.code} value={n.code}>{n.libelle}</option>)}
          </Champ>
          <Champ libelle="Urgence ressentie" element="select" value={form.criticite} onChange={set("criticite")}>
            {Object.entries(CRITICITE_TICKET_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Champ>
          <Champ libelle="Matériel concerné" aide="Parmi le matériel qui vous est affecté." element="select" className="k-pleine"
                 value={form.asset_id} onChange={set("asset_id")}>
            <option value="">Aucun matériel en particulier</option>
            {grouperParType(materiel).map((g) => (
              <optgroup key={g.type} label={g.type}>
                {g.actifs.map((a) => <option key={a.id} value={a.id}>{a.type} - {nomMateriel(a)} ({identifiantMateriel(a)})</option>)}
              </optgroup>
            ))}
          </Champ>
          <Champ libelle="Objet" className="k-pleine" value={form.titre} onChange={set("titre")} maxLength={200} required />
          <Champ libelle="Description" element="textarea" rows={3} className="k-pleine" value={form.description} onChange={set("description")} maxLength={5000} />
          <label className="k-case k-pleine">
            <input type="checkbox" checked={form.signaler_securite} onChange={(e) => setForm((f) => ({ ...f, signaler_securite: e.target.checked }))} />
            Cela concerne un événement de sécurité (hameçonnage, perte ou vol, accès suspect…)
          </label>
          {form.signaler_securite && (
            <p className="k-encadre attention k-pleine">
              En cas d'urgence (perte ou vol immédiat, suspicion de compromission), appelez directement l'astreinte informatique. Ne collez aucun mot de passe.
            </p>
          )}
          {errFeuille && <p className="k-msg-erreur k-pleine" role="alert">{`! ${errFeuille}`}</p>}
          <div className="k-rangee fin k-pleine">
            <Bouton onClick={fermer}>Annuler</Bouton>
            <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={envoi}>Envoyer le ticket</Bouton>
          </div>
        </form>
      </Feuille>
    </div>
  );
}
