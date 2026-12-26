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
import { t, tn } from "../i18n.js";
import { libelleEntite } from "../personnes.js";
import { useRepriseFocusListe } from "../useRepriseFocusListe.js";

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
  const rechargerListe = useRepriseFocusListe(titreListe, load);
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
      setMsg(t(editing ? "comptes.entites.msg_modifiee" : "comptes.entites.msg_ajoutee", { code: form.code }));
      fermerFeuille();
      load();
    } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); } finally { setEnvoi(false); }
  };

  const supprimer = async (x) => {
    setErr(null); setMsg(null);
    const ok = await demanderSuppression({
      quoi: t("comptes.entites.supprimer_quoi"),
      elements: [{ cle: x.id, libelle: x.nom, detail: x.code }],
      consequence: t("comptes.entites.supprimer_consequence"),
    });
    if (!ok) return;
    try {
      await api.del(`/entites/${x.id}`);
      setMsg(t("comptes.entites.msg_supprimee", { code: x.code }));
      await rechargerListe();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const colonnes = [
    { cle: "code", titre: t("comptes.entites.col_code"), rendu: (x) => <span className="k-id">{x.code}</span> },
    { cle: "nom", titre: t("comptes.entites.col_nom") },
    { cle: "code_parent", titre: t("comptes.entites.col_parent"), rendu: (x) => (x.code_parent ? <span className="k-id">{x.code_parent}</span> : "-") },
    { cle: "actif", titre: t("comptes.entites.col_etat"), rendu: (x) => <BadgeStatut ton={x.actif ? "ok" : "neutre"}>{x.actif ? t("comptes.entites.active") : t("comptes.entites.inactive")}</BadgeStatut> },
    ...(writable ? [{
      cle: "actions", titre: t("comptes.entites.col_actions"), classe: "k-actions", rendu: (x) => (
        <div className="k-rangee">
          <Bouton petit aria-label={t("comptes.entites.modifier_aria", { code: x.code })} onClick={() => ouvrirModification(x)}>{t("comptes.entites.modifier_btn")}</Bouton>
          <Bouton petit variante="danger-discret" aria-label={t("comptes.entites.supprimer_aria", { code: x.code })} onClick={() => supprimer(x)}>{t("comptes.entites.supprimer_btn")}</Bouton>
        </div>
      ),
    }] : []),
  ];

  return (
    <div>
      <div className="k-entete-page">
        <h1>{t("comptes.entites.titre")}</h1>
        {writable && <Bouton variante="principal" onClick={ouvrirAjout}>{t("comptes.entites.ajouter_btn")}</Bouton>}
      </div>
      <Feedback err={err} msg={msg} />
      <section className="card" aria-labelledby="titre-liste-entites">
        <div className="k-entete-liste">
          <h2 id="titre-liste-entites" ref={titreListe} tabIndex={-1}>{t("comptes.entites.section_titre")}</h2>
          {items && <p className="muted">{tn("comptes.nb.entite", items.length)}</p>}
        </div>
        {items === null ? <Loading label={t("comptes.entites.chargement")} />
          : items.length === 0 ? <Empty title={t("comptes.entites.vide_titre")} hint={writable ? t("comptes.entites.vide_aide_ecriture") : t("comptes.entites.vide_aide_lecture")} />
          : <Tableau legende={t("comptes.entites.legende")} legendeMasquee colonnes={colonnes} lignes={items} empilable />}
      </section>

      {writable && (
        <Feuille ouverte={feuilleOuverte} onFermer={fermerFeuille} titre={editing ? t("comptes.entites.feuille_modifier", { code: editing.code }) : t("comptes.entites.feuille_ajouter")}>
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
      <Champ libelle={t("comptes.entites.col_code")} value={form.code} onChange={set("code")} required
             aide={codeChange ? t("comptes.entites.code_change_aide") : undefined} />
      <Champ libelle={t("comptes.entites.col_nom")} value={form.nom} onChange={set("nom")} required />
      <Champ libelle={t("comptes.entites.parente")} element="select" value={form.code_parent} onChange={set("code_parent")}>
        <option value="">{t("comptes.entites.aucune")}</option>
        {parents.map((x) => <option key={x.id} value={x.code}>{libelleEntite(x)}</option>)}
      </Champ>
      <label className="k-case">
        <input type="checkbox" checked={form.actif} onChange={(e) => setForm({ ...form, actif: e.target.checked })} />{t("comptes.entites.active")}
      </label>
      {erreur && <p className="k-msg-erreur" role="alert">{`! ${erreur}`}</p>}
      <div className="k-rangee fin">
        <Bouton onClick={onAnnuler}>{t("commun.annuler")}</Bouton>
        <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={envoi}>{editing ? t("commun.enregistrer") : t("commun.ajouter")}</Bouton>
      </div>
    </form>
  );
}
