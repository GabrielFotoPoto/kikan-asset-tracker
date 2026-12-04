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
import { api, champErreur, errorText } from "../api.js";
import { canWrite, useAuth } from "../auth.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { Empty, Loading, useFocusErreur } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import { useDialogueSuppression } from "../components/charte/DialogueSuppression.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { compter } from "../format.js";
import { libelleEntite } from "../personnes.js";

const VIDE = { code: "", nom: "", code_parent: "", actif: true };

// Entites et filiales : liste, ajout et modification dans une feuille (informatique), suppression par le dialogue commun.
export default function Entites() {
  const { user } = useAuth();
  const writable = canWrite(user.role, "entites");
  const demanderSuppression = useDialogueSuppression();
  const [items, setItems] = useState(null);
  const [form, setForm] = useState(VIDE);
  const [editing, setEditing] = useState(null);       // entite en modification dans la feuille (null : ajout)
  const [feuilleOuverte, setFeuilleOuverte] = useState(false);
  const [errFeuille, setErrFeuille] = useState(null);
  const [champErr, setChampErr] = useState(null);
  useFocusErreur(errFeuille, champErr);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const titreListe = useRef(null);
  const [envoi, setEnvoi] = useState(false);  // enregistrement en cours : pas de double envoi

  const load = () => api.get("/entites").then(setItems).catch((e) => { setErr(errorText(e)); setItems((x) => x ?? []); });
  useEffect(() => { load(); }, []);

  const ouvrirAjout = () => { setEditing(null); setForm(VIDE); setErrFeuille(null); setFeuilleOuverte(true); };
  const ouvrirModification = (x) => {
    setEditing(x);
    setForm({ code: x.code, nom: x.nom, code_parent: x.code_parent || "", actif: x.actif });
    setErrFeuille(null); setFeuilleOuverte(true);
  };
  const fermerFeuille = () => { setFeuilleOuverte(false); setErrFeuille(null); };

  const enregistrer = async (e) => {
    e.preventDefault();
    if (envoi) return;
    setErrFeuille(null); setErr(null); setMsg(null);
    const payload = { ...form, code_parent: form.code_parent || null };
    setEnvoi(true);
    try {
      if (editing) await api.put(`/entites/${editing.id}`, payload);
      else await api.post("/entites", payload);
      setMsg(`Entité ${form.code} ${editing ? "modifiée" : "ajoutée"}.`);
      fermerFeuille();
      load();
    } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); } finally { setEnvoi(false); }
  };

  const supprimer = async (x) => {
    setErr(null); setMsg(null);
    const ok = await demanderSuppression({
      quoi: "cette entité",
      elements: [{ cle: x.id, libelle: x.nom, detail: x.code }],
      consequence: "Cette suppression est définitive. Une entité encore utilisée (salariés, matériel, applications, chartes, entités filles) est refusée : désactivez-la plutôt.",
    });
    if (!ok) return;
    try {
      await api.del(`/entites/${x.id}`);
      setMsg(`Entité ${x.code} supprimée.`);
      await load();
      requestAnimationFrame(() => { if (document.activeElement === document.body) titreListe.current?.focus(); });
    } catch (ex) { setErr(errorText(ex)); }
  };

  const colonnes = [
    { cle: "code", titre: "Code", rendu: (x) => <span className="k-id">{x.code}</span> },
    { cle: "nom", titre: "Nom" },
    { cle: "code_parent", titre: "Parent", rendu: (x) => (x.code_parent ? <span className="k-id">{x.code_parent}</span> : "-") },
    { cle: "actif", titre: "État", rendu: (x) => <BadgeStatut ton={x.actif ? "ok" : "neutre"}>{x.actif ? "Active" : "Inactive"}</BadgeStatut> },
    ...(writable ? [{
      cle: "actions", titre: "Actions", classe: "k-actions", rendu: (x) => (
        <div className="k-rangee">
          <Bouton petit aria-label={`Modifier l'entité ${x.code}`} onClick={() => ouvrirModification(x)}>Modifier…</Bouton>
          <Bouton petit variante="danger-discret" aria-label={`Supprimer l'entité ${x.code}`} onClick={() => supprimer(x)}>Supprimer…</Bouton>
        </div>
      ),
    }] : []),
  ];

  return (
    <div>
      <div className="k-entete-page">
        <h1>Entités / filiales</h1>
        {writable && <Bouton variante="principal" onClick={ouvrirAjout}>Ajouter une entité…</Bouton>}
      </div>
      <Feedback err={err} msg={msg} />
      <section className="card" aria-labelledby="titre-liste-entites">
        <div className="k-entete-liste">
          <h2 id="titre-liste-entites" ref={titreListe} tabIndex={-1}>Liste des entités</h2>
          {items && <p className="muted">{compter(items.length, "entité")}</p>}
        </div>
        {items === null ? <Loading label="Chargement des entités" />
          : items.length === 0 ? <Empty title="Aucune entité" hint={writable ? "Ajoutez la première entité." : "Les entités sont saisies par l'informatique."} />
          : <Tableau legende="Entités" legendeMasquee colonnes={colonnes} lignes={items} empilable />}
      </section>

      {writable && (
        <Feuille ouverte={feuilleOuverte} onFermer={fermerFeuille} titre={editing ? `Modifier l'entité ${editing.code}` : "Ajouter une entité"}>
          <FormulaireEntite form={form} setForm={setForm} editing={editing} entites={items || []}
                            erreur={errFeuille} envoi={envoi} onSubmit={enregistrer} onAnnuler={fermerFeuille} />
        </Feuille>
      )}
    </div>
  );
}

function FormulaireEntite({ form, setForm, editing, entites, erreur, envoi, onSubmit, onAnnuler }) {
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const parents = entites.filter((x) => !editing || x.id !== editing.id);
  const codeChange = editing && form.code !== editing.code;
  return (
    <form className="k-formulaire" onSubmit={onSubmit}>
      <Champ libelle="Code" value={form.code} onChange={set("code")} required
             aide={codeChange ? "Le code change : les entités filles suivent automatiquement." : undefined} />
      <Champ libelle="Nom" value={form.nom} onChange={set("nom")} required />
      <Champ libelle="Entité parente" element="select" value={form.code_parent} onChange={set("code_parent")}>
        <option value="">Aucune</option>
        {parents.map((x) => <option key={x.id} value={x.code}>{libelleEntite(x)}</option>)}
      </Champ>
      <label className="k-case">
        <input type="checkbox" checked={form.actif} onChange={(e) => setForm({ ...form, actif: e.target.checked })} />Active
      </label>
      {erreur && <p className="k-msg-erreur" role="alert">{`! ${erreur}`}</p>}
      <div className="k-rangee fin">
        <Bouton onClick={onAnnuler}>Annuler</Bouton>
        <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={envoi}>{editing ? "Enregistrer" : "Ajouter"}</Bouton>
      </div>
    </form>
  );
}
