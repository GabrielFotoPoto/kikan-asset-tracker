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
import { phraseCompteADesactiver, tonDuBandeau } from "../comptesADesactiver.js";
import { descriptionMateriel } from "../cycle.js";
import { formaterDate } from "../format.js";
import { t, tn } from "../i18n.js";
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
  const [comptes, setComptes] = useState([]);   // comptes a desactiver (informatique seule)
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
    if (user.role === "informatique") setComptes(await api.get("/lifecycle/comptes-a-desactiver"));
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
    if (!depId || !depDate) { setErrFeuille(t("parcours.sorties.erreur_requis")); setChampErr(null); return; }
    setEnvoi(true);
    try {
      const r = await api.post(`/lifecycle/depart/${depId}`, { date_sortie: depDate });
      setMsg(t("parcours.sorties.msg_enregistre", { n: r.materiel_a_recuperer.length }));
      fermer();
      await load();
    } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); } finally { setEnvoi(false); }
  };

  const colonnes = [
    { cle: "salarie", titre: t("parcours.sorties.colonne.salarie"), rendu: (u) => `${u.prenom} ${u.nom}` },
    avecDate && { cle: "date_sortie", titre: t("parcours.sorties.colonne.date_sortie"), rendu: (u) => <span className="chiffres">{formaterDate(u.date_sortie)}</span> },
    {
      cle: "materiel", titre: t("parcours.sorties.colonne.materiel"), rendu: (u) => {
        const detenu = holdings[u.id] || [];
        if (detenu.length === 0) return <span className="muted">{t("parcours.sorties.tout_rendu")}</span>;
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
      cle: "actions", titre: t("parcours.sorties.colonne.actions"), classe: "k-actions", rendu: (u) => (
        <div className="k-rangee">
          <Link to={`/depart/${u.id}`} className="k-btn k-btn-secondaire k-btn-petit">{t("parcours.sorties.suivre_parcours")}</Link>
          {writable && (holdings[u.id] || []).length > 0 &&
            <Bouton petit onClick={() => navigate(`/signer/restitution/${u.id}`)}>{t("parcours.sorties.restituer_signer")}</Bouton>}
        </div>
      ),
    },
  ].filter(Boolean);

  return (
    <div>
      <div className="k-entete-page">
        <h1>{t("parcours.sorties.titre")}</h1>
        {writable && <Bouton variante="principal" onClick={() => ouvrir()}>{t("parcours.sorties.declarer_bouton")}</Bouton>}
      </div>
      <Feedback err={err} msg={msg} />

      {comptes.length > 0 && (
        <div className={`${tonDuBandeau(comptes)} k-comptes-depart k-marge-bas`} role="status">
          <ul className={`k-liste-nue${comptes.length > 1 ? " k-plusieurs" : ""}`}>
            {comptes.map((c) => <li key={`${c.compte_id}-${c.user_id}`}>{phraseCompteADesactiver(c)}</li>)}
          </ul>
          <Link to="/comptes">{t("parcours.sorties.compte.ouvrir_comptes")}</Link>
        </div>
      )}

      <section className="card" aria-labelledby="titre-departs">
        <div className="k-entete-liste">
          <h2 id="titre-departs">{t("parcours.sorties.section_titre")}</h2>
          {users && <p className="muted">{tn("parcours.sorties.compteur", partants.length)}</p>}
        </div>
        {users === null ? <Loading label={t("parcours.sorties.chargement")} />
          : partants.length === 0 ? <Empty title={t("parcours.sorties.vide_titre")} hint={t("parcours.sorties.vide_aide")} />
          : <Tableau legende={t("parcours.sorties.legende")} legendeMasquee colonnes={colonnes} lignes={partants} empilable />}
      </section>

      {writable && (
        <Feuille ouverte={feuilleOuverte} onFermer={fermer} titre={t("parcours.sorties.feuille_titre")}>
          <form className="k-formulaire" onSubmit={declarer}>
            <Champ libelle={t("parcours.sorties.champ_salarie")} element="select" value={depId} onChange={(e) => setDepId(e.target.value)} required>
              <option value="">{t("parcours.sorties.choisir_salarie")}</option>
              {actifs.map((u) => <option key={u.id} value={u.id}>{u.prenom} {u.nom}</option>)}
            </Champ>
            <Champ libelle={t("parcours.sorties.champ_date")} type="date" value={depDate} onChange={(e) => setDepDate(e.target.value)} required />
            <p className="muted">{t("parcours.sorties.aide_declaration")}</p>
            {errFeuille && <p className="k-msg-erreur" role="alert">{`! ${errFeuille}`}</p>}
            <div className="k-rangee fin">
              <Bouton onClick={fermer}>{t("commun.annuler")}</Bouton>
              <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={envoi}>{t("parcours.sorties.enregistrer")}</Bouton>
            </div>
          </form>
        </Feuille>
      )}
    </div>
  );
}
