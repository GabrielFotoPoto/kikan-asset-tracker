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
import { Link, useSearchParams } from "react-router-dom";
import { api, errorText } from "../api.js";
import { canWrite, useAuth } from "../auth.jsx";
import { colonnesPourRole } from "../lectureMinimisee.js";
import { peutAnnuler, peutCorriger } from "../besoins.js";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { Empty } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { formaterDate } from "../format.js";
import { codesStatut, statut as statutDe } from "../statuts.js";

const VIDE = { user_id: "", type: "", gamme: "", quantite: 1, commentaire: "", date_souhaitee: "" };

// Besoins de materiel : souhaits exprimes par les RH a l'entree d'un salarie (categorie et gamme), corriges par eux tant qu'ils sont en
// demande, suivis par l'informatique, soldes par la remise. Les RH ne voient que leur perimetre (filtre par le serveur).
export default function Besoins() {
  const { user } = useAuth();
  const confirm = useConfirm();
  const [params] = useSearchParams();
  const writable = canWrite(user.role, "besoins");
  const it = user.role === "informatique";
  const [items, setItems] = useState([]);
  const [users, setUsers] = useState([]);
  const [choix, setChoix] = useState([]);
  const [filtre, setFiltre] = useState("ouverts");
  const [forUser, setForUser] = useState(params.get("user") || "");
  const [form, setForm] = useState({ ...VIDE, user_id: params.get("user") || "" });
  const [editing, setEditing] = useState(null);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);

  const load = async () => {
    const q = new URLSearchParams();
    if (filtre) q.set("statut", filtre);
    if (forUser) q.set("user_id", forUser);
    const [b, u, c] = await Promise.all([api.get("/besoins?" + q), api.get("/users"), api.get("/besoins/choix")]);
    setItems(b); setUsers(u); setChoix(c);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, [filtre, forUser]);

  const run = async (fn, ok) => {
    setErr(null); setMsg(null);
    try { await fn(); if (ok) setMsg(ok); await load(); } catch (ex) { setErr(errorText(ex)); }
  };

  const annulerSaisie = () => { setEditing(null); setForm({ ...VIDE, user_id: forUser }); };
  const submit = (e) => {
    e.preventDefault();
    const payload = {
      type: form.type, gamme: form.gamme || null, quantite: Number(form.quantite) || 1,
      commentaire: form.commentaire || null, date_souhaitee: form.date_souhaitee || null,
    };
    if (editing) {
      run(async () => { await api.put(`/besoins/${editing}`, payload); annulerSaisie(); }, "Besoin modifié.");
    } else {
      if (!form.user_id || !form.type) { setErr("Choisissez un salarié et un type de matériel."); return; }
      run(async () => { await api.post("/besoins", { ...payload, user_id: Number(form.user_id) }); setForm({ ...VIDE, user_id: form.user_id }); }, "Besoin enregistré.");
    }
  };

  // A la modification, le focus va au premier champ modifiable du formulaire (le type) : au clavier, on n'a pas a remonter.
  const startEdit = (b) => {
    setEditing(b.id);
    setForm({ user_id: String(b.user_id), type: b.type, gamme: b.gamme || "", quantite: b.quantite, commentaire: b.commentaire || "", date_souhaitee: b.date_souhaitee || "" });
    requestAnimationFrame(() => {
      const premier = document.getElementById("besoin-type");
      premier?.scrollIntoView({ block: "center" });
      premier?.focus();
    });
  };
  const changerStatut = (b, s, ok) => run(() => api.post(`/besoins/${b.id}/statut`, { statut: s }), ok);
  const annulerBesoin = async (b) => {
    const valide = await confirm({
      title: "Annuler ce besoin ?",
      message: `${b.quantite} x ${b.type} pour ${b.salarie}. Le besoin passe au statut Annulé et sort de la liste à traiter.`,
      confirmLabel: "Confirmer l'annulation",
      danger: true,
    });
    if (valide) changerStatut(b, "annule", "Besoin annulé.");
  };
  const gammes = choix.find((c) => c.nom === form.type)?.gammes || [];
  const selectedUser = users.find((u) => String(u.id) === String(form.user_id));

  // Actions d'une ligne, selon le role et le statut (memes regles que le serveur, voir besoins.js).
  const actionsDe = (b) => {
    const ouvert = b.statut !== "satisfait" && b.statut !== "annule";
    return (
      <div className="k-rangee">
        {peutCorriger(b, user.role) && <Bouton petit onClick={() => startEdit(b)}>Modifier</Bouton>}
        {it && b.statut === "demande" && <Bouton petit onClick={() => changerStatut(b, "en_preparation", "Besoin mis en préparation.")}>Prendre en charge</Bouton>}
        {it && b.statut === "en_preparation" && <Bouton petit onClick={() => changerStatut(b, "demande", "Besoin remis en demande.")}>Remettre en demande</Bouton>}
        {it && ouvert && <Link to={`/remises?user=${b.user_id}`} className="k-btn k-btn-secondaire k-btn-petit">Remettre le matériel</Link>}
        {peutAnnuler(b, user.role) && <Bouton petit variante="discret" onClick={() => annulerBesoin(b)}>Annuler le besoin…</Bouton>}
      </div>
    );
  };

  // Role lecture : ni colonne Arrivee ni colonne Souhaite le (GET /besoins ne lui renvoie aucune des deux dates : la date
  // souhaitee vaut la date d'arrivee par defaut ; la liste lui arrive triee par nom du salarie).
  const colonnes = colonnesPourRole([
    { cle: "salarie", titre: "Salarié", rendu: (b) => <>{b.salarie}{b.matricule && <div className="k-id muted">{b.matricule}</div>}</> },
    { cle: "date_arrivee", titre: "Arrivée", rendu: (b) => <span className="chiffres">{formaterDate(b.date_arrivee)}</span> },
    { cle: "materiel", titre: "Matériel", rendu: (b) => <>{b.quantite} x {b.type}{b.gamme && <div className="muted">Gamme : {b.gamme}</div>}</> },
    { cle: "date_souhaitee", titre: "Souhaité le", rendu: (b) => <span className="chiffres">{formaterDate(b.date_souhaitee)}</span> },
    { cle: "commentaire", titre: "Précisions", rendu: (b) => b.commentaire || "-" },
    {
      cle: "statut", titre: "Statut", rendu: (b) => (
        <>
          <BadgeStatut domaine="besoin" code={b.statut} />
          {b.statut === "satisfait" && b.assignment_id && <div className="muted">Remise <span className="k-id">n° {b.assignment_id}</span></div>}
        </>
      ),
    },
    writable && { cle: "actions", titre: "Actions", classe: "k-actions", rendu: actionsDe },
  ].filter(Boolean), user.role, ["date_arrivee", "date_souhaitee"]);

  return (
    <div>
      <h1>Besoins de matériel</h1>
      <p className="k-intro">
        Les RH expriment un souhait à l'arrivée d'un salarié (catégorie de matériel et gamme) et peuvent le corriger ou l'annuler
        tant qu'il est en demande. L'informatique choisit le matériel précis, le prépare puis le remet depuis la page Remises, ce qui
        solde automatiquement le besoin.
      </p>
      <Feedback err={err} msg={msg} />

      {writable && (
        <section className="card" aria-labelledby="titre-besoin">
          <h2 id="titre-besoin">{editing ? "Modifier un besoin" : "Déclarer un besoin"}</h2>
          <form className="k-grille-form" onSubmit={submit}>
            <Champ libelle="Salarié" element="select" value={form.user_id} disabled={!!editing} onChange={(e) => setForm({ ...form, user_id: e.target.value })}>
              <option value="">-</option>
              {users.filter((u) => u.statut !== "sorti").map((u) => (
                <option key={u.id} value={u.id}>{u.prenom} {u.nom}{u.statut === "prevu" ? " (arrivée prévue)" : ""}</option>
              ))}
            </Champ>
            <Champ libelle="Type de matériel" id="besoin-type" element="select" value={form.type} onChange={(e) => setForm({ ...form, type: e.target.value, gamme: "" })}>
              <option value="">-</option>
              {choix.map((c) => <option key={c.nom} value={c.nom}>{c.nom}</option>)}
            </Champ>
            {gammes.length > 0 && (
              <Champ libelle="Gamme" element="select" value={form.gamme} onChange={(e) => setForm({ ...form, gamme: e.target.value })}>
                <option value="">Non précisée</option>
                {gammes.map((g) => <option key={g} value={g}>{g}</option>)}
              </Champ>
            )}
            <Champ libelle="Quantité" type="number" min="1" max="20" value={form.quantite} onChange={(e) => setForm({ ...form, quantite: e.target.value })} />
            <Champ libelle="Date souhaitée" type="date" value={form.date_souhaitee} onChange={(e) => setForm({ ...form, date_souhaitee: e.target.value })}
                   aide={selectedUser?.date_arrivee && !form.date_souhaitee ? `Par défaut : arrivée le ${formaterDate(selectedUser.date_arrivee)}` : undefined} />
            <Champ libelle="Précisions (facultatif, 200 caractères)" className="k-pleine" value={form.commentaire} maxLength={200}
                   onChange={(e) => setForm({ ...form, commentaire: e.target.value })} placeholder="ex. avec double écran" />
            <div className="k-rangee k-pleine">
              <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée">{editing ? "Enregistrer" : "Ajouter le besoin"}</Bouton>
              {editing && <Bouton onClick={annulerSaisie}>Annuler</Bouton>}
            </div>
          </form>
        </section>
      )}

      <section className="card" aria-labelledby="titre-liste-besoins">
        <h2 id="titre-liste-besoins">Liste des besoins</h2>
        <div className="k-filtres">
          <Champ libelle="Afficher" element="select" value={filtre} onChange={(e) => setFiltre(e.target.value)}>
            <option value="ouverts">À traiter</option>
            <option value="">Tous</option>
            {codesStatut("besoin").map((k) => <option key={k} value={k}>{statutDe("besoin", k).libelle}</option>)}
          </Champ>
          {forUser && <div className="k-filtre-case"><Bouton variante="discret" onClick={() => setForUser("")}>Voir tous les salariés</Bouton></div>}
        </div>
        {items.length === 0 ? <Empty title="Aucun besoin pour ce filtre" hint="Les demandes de matériel saisies par les RH apparaîtront ici." /> : (
          <Tableau legende="Besoins de matériel" legendeMasquee colonnes={colonnes} lignes={items} empilable />
        )}
      </section>
    </div>
  );
}
