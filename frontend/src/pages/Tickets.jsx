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
import BadgeSuspicion from "../components/charte/BadgeSuspicion.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import CarteChiffre from "../components/charte/CarteChiffre.jsx";
import Champ from "../components/charte/Champ.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { useCompteurs } from "../compteurs.jsx";
import { CRITICITE_TICKET_LABELS, STATUT_TICKET_LABELS, compter, libelleCanalTicket } from "../format.js";
import { SUSPICIONS_FILTRE, corpsRechercheTickets, estCampagne, etatSuspicion, filtresSansResultatPossible, identifiantMateriel, libelleMails, nomMateriel, texteCampagnesSecurite } from "../support.js";
import { conserverAssetPourSalarie, listeMaterielProposee, grouperParType } from "../ticketsMateriel.js";

const FORMULAIRE_VIDE = {
  nature_code: "", criticite: "moyenne", user_id: "", asset_id: "", materiel_hors_affectation: false,
  titre: "", description: "", signaler_securite: false,
};

const EXPLICATION_SUSPICION_QUALIFIEE = "Un ticket qualifié (signalé, incident ou sans suite) n'a plus de suspicion : ce filtre ne se combine pas avec un niveau de sécurité.";

const SECURITE = [["signale", "À qualifier (signalé)"], ["incident", "Incident"], ["sans_suite", "Sans suite"], ["aucun", "Ordinaires"]];

// Tickets (informatique) : chiffres du support, filtres, liste navigable au clavier (Entree ouvre la fiche) ; un ticket
// se cree dans une feuille (bouton principal, ou lien ?nouveau=1 de la palette) et la creation ouvre sa fiche.
export default function Tickets() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { recharger: rechargerCompteurs } = useCompteurs();

  const [items, setItems] = useState(null);
  const [total, setTotal] = useState(0);
  const [compteurs, setCompteurs] = useState(null);
  const [natures, setNatures] = useState([]);
  const [users, setUsers] = useState([]);
  const [assets, setAssets] = useState([]);
  const [assetsSalarie, setAssetsSalarie] = useState([]);
  const [err, setErr] = useState(null);
  const [filtres, setFiltres] = useState({ statut: "", nature: "", criticite: "", securite: "", suspicion: "", q: "" });
  const [feuilleOuverte, setFeuilleOuverte] = useState(() => searchParams.get("nouveau") === "1");
  const [form, setForm] = useState(FORMULAIRE_VIDE);
  const [errFeuille, setErrFeuille] = useState(null);
  const [champErr, setChampErr] = useState(null);
  useFocusErreur(errFeuille, champErr);
  const [envoi, setEnvoi] = useState(false);

  useEffect(() => { if (searchParams.get("nouveau") === "1") setFeuilleOuverte(true); }, [searchParams]);

  const load = useCallback(async () => {
    try {
      // POST : le terme cherche (souvent un nom de salarie) reste dans le corps, hors de l'adresse et des journaux d'acces.
      const [liste, cpt] = await Promise.all([api.post("/tickets/recherche", corpsRechercheTickets(filtres)), api.get("/tickets/compteurs")]);
      setItems(liste.items || []);
      setTotal(liste.total || 0);
      setCompteurs(cpt);
    } catch (e) {
      setErr(errorText(e));
      setItems((x) => x ?? []);
    }
  }, [filtres]);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    Promise.all([api.get("/tickets/natures"), api.get("/users?limit=500"), api.get("/assets?limit=500")])
      .then(([n, u, a]) => {
        setNatures(n || []);
        setUsers(Array.isArray(u) ? u : (u.items || []));
        setAssets(Array.isArray(a) ? a : (a.items || []));
      })
      .catch(() => {});
  }, []);

  // Materiel affecte au salarie choisi : la liste proposee s'y limite, sauf « Autre matériel » (ticketsMateriel.js).
  useEffect(() => {
    const demande = form.user_id;
    setAssetsSalarie([]);
    if (!demande) return undefined;
    let annule = false;
    api.get(`/tickets/materiel-salarie/${demande}`)
      .then((rows) => {
        if (annule) return;
        const liste = Array.isArray(rows) ? rows : [];
        setAssetsSalarie(liste);
        setForm((f) => (String(f.user_id) !== String(demande) || f.materiel_hors_affectation
          ? f : { ...f, asset_id: conserverAssetPourSalarie(f.asset_id, liste) }));
      })
      .catch(() => { if (!annule) setAssetsSalarie([]); });
    return () => { annule = true; };
  }, [form.user_id]);

  const filtrer = (cle) => (e) => setFiltres((f) => ({ ...f, [cle]: e.target.value }));
  const set = (cle) => (e) => setForm((f) => ({ ...f, [cle]: e.target.value }));

  const choisirSalarie = (e) => {
    const userId = e.target.value;
    setForm((f) => ({
      ...f, user_id: userId,
      asset_id: f.materiel_hors_affectation ? f.asset_id : "",
      materiel_hors_affectation: userId ? f.materiel_hors_affectation : false,
    }));
  };

  const choisirNature = (e) => {
    const code = e.target.value;
    const nat = natures.find((n) => n.code === code);
    setForm((f) => ({ ...f, nature_code: code, signaler_securite: nat?.signale_securite ? true : f.signaler_securite }));
  };

  const basculerHorsAffectation = (e) => {
    const coche = e.target.checked;
    setForm((f) => ({ ...f, materiel_hors_affectation: coche, asset_id: coche ? f.asset_id : conserverAssetPourSalarie(f.asset_id, assetsSalarie) }));
  };

  const fermer = () => {
    setFeuilleOuverte(false);
    setErrFeuille(null);
    if (searchParams.get("nouveau")) setSearchParams({});
  };
  const ouvrir = () => { setForm(FORMULAIRE_VIDE); setErrFeuille(null); setFeuilleOuverte(true); };

  const creer = async (e) => {
    e.preventDefault();
    if (envoi) return;
    setErrFeuille(null);
    setEnvoi(true);
    try {
      const cree = await api.post("/tickets", {
        nature_code: form.nature_code,
        criticite: form.criticite,
        user_id: form.user_id ? Number(form.user_id) : null,
        asset_id: form.asset_id ? Number(form.asset_id) : null,
        materiel_hors_affectation: Boolean(form.user_id && form.materiel_hors_affectation),
        titre: form.titre,
        description: form.description || null,
        signaler_securite: form.signaler_securite,
      });
      setFeuilleOuverte(false);
      rechargerCompteurs();
      navigate(`/tickets/${cree.id}`);
    } catch (ex) {
      setErrFeuille(errorText(ex));
      setChampErr(champErreur(ex));
    } finally {
      setEnvoi(false);
    }
  };

  const materielPropose = listeMaterielProposee({
    userId: form.user_id, assetsParc: assets, assetsSalarie, horsAffectation: form.materiel_hors_affectation,
  });
  const libelleMateriel = !form.user_id ? "Matériel concerné (tout le parc)"
    : form.materiel_hors_affectation ? "Matériel concerné (tout le parc, hors affectation)" : "Matériel concerné (affecté à ce salarié)";

  const colonnes = [
    { cle: "reference", titre: "Référence", rendu: (t) => <Link to={`/tickets/${t.id}`} className="k-id">{t.reference}</Link> },
    {
      cle: "titre", titre: "Titre et nature", rendu: (t) => (
        <div className="k-pile k-serre">
          <span className="k-badges">
            <strong>{t.titre}</strong>
            {estCampagne(t) && <BadgeStatut ton="info">{libelleMails(t.nb_mails)}</BadgeStatut>}
          </span>
          <span className="muted">{t.nature_libelle} - {libelleCanalTicket(t.canal)}{t.demandeur_verifie ? "" : " (non vérifié)"}</span>
        </div>
      ),
    },
    {
      cle: "salarie", titre: "Salarié et matériel", rendu: (t) => (
        <div className="k-pile k-serre">
          <span>{t.user_nom || <span className="muted">Interne IT</span>}</span>
          {t.materiel_modele && <span className="muted">{t.materiel_marque} {t.materiel_modele}</span>}
        </div>
      ),
    },
    { cle: "criticite", titre: "Criticité", rendu: (t) => <BadgeStatut domaine="ticket_criticite" code={t.criticite} /> },
    {
      cle: "statut", titre: "Statut", rendu: (t) => (
        <span className="k-badges">
          <BadgeStatut domaine="ticket" code={t.statut} />
          {t.hors_delai && <BadgeStatut ton="attention">Hors délai</BadgeStatut>}
        </span>
      ),
    },
    {
      cle: "securite", titre: "Sécurité",
      rendu: (t) => (t.niveau_securite === "aucun" && !etatSuspicion(t) ? "-" : (
        <span className="k-badges">
          {t.niveau_securite !== "aucun" && <BadgeStatut domaine="ticket_securite" code={t.niveau_securite} />}
          <BadgeSuspicion ticket={t} />
        </span>
      )),
    },
  ];

  const filtresActifs = Object.values(filtres).some(Boolean);

  return (
    <div>
      <div className="k-entete-page">
        <h1>Tickets</h1>
        <Bouton variante="principal" onClick={ouvrir}>Nouveau ticket…</Bouton>
      </div>
      <Feedback err={err} />

      {compteurs && (
        <ul className="k-chiffres" aria-label="Chiffres du support">
          <CarteChiffre valeur={compteurs.nouveaux} libelle="Nouveaux" />
          <CarteChiffre valeur={compteurs.en_cours} libelle="En cours" />
          <CarteChiffre valeur={compteurs.en_attente} libelle="En attente" />
          <CarteChiffre valeur={compteurs.securite_a_qualifier} libelle="Sécurité à qualifier"
                        alerte={compteurs.securite_a_qualifier > 0} aide={compteurs.securite_a_qualifier > 0
                          ? ["À qualifier en priorité", texteCampagnesSecurite(compteurs)].filter(Boolean).join(", ") : undefined} />
          <CarteChiffre valeur={compteurs.hors_delai} libelle="Délai cible dépassé"
                        alerte={compteurs.hors_delai > 0} aide={compteurs.hors_delai > 0 ? "Délai de traitement dépassé" : undefined} />
        </ul>
      )}

      <section className="card" aria-label="Recherche et filtres">
        <div className="k-filtres">
          <Champ libelle="Rechercher" type="search" value={filtres.q} onChange={filtrer("q")}
                 placeholder="Référence, titre, salarié" className="k-filtre-large" />
          <Champ libelle="Statut" element="select" value={filtres.statut} onChange={filtrer("statut")}>
            <option value="">Tous</option>
            {Object.entries(STATUT_TICKET_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Champ>
          <Champ libelle="Nature" element="select" value={filtres.nature} onChange={filtrer("nature")}>
            <option value="">Toutes</option>
            {natures.map((n) => <option key={n.code} value={n.code}>{n.libelle}</option>)}
          </Champ>
          <Champ libelle="Criticité" element="select" value={filtres.criticite} onChange={filtrer("criticite")}>
            <option value="">Toutes</option>
            {Object.entries(CRITICITE_TICKET_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Champ>
          <Champ libelle="Sécurité" element="select" value={filtres.securite} onChange={filtrer("securite")}>
            <option value="">Tous</option>
            {SECURITE.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Champ>
          <Champ libelle="Suspicion" element="select" value={filtres.suspicion} onChange={filtrer("suspicion")}>
            <option value="">Toutes</option>
            {SUSPICIONS_FILTRE.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Champ>
        </div>
      </section>

      <section className="card" aria-labelledby="titre-liste-tickets">
        <div className="k-entete-liste">
          <h2 id="titre-liste-tickets">Liste des tickets</h2>
          {items && <p className="muted" role="status"><strong>{compter(total, "ticket")}</strong></p>}
        </div>
        {items === null ? <Loading label="Chargement des tickets" />
          : items.length === 0 ? (
            <Empty title={filtresActifs ? "Aucun ticket ne correspond" : "Aucun ticket"}
                   hint={filtresActifs ? [filtresSansResultatPossible(filtres) && EXPLICATION_SUSPICION_QUALIFIEE, "Retirez un filtre ou modifiez la recherche."].filter(Boolean).join(" ") : "Les tickets créés ici ou depuis le portail salarié apparaîtront ici."} />
          ) : (
            <>
              <p className="muted">Entrée ou un clic ouvre la fiche d'un ticket.</p>
              <Tableau legende="Tickets" legendeMasquee colonnes={colonnes} lignes={items} empilable
                       onOuvrir={(t) => navigate(`/tickets/${t.id}`)} onActualiser={load} />
            </>
          )}
      </section>

      <Feuille ouverte={feuilleOuverte} onFermer={fermer} titre="Nouveau ticket">
        <form className="k-formulaire k-grille-form" onSubmit={creer}>
          <p className="k-aide k-pleine">Ne saisissez ni mot de passe ni donnée personnelle non nécessaire.</p>
          <Champ libelle="Nature" element="select" value={form.nature_code} onChange={choisirNature} required>
            <option value="">Choisir…</option>
            {natures.map((n) => <option key={n.code} value={n.code}>{n.libelle}</option>)}
          </Champ>
          <Champ libelle="Criticité" element="select" value={form.criticite} onChange={set("criticite")}>
            {Object.entries(CRITICITE_TICKET_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Champ>
          <Champ libelle="Salarié" aide="Facultatif : sans salarié, le ticket est interne à l'informatique." element="select"
                 value={form.user_id} onChange={choisirSalarie}>
            <option value="">Aucun (ticket interne)</option>
            {users.map((u) => <option key={u.id} value={u.id}>{u.prenom} {u.nom}{u.matricule ? ` (${u.matricule})` : ""}</option>)}
          </Champ>
          <Champ libelle={libelleMateriel} element="select" value={form.asset_id} onChange={set("asset_id")}>
            <option value="">Aucun matériel</option>
            {grouperParType(materielPropose).map((g) => (
              <optgroup key={g.type} label={g.type}>
                {g.actifs.map((a) => <option key={a.id} value={a.id}>{identifiantMateriel(a)} - {nomMateriel(a)}</option>)}
              </optgroup>
            ))}
          </Champ>
          {form.user_id && (
            <label className="k-case k-pleine">
              <input type="checkbox" checked={form.materiel_hors_affectation} onChange={basculerHorsAffectation} />
              Autre matériel (hors affectation : matériel rendu, en préparation, perte, vol ou partage)
            </label>
          )}
          <Champ libelle="Titre" className="k-pleine" value={form.titre} onChange={set("titre")} maxLength={200} required />
          <Champ libelle="Description" aide="Texte brut." element="textarea" rows={3} className="k-pleine"
                 value={form.description} onChange={set("description")} maxLength={5000} />
          <label className="k-case k-pleine">
            <input type="checkbox" checked={form.signaler_securite} onChange={(e) => setForm((f) => ({ ...f, signaler_securite: e.target.checked }))} />
            Signaler comme événement de sécurité
          </label>
          {errFeuille && <p className="k-msg-erreur k-pleine" role="alert">{`! ${errFeuille}`}</p>}
          <div className="k-rangee fin k-pleine">
            <Bouton onClick={fermer}>Annuler</Bouton>
            <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={envoi}>Créer le ticket</Bouton>
          </div>
        </form>
      </Feuille>
    </div>
  );
}
