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
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { api, errorText } from "../api.js";
import { acronymePropose } from "../translitteration.js";
import { canWrite, useAuth } from "../auth.jsx";
import Autocomplete from "../components/Autocomplete.jsx";
import { libellePoste, optionsPoste } from "../postes.js";
import DemandePoste from "../components/DemandePoste.jsx";
import ConfirmButton from "../components/ConfirmButton.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import Pagination from "../components/Pagination.jsx";
import ThTri from "../components/ThTri.jsx";
import { filtrerSalaries } from "../rechercheSalaries.js";
import { basculerId, cocherListe, paginer, touteCochee, trier } from "../tableau.js";
import { useTableau } from "../useTableau.js";

// Le depart (en_depart, sorti) se declare depuis la page Sorties, avec restitution du materiel.
const STATUTS = ["prevu", "actif"];
const empty = { matricule: "", acronyme: "", nom: "", prenom: "", entite_id: "", service: "", code_poste: "", email: "", statut: "actif", date_arrivee: "", date_sortie: "" };

const cle = (v) => (v || "").trim().toLowerCase();
// Colonnes triables : "nom_tri" (nom puis prenom) et "filiale" sont calculees plus bas. Sans tri choisi : les derniers ajoutes d'abord.
const COLONNES = [["matricule", "Matricule"], ["nom_tri", "Nom"], ["filiale", "Filiale"], ["service", "Service"], ["poste", "Poste"], ["statut", "Statut"], ["date_arrivee", "Arrivée"]];

export default function Users() {
  const { user } = useAuth();
  const confirm = useConfirm();
  const writable = canWrite(user.role, "users");
  const canDelete = user.role === "informatique";
  const [items, setItems] = useState([]);
  const [entites, setEntites] = useState([]);
  const [services, setServices] = useState([]);
  const [postes, setPostes] = useState([]);           // liste fermee (Parametrage > Postes), desactives compris
  const [filtrePoste, setFiltrePoste] = useState("");
  const [demandePoste, setDemandePoste] = useState(false);  // fenetre « Demander un nouveau poste »
  const [form, setForm] = useState(empty);
  const [editing, setEditing] = useState(null);
  const premierChamp = useRef(null);
  // La palette Ctrl K mene ici avec le salarie cherche deja filtre, par l'etat de navigation (pas de nom dans l'adresse) ;
  // ?q= reste accepte pour les liens existants.
  const [params, setParams] = useSearchParams();
  const etatNavigation = useLocation().state;
  const { tri, sens, taille, page, setParam, changerTri, changerTaille, changerPage } = useTableau(params, setParams, COLONNES);
  const qAdresse = params.get("q") ?? etatNavigation?.q ?? null;
  const [q, setQ] = useState(qAdresse || "");
  useEffect(() => { if (qAdresse !== null) setQ(qAdresse); }, [qAdresse]);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const [choix, setChoix] = useState([]);      // categories de besoin actives, avec leurs gammes
  const [besoins, setBesoins] = useState({});   // souhaits coches : { categorie: gamme choisie ("" = non precisee) }

  const load = () => api.get("/users").then(setItems).catch((e) => setErr(errorText(e)));
  useEffect(() => { api.get("/entites").then(setEntites); }, []);
  useEffect(() => { api.get("/besoins/choix").then(setChoix).catch(() => {}); }, []);
  useEffect(() => { api.get("/users/catalogue/services").then(setServices).catch(() => {}); }, [items]);
  useEffect(() => { api.get("/postes").then(setPostes).catch(() => {}); }, [items]);
  useEffect(() => { load(); }, []);

  const entiteNom = (id) => entites.find((e) => e.id === id)?.nom || "-";
  // Recherche, tri puis decoupage en pages, dans le navigateur : seules les lignes de la page affichee sont rendues.
  const lignes = useMemo(() => filtrerSalaries(items, q).map((u) => ({
    ...u, nom_tri: `${u.nom || ""} ${u.prenom || ""}`.trim(), filiale: entites.find((e) => e.id === u.entite_id)?.nom || "",
    poste: libellePoste(postes, u.code_poste),
  })), [items, q, entites, postes]);
  const triees = useMemo(() => (tri ? trier(lignes, tri, sens) : trier(lignes, "id", "desc")), [lignes, tri, sens]);
  const pag = useMemo(() => paginer(triees, page, taille), [triees, page, taille]);
  const locked = editing && ["en_depart", "sorti"].includes(editing.statut);

  const startEdit = (u) => {
    setEditing(u);
    setForm({
      matricule: u.matricule || "", acronyme: u.acronyme || "", nom: u.nom, prenom: u.prenom, entite_id: u.entite_id ?? "",
      service: u.service || "", code_poste: u.code_poste || "", email: u.email || "", statut: u.statut,
      date_arrivee: u.date_arrivee || "", date_sortie: u.date_sortie || "",
    });
    setFiltrePoste("");
    setErr(null); setMsg(null);
    // Le focus suit le defilement : au clavier, on arrive dans le formulaire au lieu de rester sur la ligne du tableau.
    requestAnimationFrame(() => { premierChamp.current?.scrollIntoView({ block: "center" }); premierChamp.current?.focus(); });
  };
  const cancel = () => { setEditing(null); setForm(empty); setBesoins({}); setFiltrePoste(""); setErr(null); };
  const toggleBesoin = (t) => setBesoins((cur) => {
    if (t in cur) { const { [t]: _retire, ...reste } = cur; return reste; }
    return { ...cur, [t]: "" };
  });

  const submit = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    const payload = {
      ...form,
      entite_id: form.entite_id ? Number(form.entite_id) : null,
      date_arrivee: form.date_arrivee || null,
      date_sortie: form.date_sortie || null,
      matricule: form.matricule || null,
      acronyme: form.acronyme || null,
      service: form.service || null,
      code_poste: form.code_poste || null,
      email: form.email || null,
    };
    try {
      if (editing) {
        await api.put(`/users/${editing.id}`, payload);
        cancel();
        setMsg(`Fiche de ${form.prenom} ${form.nom} modifiée.`);
      } else {
        const homonyme = items.find((u) => cle(u.nom) === cle(form.nom) && cle(u.prenom) === cle(form.prenom));
        if (homonyme && !(await confirm({
          title: "Un salarié du même nom existe déjà",
          message: `${homonyme.prenom} ${homonyme.nom} existe déjà (${entiteNom(homonyme.entite_id)}). Créer quand même ? Dans ce cas, pensez à différencier l'acronyme.`,
          confirmLabel: "Créer quand même",
        }))) return;
        const created = await api.post("/users", payload);
        const failed = [];
        const souhaits = Object.entries(besoins);
        for (const [type, gamme] of souhaits) {
          try { await api.post("/besoins", { user_id: created.id, type, gamme: gamme || null }); } catch { failed.push(type); }
        }
        const ok = souhaits.length - failed.length;
        cancel();
        setMsg(`${form.prenom} ${form.nom} ajouté${ok ? `, ${ok} souhait(s) de matériel enregistré(s)` : ""}.`);
        if (failed.length) setErr(`Souhait non enregistré (${failed.join(", ")}) : à signaler à l'informatique.`);
      }
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const remove = async (u) => {
    setErr(null); setMsg(null);
    try {
      await api.del(`/users/${u.id}`);
      setMsg(`Fiche de ${u.prenom} ${u.nom} supprimée.`);
      if (editing && editing.id === u.id) cancel();
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  // Selection multiple (informatique) : survit au changement de page et de tri.
  // La suppression passe toujours par un apercu (simulation) qui liste ce qui serait supprime ou refuse.
  const [sel, setSel] = useState(() => new Set());
  const [lotBusy, setLotBusy] = useState(false);
  const [portailRes, setPortailRes] = useState(null);
  const basculer = (id) => setSel((cur) => basculerId(cur, id));
  const cocher = (liste, valeur) => setSel((cur) => cocherListe(cur, liste, valeur));
  const creerComptePortail = async (u) => {
    setErr(null); setMsg(null); setPortailRes(null);
    try {
      const r = await api.post(`/users/${u.id}/compte-demandeur`, { mode: "mot_de_passe" });
      setPortailRes({ crees: [r], ignores: [] });
      setMsg(`Compte portail créé pour ${u.prenom} ${u.nom}.`);
    } catch (ex) { setErr(errorText(ex)); }
  };
  const creerComptesPortailLot = async () => {
    setErr(null); setMsg(null); setLotBusy(true); setPortailRes(null);
    try {
      const r = await api.post("/users/comptes-demandeurs-lot", { ids: [...sel], mode: "mot_de_passe" });
      setPortailRes(r);
      setMsg(`${r.crees.length} compte(s) portail créé(s)${r.ignores.length ? `, ${r.ignores.length} ignoré(s)` : ""}.`);
      setSel(new Set());
    } catch (ex) { setErr(errorText(ex)); } finally { setLotBusy(false); }
  };
  // Suppression en lot : apercu (simulation) puis fenetre de confirmation commune avant d'agir.
  const supprimerLot = async () => {
    setErr(null); setMsg(null); setLotBusy(true);
    try {
      const apercu = await api.post("/users/suppression-lot", { ids: [...sel], simulation: true });
      if (apercu.supprimes.length === 0) {
        setErr(`Aucun salarié à supprimer : ${apercu.refuses.map((x) => `n ${x.id} (${x.raison})`).slice(0, 5).join(" ; ")}`);
        return;
      }
      const valide = await confirm({
        title: `Supprimer ${apercu.supprimes.length} salarié(s) ?`,
        message: "Cette suppression est définitive. Un salarié avec historique se conserve (statut sorti via la page Sorties) ; son effacement définitif relève de la purge RGPD.",
        details: <ApercuSuppression apercu={apercu} />,
        confirmLabel: `Confirmer : supprimer ${apercu.supprimes.length} salarié(s)`,
        danger: true,
      });
      if (!valide) return;
      const r = await api.post("/users/suppression-lot", { ids: [...sel], simulation: false });
      setMsg(`${r.supprimes.length} salarié(s) supprimé(s)${r.refuses.length ? `, ${r.refuses.length} refusé(s)` : ""}.`);
      if (editing && r.supprimes.includes(editing.id)) cancel();
      setSel(new Set()); load();
    } catch (ex) { setErr(errorText(ex)); } finally { setLotBusy(false); }
  };
  const selNb = sel.size;
  const pageToute = canDelete && touteCochee(sel, pag.tranche);
  const filtreToute = canDelete && touteCochee(sel, triees);

  return (
    <div>
      <h1>Utilisateurs</h1>
      <Feedback err={err} msg={msg} />
      {writable && (
      <div className="card">
        <h2>{editing ? `Modifier : ${editing.prenom} ${editing.nom}` : "Ajouter (formulaire d'entrée)"}</h2>
        <form className="grid" onSubmit={submit}>
          <label>Matricule<input ref={premierChamp} value={form.matricule} onChange={(e) => setForm({ ...form, matricule: e.target.value })} /></label>
          <label>Acronyme (3 lettres)
            <input value={form.acronyme} maxLength={3} placeholder={acronymePropose(form.prenom, form.nom)}
                   onChange={(e) => setForm({ ...form, acronyme: e.target.value.toUpperCase() })} />
          </label>
          <label>Nom<input value={form.nom} onChange={(e) => setForm({ ...form, nom: e.target.value })} required /></label>
          <label>Prénom<input value={form.prenom} onChange={(e) => setForm({ ...form, prenom: e.target.value })} required /></label>
          <label>E-mail<input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></label>
          <label>Filiale / entité
            <select value={form.entite_id} onChange={(e) => setForm({ ...form, entite_id: e.target.value })}>
              <option value="">-</option>
              {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
            </select>
          </label>
          <div className="champ">
            <label htmlFor="salarie-service">Service</label>
            <Autocomplete id="salarie-service" value={form.service} items={services} nouveau="Nouveau service"
                          onChange={(v) => setForm({ ...form, service: v })} />
          </div>
          <div className="champ-poste">
            <span>Poste</span>
            {postes.some((p) => p.actif) || form.code_poste ? (
              <>
                <input type="search" value={filtrePoste} placeholder="Filtrer (libellé ou alias)" aria-label="Filtrer les postes"
                       onChange={(e) => setFiltrePoste(e.target.value)} />
                <select value={form.code_poste} aria-label="Poste" onChange={(e) => setForm({ ...form, code_poste: e.target.value })}>
                  <option value="">Aucun poste</option>
                  {optionsPoste(postes, filtrePoste, form.code_poste).map((o) => <option key={o.code} value={o.code}>{o.libelle}</option>)}
                </select>
              </>
            ) : (
              <select disabled aria-label="Poste"><option>Aucun poste paramétré</option></select>
            )}
            <span>Poste absent de la liste ? <button type="button" className="lien" onClick={() => setDemandePoste(true)}>Demander un nouveau poste</button></span>
          </div>
          <label>Statut
            <select value={form.statut} disabled={locked} onChange={(e) => setForm({ ...form, statut: e.target.value })}>
              {locked ? <option value={form.statut}>{form.statut}</option> : STATUTS.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </label>
          <label>Date d'arrivée<input type="date" value={form.date_arrivee} onChange={(e) => setForm({ ...form, date_arrivee: e.target.value })} /></label>
          <label>Date de sortie<input type="date" value={form.date_sortie} onChange={(e) => setForm({ ...form, date_sortie: e.target.value })} /></label>
          {!editing && choix.length > 0 && (
            <fieldset style={{ gridColumn: "1 / -1" }}>
              <legend>Matériel souhaité</legend>
              <p className="muted" style={{ marginTop: 0 }}>
                Indiquez ce dont le salarié a besoin ; précisez la gamme si elle est proposée. L'informatique choisira le matériel exact.
              </p>
              <div className="row" style={{ alignItems: "flex-start" }}>
                {choix.map((c) => (
                  <div key={c.nom} style={{ display: "flex", flexDirection: "column", gap: 4, minWidth: 220 }}>
                    <label className="row" style={{ gap: 6 }}>
                      <input type="checkbox" checked={c.nom in besoins} onChange={() => toggleBesoin(c.nom)} />{c.nom}
                    </label>
                    {c.nom in besoins && c.gammes.length > 0 && (
                      <select aria-label={`Gamme : ${c.nom}`} value={besoins[c.nom]} onChange={(e) => setBesoins({ ...besoins, [c.nom]: e.target.value })}>
                        <option value="">Gamme : non précisée</option>
                        {c.gammes.map((g) => <option key={g} value={g}>{g}</option>)}
                      </select>
                    )}
                  </div>
                ))}
              </div>
            </fieldset>
          )}
          <div className="row" style={{ alignSelf: "end" }}>
            <button type="submit">{editing ? "Enregistrer" : "Ajouter"}</button>
            {editing && <button type="button" className="ghost" onClick={cancel}>Annuler</button>}
          </div>
        </form>
        {/* Hors du formulaire de la fiche : la fenetre a son propre formulaire (jamais de formulaires imbriques) */}
        {demandePoste && <DemandePoste postes={postes} onClose={() => setDemandePoste(false)} />}
        {locked && <p className="muted">Ce salarié est en départ ou sorti : le statut se gère depuis la page Sorties.</p>}
      </div>
      )}
      <div className="card">
        <div className="row" style={{ marginBottom: 12 }}>
          <input aria-label="Rechercher un salarié" placeholder="Rechercher nom / prénom / matricule" value={q} onChange={(e) => { setQ(e.target.value); setParam("page", ""); }} />
        </div>
        {canDelete && items.length > 0 && (
          <div className="row" style={{ alignItems: "center", gap: 8, marginBottom: 8 }}>
            <button type="button" className="ghost" onClick={() => cocher(triees, !filtreToute)}>
              {filtreToute ? "Décocher les" : "Cocher les"} {triees.length} affiché(s)
            </button>
            {selNb > 0 && <>
              <strong>{selNb} sélectionné(s)</strong>
              <button type="button" className="ghost" onClick={() => setSel(new Set())}>Vider la sélection</button>
              <button type="button" className="ghost" onClick={creerComptesPortailLot} disabled={lotBusy || selNb > 200}>Créer comptes portail</button>
              <button type="button" className="ghost" onClick={supprimerLot} disabled={lotBusy || selNb > 500}>Supprimer la sélection...</button>
              {selNb > 500 && <span className="err" role="alert">500 salariés au plus par suppression.</span>}
            </>}
          </div>
        )}
        {portailRes && (
          <div className="card" role="status">
            <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
              <h2 style={{ margin: 0 }}>Comptes portail créés ({portailRes.crees.length})</h2>
              <button type="button" className="ghost" onClick={() => setPortailRes(null)}>Fermer</button>
            </div>
            <p className="muted">Les mots de passe provisoires ne sont affichés qu'une seule fois et doivent être changés à la première connexion.</p>
            {portailRes.crees.length > 0 && (
              <table>
                <thead><tr><th>Identifiant</th><th>Mot de passe provisoire</th></tr></thead>
                <tbody>
                  {portailRes.crees.map((c) => (
                    <tr key={c.account_id}><td><code>{c.username}</code></td><td><code>{c.mot_de_passe_provisoire || "(lien envoyé)"}</code></td></tr>
                  ))}
                </tbody>
              </table>
            )}
            {portailRes.ignores?.length > 0 && (
              <p className="muted" style={{ marginTop: 8 }}>{portailRes.ignores.length} salarié(s) ignoré(s) (compte déjà existant ou salarié non actif).</p>
            )}
          </div>
        )}
        <table>
          <thead><tr>
            {canDelete && <th><input type="checkbox" aria-label="Sélectionner les lignes de la page" checked={pageToute} onChange={() => cocher(pag.tranche, !pageToute)} /></th>}
            {COLONNES.map(([c, libelle]) => <ThTri key={c} cle={c} tri={tri} sens={sens} onTri={changerTri}>{libelle}</ThTri>)}
            {writable && <th></th>}
          </tr></thead>
          <tbody>
            {pag.tranche.map((u) => (
              <tr key={u.id}>
                {canDelete && <td><input type="checkbox" aria-label={`Sélectionner ${u.prenom} ${u.nom}`} checked={sel.has(u.id)} onChange={() => basculer(u.id)} /></td>}
                <td>{u.matricule || "-"}</td>
                <td>{u.prenom} {u.nom}</td>
                <td>{entiteNom(u.entite_id)}</td>
                <td>{u.service || "-"}</td>
                <td>{u.poste}</td>
                <td><span className="badge">{u.statut}</span></td>
                <td>{u.date_arrivee || "-"}</td>
                {writable && (
                  <td>
                    <div className="row">
                      <button className="ghost" onClick={() => startEdit(u)}>Modifier</button>
                      {(u.statut === "prevu" || u.statut === "actif") && <Link to={`/arrivee/${u.id}`} className="ghost" style={{ padding: "6px 10px" }}>Parcours</Link>}
                      <Link to={`/besoins?user=${u.id}`} className="ghost" style={{ padding: "6px 10px" }}>Besoins</Link>
                      {user.role === "informatique" && u.statut === "actif" && <Link to={`/renouveler?user=${u.id}`} className="ghost" style={{ padding: "6px 10px" }}>Renouveler</Link>}
                      {user.role === "informatique" && u.statut === "actif" && <button type="button" className="ghost" onClick={() => creerComptePortail(u)}>Compte portail</button>}
                      {canDelete && <ConfirmButton onConfirm={() => remove(u)}>Supprimer</ConfirmButton>}
                    </div>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
        <Pagination pag={pag} taille={taille} objet="salarié(s)" onTaille={changerTaille} onPage={changerPage} />
      </div>
    </div>
  );
}

// Contenu de la fenetre de confirmation de la suppression en lot : refus motives et salaries supprimes.
function ApercuSuppression({ apercu }) {
  return (
    <>
      {apercu.refuses.length > 0 && (
        <div>
          <strong>{apercu.refuses.length} refusé(s) :</strong>
          <ul>{apercu.refuses.map((r) => <li key={r.id}>n {r.id} : {r.raison}</li>)}</ul>
        </div>
      )}
      {apercu.apercu.length > 0 && (
        <div className="table-scroll apercu-lot" tabIndex={0} role="region" aria-label="Fiches concernées">
          <table>
            <thead><tr><th>Matricule</th><th>Nom</th><th>Prénom</th></tr></thead>
            <tbody>{apercu.apercu.map((u) => (
              <tr key={u.id}><td>{u.matricule || "-"}</td><td>{u.nom || "-"}</td><td>{u.prenom || "-"}</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </>
  );
}
