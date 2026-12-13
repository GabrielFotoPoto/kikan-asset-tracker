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

import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, errorText } from "../api.js";
import { canWrite, useAuth } from "../auth.jsx";
import { colonnesPourRole } from "../lectureMinimisee.js";
import { peutAnnuler, peutCorriger } from "../besoins.js";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { Feedback } from "../components/Notifications.jsx";
import Pagination from "../components/Pagination.jsx";
import { Empty } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { formaterDate } from "../format.js";
import { t } from "../i18n.js";
import { codesStatut, statut as statutDe } from "../statuts.js";
import { paginer } from "../tableau.js";
import { useTableau } from "../useTableau.js";

const VIDE = { user_id: "", type: "", gamme: "", quantite: 1, commentaire: "", date_souhaitee: "" };

// Besoins de materiel : souhaits exprimes par les RH a l'entree d'un salarie (categorie et gamme), corriges par eux tant qu'ils sont en
// demande, suivis par l'informatique, soldes par la remise. Les RH ne voient que leur perimetre (filtre par le serveur).
export default function Besoins() {
  const { user } = useAuth();
  const confirm = useConfirm();
  const [params, setParams] = useSearchParams();
  // Pagination dans l'adresse, sans tri cote navigateur (l'ordre serveur du role lecture ne doit pas etre modifie).
  const { taille, page, changerTaille, changerPage } = useTableau(params, setParams, []);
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
  useEffect(() => {
    load().then(() => setErr(null)).catch((e) => { setErr(errorText(e)); setItems([]); });
  }, [filtre, forUser]);

  const changerFiltre = (valeur) => { setFiltre(valeur); changerPage(1); };
  const changerSalarie = (valeur) => { setForUser(valeur); changerPage(1); };
  const pag = useMemo(() => paginer(items, page, taille), [items, page, taille]);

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
      run(async () => { await api.put(`/besoins/${editing}`, payload); annulerSaisie(); }, t("parcours.besoins.msg_modifie"));
    } else {
      if (!form.user_id || !form.type) { setErr(t("parcours.besoins.erreur_requis")); return; }
      run(async () => { await api.post("/besoins", { ...payload, user_id: Number(form.user_id) }); setForm({ ...VIDE, user_id: form.user_id }); }, t("parcours.besoins.msg_enregistre"));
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
      title: t("parcours.besoins.confirm_annuler_titre"),
      message: t("parcours.besoins.confirm_annuler_message", { quantite: b.quantite, type: b.type, salarie: b.salarie }),
      confirmLabel: t("parcours.besoins.confirm_annuler_bouton"),
      danger: true,
    });
    if (valide) changerStatut(b, "annule", t("parcours.besoins.msg_annule"));
  };
  const gammes = choix.find((c) => c.nom === form.type)?.gammes || [];
  const selectedUser = users.find((u) => String(u.id) === String(form.user_id));

  // Actions d'une ligne, selon le role et le statut (memes regles que le serveur, voir besoins.js).
  const actionsDe = (b) => {
    const ouvert = b.statut !== "satisfait" && b.statut !== "annule";
    return (
      <div className="k-rangee">
        {peutCorriger(b, user.role) && <Bouton petit onClick={() => startEdit(b)}>{t("commun.modifier")}</Bouton>}
        {it && b.statut === "demande" && <Bouton petit onClick={() => changerStatut(b, "en_preparation", t("parcours.besoins.msg_preparation"))}>{t("parcours.besoins.prendre_en_charge")}</Bouton>}
        {it && b.statut === "en_preparation" && <Bouton petit onClick={() => changerStatut(b, "demande", t("parcours.besoins.msg_remis_demande"))}>{t("parcours.besoins.remettre_en_demande")}</Bouton>}
        {it && ouvert && <Link to={`/remises?user=${b.user_id}`} className="k-btn k-btn-secondaire k-btn-petit">{t("parcours.besoins.remettre_materiel")}</Link>}
        {peutAnnuler(b, user.role) && <Bouton petit variante="discret" onClick={() => annulerBesoin(b)}>{t("parcours.besoins.annuler_bouton")}</Bouton>}
      </div>
    );
  };

  // Role lecture : ni colonne Arrivee ni colonne Souhaite le (GET /besoins ne lui renvoie aucune des deux dates : la date
  // souhaitee vaut la date d'arrivee par defaut ; la liste lui arrive triee par nom du salarie).
  const colonnes = colonnesPourRole([
    { cle: "salarie", titre: t("parcours.besoins.colonne.salarie"), rendu: (b) => <>{b.salarie}{b.matricule && <div className="k-id muted">{b.matricule}</div>}</> },
    { cle: "date_arrivee", titre: t("parcours.besoins.colonne.arrivee"), rendu: (b) => <span className="chiffres">{formaterDate(b.date_arrivee)}</span> },
    { cle: "materiel", titre: t("parcours.besoins.colonne.materiel"), rendu: (b) => <>{b.quantite} x {b.type}{b.gamme && <div className="muted">{t("parcours.besoins.gamme_detail", { gamme: b.gamme })}</div>}</> },
    { cle: "date_souhaitee", titre: t("parcours.besoins.colonne.souhaite"), rendu: (b) => <span className="chiffres">{formaterDate(b.date_souhaitee)}</span> },
    { cle: "commentaire", titre: t("parcours.besoins.colonne.precisions"), rendu: (b) => b.commentaire || "-" },
    {
      cle: "statut", titre: t("parcours.besoins.colonne.statut"), rendu: (b) => (
        <>
          <BadgeStatut domaine="besoin" code={b.statut} />
          {b.statut === "satisfait" && b.assignment_id && <div className="muted">{t("parcours.besoins.remise_prefixe")} <span className="k-id">{t("parcours.besoins.remise_numero", { id: b.assignment_id })}</span></div>}
        </>
      ),
    },
    writable && { cle: "actions", titre: t("parcours.besoins.colonne.actions"), classe: "k-actions", rendu: actionsDe },
  ].filter(Boolean), user.role, ["date_arrivee", "date_souhaitee"]);

  return (
    <div>
      <h1>{t("parcours.besoins.titre")}</h1>
      <p className="k-intro">
        {t("parcours.besoins.intro")}
      </p>
      <Feedback err={err} msg={msg} />

      {writable && (
        <section className="card" aria-labelledby="titre-besoin">
          <h2 id="titre-besoin">{editing ? t("parcours.besoins.form_modifier") : t("parcours.besoins.form_declarer")}</h2>
          <form className="k-grille-form" onSubmit={submit}>
            <Champ libelle={t("parcours.besoins.champ_salarie")} element="select" value={form.user_id} disabled={!!editing} onChange={(e) => setForm({ ...form, user_id: e.target.value })}>
              <option value="">-</option>
              {users.filter((u) => u.statut !== "sorti").map((u) => (
                <option key={u.id} value={u.id}>{u.prenom} {u.nom}{u.statut === "prevu" ? t("parcours.besoins.arrivee_prevue") : ""}</option>
              ))}
            </Champ>
            <Champ libelle={t("parcours.besoins.champ_type")} id="besoin-type" element="select" value={form.type} onChange={(e) => setForm({ ...form, type: e.target.value, gamme: "" })}>
              <option value="">-</option>
              {choix.map((c) => <option key={c.nom} value={c.nom}>{c.nom}</option>)}
            </Champ>
            {gammes.length > 0 && (
              <Champ libelle={t("parcours.besoins.champ_gamme")} element="select" value={form.gamme} onChange={(e) => setForm({ ...form, gamme: e.target.value })}>
                <option value="">{t("parcours.besoins.gamme_non_precisee")}</option>
                {gammes.map((g) => <option key={g} value={g}>{g}</option>)}
              </Champ>
            )}
            <Champ libelle={t("parcours.besoins.champ_quantite")} type="number" min="1" max="20" value={form.quantite} onChange={(e) => setForm({ ...form, quantite: e.target.value })} />
            <Champ libelle={t("parcours.besoins.champ_date")} type="date" value={form.date_souhaitee} onChange={(e) => setForm({ ...form, date_souhaitee: e.target.value })}
                   aide={selectedUser?.date_arrivee && !form.date_souhaitee ? t("parcours.besoins.aide_date", { date: formaterDate(selectedUser.date_arrivee) }) : undefined} />
            <Champ libelle={t("parcours.besoins.champ_precisions")} className="k-pleine" value={form.commentaire} maxLength={200}
                   onChange={(e) => setForm({ ...form, commentaire: e.target.value })} placeholder={t("parcours.besoins.placeholder_precisions")} />
            <div className="k-rangee k-pleine">
              <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée">{editing ? t("commun.enregistrer") : t("parcours.besoins.ajouter_bouton")}</Bouton>
              {editing && <Bouton onClick={annulerSaisie}>{t("commun.annuler")}</Bouton>}
            </div>
          </form>
        </section>
      )}

      <section className="card" aria-labelledby="titre-liste-besoins">
        <h2 id="titre-liste-besoins">{t("parcours.besoins.liste_titre")}</h2>
        <div className="k-filtres">
          <Champ libelle={t("parcours.besoins.afficher")} element="select" value={filtre} onChange={(e) => changerFiltre(e.target.value)}>
            <option value="ouverts">{t("parcours.besoins.filtre_ouverts")}</option>
            <option value="">{t("parcours.besoins.filtre_tous")}</option>
            {codesStatut("besoin").map((k) => <option key={k} value={k}>{statutDe("besoin", k).libelle}</option>)}
          </Champ>
          {forUser && <div className="k-filtre-case"><Bouton variante="discret" onClick={() => changerSalarie("")}>{t("parcours.besoins.voir_tous_salaries")}</Bouton></div>}
        </div>
        {items.length === 0 ? <Empty title={t("parcours.besoins.vide_titre")} hint={t("parcours.besoins.vide_aide")} /> : (
          <>
            <Tableau legende={t("parcours.besoins.titre")} legendeMasquee colonnes={colonnes} lignes={pag.tranche} empilable />
            <Pagination pag={pag} taille={taille} objet={t("parcours.besoins.pagination.one")}
                        objetPluriel={t("parcours.besoins.pagination.other")} onTaille={changerTaille} onPage={changerPage} />
          </>
        )}
      </section>
    </div>
  );
}
