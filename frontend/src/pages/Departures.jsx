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
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, champErreur, errorText } from "../api.js";
import { canWrite, useAuth } from "../auth.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { Empty, Loading, useFocusErreur } from "../components/State.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { descriptionMateriel } from "../cycle.js";
import { compter, formaterDate } from "../format.js";
import { voitServiceEtDates } from "../lectureMinimisee.js";

// Sorties et restitutions : declaration d'un depart dans une feuille (RH ou informatique), puis liste des departs en cours
// avec le materiel a recuperer. Le lien ?user= (prochaine action d'un parcours) ouvre la feuille, le salarie deja choisi.
export default function Departures() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const { user } = useAuth();
  const writable = canWrite(user.role, "users"); // RH ou informatique
  const avecDate = voitServiceEtDates(user.role);  // le role lecture ne recoit pas la date de sortie (GET /users)
  const [users, setUsers] = useState(null);
  const [holdings, setHoldings] = useState({});
  const [depId, setDepId] = useState("");
  const [depDate, setDepDate] = useState("");
  const [feuilleOuverte, setFeuilleOuverte] = useState(false);
  const [errFeuille, setErrFeuille] = useState(null);
  const [champErr, setChampErr] = useState(null);
  useFocusErreur(errFeuille, champErr);
  const [envoi, setEnvoi] = useState(false);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);

  const load = async () => {
    const tous = await api.get("/users");
    const enDepart = tous.filter((u) => u.statut === "en_depart");
    const h = {};
    await Promise.all(enDepart.map(async (u) => { h[u.id] = await api.get(`/lifecycle/holdings/${u.id}`); }));
    setHoldings(h);
    setUsers(tous);
  };
  useEffect(() => { load().catch((e) => { setErr(errorText(e)); setUsers((x) => x ?? []); }); }, []);

  const ouvrir = (id = "") => { setDepId(id); setDepDate(""); setErrFeuille(null); setFeuilleOuverte(true); };
  const fermer = () => { setFeuilleOuverte(false); setErrFeuille(null); };

  const userParam = params.get("user");
  useEffect(() => { if (userParam && writable) ouvrir(userParam); }, [userParam, writable]);

  const actifs = (users || []).filter((u) => u.statut === "actif" || u.statut === "prevu");
  const partants = (users || []).filter((u) => u.statut === "en_depart");

  const declarer = async (e) => {
    e.preventDefault();
    if (envoi) return;
    setErrFeuille(null); setErr(null); setMsg(null);
    if (!depId || !depDate) { setErrFeuille("Choisissez un salarié et une date de sortie."); setChampErr(null); return; }
    setEnvoi(true);
    try {
      const r = await api.post(`/lifecycle/depart/${depId}`, { date_sortie: depDate });
      setMsg(`Départ enregistré. Matériel à récupérer : ${r.materiel_a_recuperer.length}.`);
      fermer();
      await load();
    } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); } finally { setEnvoi(false); }
  };

  const colonnes = [
    { cle: "salarie", titre: "Salarié", rendu: (u) => `${u.prenom} ${u.nom}` },
    avecDate && { cle: "date_sortie", titre: "Date de sortie", rendu: (u) => <span className="chiffres">{formaterDate(u.date_sortie)}</span> },
    {
      cle: "materiel", titre: "Matériel détenu", rendu: (u) => {
        const detenu = holdings[u.id] || [];
        if (detenu.length === 0) return <span className="muted">Tout est rendu</span>;
        return (
          <ul className="k-liste-nue">
            {detenu.map((a) => (
              <li key={a.id}>{descriptionMateriel(a)} <span className="k-id muted">{a.numero_serie || a.identifiant_interne}</span></li>
            ))}
          </ul>
        );
      },
    },
    {
      cle: "actions", titre: "Actions", classe: "k-actions", rendu: (u) => (
        <div className="k-rangee">
          <Link to={`/depart/${u.id}`} className="k-btn k-btn-secondaire k-btn-petit">Suivre le parcours</Link>
          {writable && (holdings[u.id] || []).length > 0 &&
            <Bouton petit onClick={() => navigate(`/signer/restitution/${u.id}`)}>Restituer et signer</Bouton>}
        </div>
      ),
    },
  ].filter(Boolean);

  return (
    <div>
      <div className="k-entete-page">
        <h1>Sorties et restitutions</h1>
        {writable && <Bouton variante="principal" onClick={() => ouvrir()}>Déclarer un départ…</Bouton>}
      </div>
      <Feedback err={err} msg={msg} />

      <section className="card" aria-labelledby="titre-departs">
        <div className="k-entete-liste">
          <h2 id="titre-departs">Départs en cours - matériel à récupérer</h2>
          {users && <p className="muted">{compter(partants.length, "départ")}</p>}
        </div>
        {users === null ? <Loading label="Chargement des départs" />
          : partants.length === 0 ? <Empty title="Aucun départ en cours" hint="Les départs déclarés apparaîtront ici avec le matériel à récupérer." />
          : <Tableau legende="Départs en cours" legendeMasquee colonnes={colonnes} lignes={partants} empilable />}
      </section>

      {writable && (
        <Feuille ouverte={feuilleOuverte} onFermer={fermer} titre="Déclarer un départ">
          <form className="k-formulaire" onSubmit={declarer}>
            <Champ libelle="Salarié" element="select" value={depId} onChange={(e) => setDepId(e.target.value)} required>
              <option value="">Choisir un salarié</option>
              {actifs.map((u) => <option key={u.id} value={u.id}>{u.prenom} {u.nom}</option>)}
            </Champ>
            <Champ libelle="Date de sortie" type="date" value={depDate} onChange={(e) => setDepDate(e.target.value)} required />
            <p className="muted">Le salarié passe « En départ » ; des rappels préviennent avant la date, puis si du matériel n'est pas revenu.</p>
            {errFeuille && <p className="k-msg-erreur" role="alert">{`! ${errFeuille}`}</p>}
            <div className="k-rangee fin">
              <Bouton onClick={fermer}>Annuler</Bouton>
              <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={envoi}>Enregistrer le départ</Bouton>
            </div>
          </form>
        </Feuille>
      )}
    </div>
  );
}
