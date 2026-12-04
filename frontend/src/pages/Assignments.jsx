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

import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api, champErreur, downloadFile, errorText } from "../api.js";
import { canWrite, useAuth } from "../auth.jsx";
import { Feedback } from "../components/Notifications.jsx";
import Pagination from "../components/Pagination.jsx";
import SelectionMateriel from "../components/SelectionMateriel.jsx";
import { Loading, useFocusErreur } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { champsCharte, documentRemise, libelleBesoin, libelleCharte, peutSigner, salariePreselectionne } from "../cycle.js";
import { compter, formaterDateHeure, pluriel } from "../format.js";
import { paginer, trier } from "../tableau.js";
import { useTableau } from "../useTableau.js";

// Colonnes triables (salarie et remise sont calculees plus bas). Sans tri choisi : la remise la plus recente d'abord.
const COLONNES = [["id", "N°"], ["salarie", "Salarié"], ["statut", "Statut"], ["remise", "Remise (signature)"]];

// Remises de materiel : creation dans une feuille (informatique), liste des affectations avec signature et PDF scelle.
// Le lien ?user= (page Besoins, prochaine action d'un parcours) ouvre la feuille, le salarie deja choisi.
export default function Assignments() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const { tri, sens, taille, page, changerTri, choisirTri, inverserSens, changerTaille, changerPage } = useTableau(params, setParams, COLONNES);
  const { user } = useAuth();
  const writable = canWrite(user.role, "remises");
  const [users, setUsers] = useState([]);
  const [stock, setStock] = useState([]);
  const [items, setItems] = useState(null);
  const [policies, setPolicies] = useState([]);
  const [charte, setCharte] = useState("auto");
  const [applicable, setApplicable] = useState(null);
  const [userId, setUserId] = useState("");
  const [besoins, setBesoins] = useState([]);
  const [besoinIds, setBesoinIds] = useState([]);
  const [picked, setPicked] = useState([]);
  const [feuilleOuverte, setFeuilleOuverte] = useState(false);
  const [errFeuille, setErrFeuille] = useState(null);
  const [champErr, setChampErr] = useState(null);
  useFocusErreur(errFeuille, champErr);
  const [envoi, setEnvoi] = useState(false);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const titreListe = useRef(null);

  const load = async () => {
    const [u, s, a, p] = await Promise.all([
      api.get("/users"), api.get("/assets?statut=stock"), api.get("/assignments"), api.get("/policies"),
    ]);
    setUsers(u); setStock(s); setItems(a); setPolicies(p.filter((x) => x.statut === "active"));
  };
  useEffect(() => { load().catch((e) => { setErr(errorText(e)); setItems((x) => x ?? []); }); }, []);

  const ouvrir = (id = "") => {
    setUserId(id); setPicked([]); setCharte("auto"); setErrFeuille(null); setFeuilleOuverte(true);
  };
  const fermer = () => { setFeuilleOuverte(false); setErrFeuille(null); };

  // ?user= est lu une fois les salaries charges, et une seule fois par valeur : recharger la liste apres une creation ne
  // rouvre pas la feuille. Un identifiant invalide ou hors de la portee de l'appelant est ignore sans message.
  const userParam = params.get("user");
  const paramLu = useRef(null);
  useEffect(() => {
    if (!writable || items === null || !userParam || paramLu.current === userParam) return;
    paramLu.current = userParam;
    const id = salariePreselectionne(userParam, users);
    if (id) ouvrir(id);
  }, [userParam, writable, items, users]);

  const userName = (id) => {
    const u = users.find((x) => x.id === id);
    return u ? `${u.prenom} ${u.nom}` : `Salarié n° ${id}`;
  };

  // Date de signature, a defaut date de remise ; "recent" y ajoute l'identifiant pour departager comme avant (plus recent d'abord).
  const lignes = useMemo(() => (items || []).map((a) => {
    const remise = a.date_signature || a.date_remise || "";
    return { ...a, salarie: userName(a.user_id), remise, recent: `${remise}#${String(a.id).padStart(9, "0")}` };
  }), [items, users]);
  const triees = useMemo(() => (tri ? trier(lignes, tri, sens) : trier(lignes, "recent", "desc")), [lignes, tri, sens]);
  const pag = useMemo(() => paginer(triees, page, taille), [triees, page, taille]);

  // Charte qui sera jointe d'office pour le salarie choisi (entite, entites parentes, puis charte globale).
  useEffect(() => {
    const u = users.find((x) => String(x.id) === String(userId));
    if (!u) { setApplicable(null); return; }
    api.get("/policies/applicable" + (u.entite_id ? `?entite_id=${u.entite_id}` : ""))
      .then(setApplicable).catch(() => setApplicable(null));
  }, [userId, users, policies]);

  // Besoins ouverts du salarie choisi : proposes d'office, soldes par cette remise.
  useEffect(() => {
    if (!userId) { setBesoins([]); setBesoinIds([]); return; }
    api.get(`/besoins/ouverts/${userId}`).then((b) => { setBesoins(b); setBesoinIds(b.map((x) => x.id)); })
      .catch(() => { setBesoins([]); setBesoinIds([]); });
  }, [userId]);

  const toggle = (id) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));
  const basculerBesoin = (id) => setBesoinIds((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));

  const create = async (e) => {
    e.preventDefault();
    if (envoi) return;
    setErrFeuille(null); setErr(null); setMsg(null);
    if (!userId || picked.length === 0) { setErrFeuille("Choisissez un salarié et au moins un matériel."); setChampErr(null); return; }
    setEnvoi(true);
    try {
      await api.post("/assignments", {
        user_id: Number(userId), asset_ids: picked, cree_par: "informatique", besoin_ids: besoinIds, ...champsCharte(charte),
      });
      setMsg(besoinIds.length ? `Affectation créée ; ${compter(besoinIds.length, "besoin")} ${pluriel(besoinIds.length, "soldé")}.` : "Affectation créée.");
      fermer();
      await load();
      requestAnimationFrame(() => { if (document.activeElement === document.body) titreListe.current?.focus(); });
    } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); } finally { setEnvoi(false); }
  };

  const colonnes = [
    { cle: "id", titre: "N°", triable: true, rendu: (a) => <span className="k-id">{a.id}</span> },
    { cle: "salarie", titre: "Salarié", triable: true },
    {
      cle: "statut", titre: "Statut", triable: true, rendu: (a) => (
        <>
          <span className="k-badges">
            <BadgeStatut domaine="remise" code={a.statut} />
            {a.type === "echange" && <BadgeStatut ton="info">Échange</BadgeStatut>}
          </span>
          {a.type === "echange" && a.restitues.length > 0 && (
            <div className="muted">
              Restitué : {a.restitues.map((r, i) => (
                <span key={r.id}>{i > 0 && ", "}{r.type ? `${r.type} ` : ""}<span className="k-id">{r.identifiant_interne || r.id}</span></span>
              ))}
            </div>
          )}
        </>
      ),
    },
    {
      cle: "remise", titre: "Remise (signature)", triable: true, rendu: (a) => (a.date_signature
        ? <span className="chiffres">{formaterDateHeure(a.date_signature)}</span>
        : <span className="k-badges"><BadgeStatut ton="attention">Non signée</BadgeStatut><span className="muted chiffres">{formaterDateHeure(a.date_remise)}</span></span>),
    },
    {
      cle: "actions", titre: "Document", classe: "k-actions", rendu: (a) => {
        const doc = documentRemise(a);
        return (
          <div className="k-rangee">
            {peutSigner(a, writable) && <Bouton petit aria-label={`Signer la remise ${a.id}`} onClick={() => navigate(`/signer/remise/${a.id}`)}>Signer</Bouton>}
            <Bouton petit aria-label={`PDF scellé de la remise ${a.id}`} onClick={() => downloadFile(doc.chemin, doc.fichier)}>PDF scellé</Bouton>
          </div>
        );
      },
    },
  ];

  return (
    <div>
      <div className="k-entete-page">
        <h1>Remises de matériel</h1>
        {writable && <Bouton variante="principal" onClick={() => ouvrir()}>Nouvelle remise…</Bouton>}
      </div>
      <Feedback err={err} msg={msg} />

      <section className="card" aria-labelledby="titre-affectations">
        <div className="k-entete-liste">
          <h2 id="titre-affectations" ref={titreListe} tabIndex={-1}>Affectations</h2>
          {items && <p className="muted">{compter(items.length, "affectation")}</p>}
        </div>
        {items === null ? <Loading label="Chargement des remises" /> : (
          <>
            {/* Sur petit ecran, les en-tetes de colonnes sont masques : le tri se choisit ici. */}
            {lignes.length > 0 && (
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
            )}
            <Tableau legende="Affectations, page affichée" legendeMasquee colonnes={colonnes} lignes={pag.tranche} empilable
                     tri={{ tri, sens, onTri: changerTri }} vide="Aucune remise pour l'instant." />
            {lignes.length > 0 && <Pagination pag={pag} taille={taille} objet="affectation" onTaille={changerTaille} onPage={changerPage} />}
          </>
        )}
      </section>

      {writable && (
        <Feuille ouverte={feuilleOuverte} onFermer={fermer} titre="Nouvelle remise">
          <form className="k-formulaire" onSubmit={create}>
            <Champ libelle="Salarié" element="select" value={userId} onChange={(e) => setUserId(e.target.value)} required>
              <option value="">Choisir un salarié</option>
              {users.map((u) => <option key={u.id} value={u.id}>{u.prenom} {u.nom}</option>)}
            </Champ>
            <Champ libelle="Charte jointe" element="select" value={charte} onChange={(e) => setCharte(e.target.value)}
                   aide={charte === "auto" && userId
                     ? (applicable ? `Sera jointe : ${libelleCharte(applicable)}.` : "Aucune charte applicable à ce salarié.")
                     : undefined}>
              <option value="auto">Automatique (charte applicable au salarié)</option>
              <option value="none">Aucune charte</option>
              {policies.map((p) => <option key={p.id} value={p.id}>{libelleCharte(p)}</option>)}
            </Champ>
            {besoins.length > 0 && (
              <fieldset className="k-groupe-cases">
                <legend>Besoins ouverts de ce salarié</legend>
                <p className="k-aide">Les cases cochées seront soldées par cette remise.</p>
                {besoins.map((b) => (
                  <label key={b.id} className="k-case">
                    <input type="checkbox" checked={besoinIds.includes(b.id)} onChange={() => basculerBesoin(b.id)} />
                    <span>{libelleBesoin(b)}</span>
                  </label>
                ))}
              </fieldset>
            )}
            <fieldset className="k-groupe-cases">
              <legend>Matériel en stock à remettre</legend>
              <SelectionMateriel items={stock} choisis={picked} onBasculer={toggle} onVider={() => setPicked([])} />
            </fieldset>
            {errFeuille && <p className="k-msg-erreur" role="alert">{`! ${errFeuille}`}</p>}
            <div className="k-rangee fin">
              <Bouton onClick={fermer}>Annuler</Bouton>
              <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={envoi}>Créer l'affectation</Bouton>
            </div>
          </form>
        </Feuille>
      )}
    </div>
  );
}
