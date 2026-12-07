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
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { useFocusErreur } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import { useDialogueSuppression } from "../components/charte/DialogueSuppression.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { formaterDate } from "../format.js";
import { nomSalarie, tonDeClasse } from "../personnes.js";
import { avertissementApplication, badgeEtatApplication, cleChoix, libellePeriode, libellePeriodeApplication } from "../revuePeriode.js";

const VIDE = { nom: "", description: "", entite_id: "", actif: true };
const PERIODES = [1, 3, 6, 12];

function BadgeApplication({ etat }) {
  const b = badgeEtatApplication(etat.etat, etat.jours_restants);
  return <BadgeStatut ton={tonDeClasse(b.classe)}>{b.texte}</BadgeStatut>;
}

const echeanceTexte = (e) => (e ? formaterDate(e) : "dès maintenant");

// Acces applicatifs : acces d'un salarie (RH et informatique les modifient, lecture les consulte) et catalogue des
// applications avec leur periode de revue (informatique).
export default function Acces() {
  const { user } = useAuth();
  const writable = canWrite(user.role, "users"); // RH ou informatique
  const isIT = user.role === "informatique";
  const confirm = useConfirm();
  const demanderSuppression = useDialogueSuppression();
  const [users, setUsers] = useState([]);
  const [apps, setApps] = useState([]);
  const [entites, setEntites] = useState([]);
  const [appForm, setAppForm] = useState(VIDE);
  const [appEditing, setAppEditing] = useState(null);  // application en modification dans la feuille (null : ajout)
  const [feuilleOuverte, setFeuilleOuverte] = useState(false);
  const [errFeuille, setErrFeuille] = useState(null);
  const [champErr, setChampErr] = useState(null);
  useFocusErreur(errFeuille, champErr);
  const [periodeGlobale, setPeriodeGlobale] = useState(null);
  const [userId, setUserId] = useState("");
  const [state, setState] = useState({}); // application_id -> {acces, note, id}
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const [envoi, setEnvoi] = useState(false);  // enregistrement d'une application en cours : pas de double envoi
  const salarieAffiche = useRef("");          // une reponse arrivee apres le choix d'un autre salarie est ignoree

  useEffect(() => {
    Promise.all([api.get("/users"), api.get("/applications"), api.get("/entites")])
      .then(([u, a, e]) => { setUsers(u); setApps(a); setEntites(e); })
      .catch((e) => setErr(errorText(e)));
    if (isIT) api.get("/revues/periodique").then((p) => setPeriodeGlobale(p.periode_mois)).catch((e) => setErr(errorText(e)));
  }, []);

  const loadAcces = async (uid) => {
    salarieAffiche.current = uid;
    if (!uid) { setState({}); return; }
    const rows = await api.get(`/users/${uid}/applications`);
    if (salarieAffiche.current !== uid) return;
    const m = {};
    for (const r of rows) m[r.application_id] = { acces: r.acces, note: r.note || "", id: r.id };
    setState(m);
  };
  // Un autre salarie choisi : le message du precedent disparait (pas apres un enregistrement, qui recharge aussi la liste).
  useEffect(() => { setMsg(null); loadAcces(userId).catch((e) => setErr(errorText(e))); }, [userId]);

  // --- Catalogue des applications (informatique) ---
  const reloadApps = () => api.get("/applications").then(setApps);
  const entiteNom = (id) => entites.find((e) => e.id === id)?.nom || "Toutes";
  const ouvrirAjout = () => { setAppEditing(null); setAppForm(VIDE); setErrFeuille(null); setFeuilleOuverte(true); };
  const ouvrirModification = (a) => {
    setAppEditing(a);
    setAppForm({ nom: a.nom, description: a.description || "", entite_id: a.entite_id ?? "", actif: a.actif });
    setErrFeuille(null); setFeuilleOuverte(true);
  };
  const fermerFeuille = () => { setFeuilleOuverte(false); setErrFeuille(null); };
  const enregistrerApp = async (e) => {
    e.preventDefault();
    if (envoi) return;
    setErrFeuille(null); setErr(null); setMsg(null);
    setEnvoi(true);
    const payload = { ...appForm, description: appForm.description || null, entite_id: appForm.entite_id ? Number(appForm.entite_id) : null };
    try {
      if (appEditing) await api.put(`/applications/${appEditing.id}`, payload);
      else await api.post("/applications", payload);
      setMsg(`Application ${appForm.nom} ${appEditing ? "modifiée" : "ajoutée"}.`);
      fermerFeuille();
      await reloadApps();
    } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); } finally { setEnvoi(false); }
  };
  const supprimerApp = async (a) => {
    setErr(null); setMsg(null);
    const ok = await demanderSuppression({
      quoi: "cette application",
      elements: [{ cle: a.id, libelle: a.nom }],
      consequence: "Cette suppression est définitive. Une application qui porte encore des accès est refusée : désactivez-la plutôt.",
    });
    if (!ok) return;
    try {
      await api.del(`/applications/${a.id}`);
      setMsg(`Application ${a.nom} supprimée.`);
      await reloadApps();
    } catch (ex) { setErr(errorText(ex)); }
  };

  // Valeur choisie dans la liste et pas encore appliquee : changer la liste n'ouvre rien (RGAA 7.4).
  const [periodesChoisies, setPeriodesChoisies] = useState({});
  const oublierChoix = (appId) => setPeriodesChoisies(({ [appId]: _, ...reste }) => reste);

  // Un seul parcours a la fois, des la premiere activation : une seconde confirmation remplacerait la premiere pendant le
  // chargement de l'apercu. Les boutons restent actifs pour garder le focus.
  const periodeEnCours = useRef(false);
  const appliquerPeriode = async (a, valeur, declencheur) => {
    if (periodeEnCours.current) return;
    periodeEnCours.current = true;
    try { await changerPeriode(a, valeur, declencheur); } finally { periodeEnCours.current = false; }
  };

  // Periode de revue propre a une application (#238, etape 2) : apercu, confirmation avant / apres, reference SMSI, 409 si change.
  const changerPeriode = async (a, valeur, declencheur) => {
    setErr(null); setMsg(null);
    const choix = valeur === "globale" ? null : Number(valeur);
    let vue;
    try { vue = await api.get(`/parametres/revue-acces/applications/${a.id}`); } catch (e) { setErr(errorText(e)); return; }
    if (choix === vue.periode_mois) return;
    const avant = vue.apercu[cleChoix(vue.periode_mois)];
    const apres = vue.apercu[cleChoix(choix)];
    const alerte = avertissementApplication(vue, choix);
    const derniere = vue.derniere_revue ? `${vue.derniere_revue.titre}, clôturée le ${formaterDate(String(vue.derniere_revue.cloture_le).slice(0, 10))}` : "aucune";
    const saisie = { reference: "" };
    declencheur.focus();  // la boite rend le focus a l'element actif a son ouverture
    const ok = await confirm({
      title: `Période de revue de ${a.nom} : ${libellePeriodeApplication(vue.periode_mois, vue.periode_globale)} -> ${libellePeriodeApplication(choix, vue.periode_globale)} ?`,
      message: (
        <ul className="k-liste-puces muted">
          <li>Période propre : l'échéance part de la dernière revue clôturée qui couvrait cette application pour toutes les entités ({derniere}).</li>
          <li>Une application à période propre sort du cycle global : une revue complète n'a plus besoin de la cocher.</li>
          <li>Globale : l'application suit la période réglée dans Paramétrage et la revue complète.</li>
        </ul>
      ),
      details: (
        <div className="k-pile">
          <table className="k-tableau k-comparatif">
            <caption className="visually-hidden">Avant et après le changement</caption>
            <thead><tr><td /><th scope="col">Avant</th><th scope="col">Après</th></tr></thead>
            <tbody>
              <tr><th scope="row">Période</th><td>{libellePeriodeApplication(vue.periode_mois, vue.periode_globale)}</td><td>{libellePeriodeApplication(choix, vue.periode_globale)}</td></tr>
              <tr><th scope="row">Prochaine échéance</th><td>{echeanceTexte(avant.echeance)}</td><td>{echeanceTexte(apres.echeance)}</td></tr>
              <tr><th scope="row">État</th><td><BadgeApplication etat={avant} /></td><td><BadgeApplication etat={apres} /></td></tr>
            </tbody>
          </table>
          {alerte && <p className={`k-encadre ${alerte.niveau === "err" ? "danger" : "attention"}`}>{alerte.texte}</p>}
          <Champ libelle={`Référence de la décision SMSI (facultatif, ${vue.reference_max} caractères au plus)`} maxLength={vue.reference_max}
                 placeholder="ex. PSSI v4, section 5.18" autoComplete="off" onChange={(e) => { saisie.reference = e.target.value; }}
                 aide="N'indiquez pas de nom de personne. Cette référence est conservée dans le journal d'audit." />
        </div>
      ),
      confirmLabel: "Confirmer le changement",
      danger: alerte?.niveau === "err",
    });
    if (!ok) { oublierChoix(a.id); return; }
    try {
      const d = await api.put(`/parametres/revue-acces/applications/${a.id}`, { periode_mois: choix, periode_actuelle: vue.periode_mois, reference: saisie.reference.trim() || null });
      setMsg(`Période de revue de ${a.nom} enregistrée : ${libellePeriodeApplication(d.periode_mois, d.periode_globale)}. Prochaine échéance : ${echeanceTexte(d.apercu[cleChoix(d.periode_mois)].echeance)}.`);
    } catch (e) { setErr(errorText(e)); } // 409 : valeur changee entre-temps, la liste rechargee montre la valeur a jour
    await reloadApps();
    oublierChoix(a.id);
  };

  const setField = (appId, field, value) =>
    setState((s) => ({ ...s, [appId]: { ...(s[appId] || { acces: false, note: "" }), [field]: value } }));

  const save = async (a) => {
    setErr(null); setMsg(null);
    const cur = state[a.id] || { acces: false, note: "" };
    try {
      await api.post(`/users/${userId}/applications`, { application_id: a.id, acces: !!cur.acces, note: cur.note || null });
      setMsg(`Accès à ${a.nom} enregistré.`);
      await loadAcces(userId);
    } catch (e) { setErr(errorText(e)); }
  };

  const salarie = users.find((u) => String(u.id) === String(userId));
  const colonnesAcces = [
    { cle: "nom", titre: "Application" },
    {
      cle: "acces", titre: "Accès", rendu: (a) => (
        <input type="checkbox" className="k-coche" aria-label={`Accès à ${a.nom}`} checked={!!state[a.id]?.acces} disabled={!writable}
               onChange={(e) => setField(a.id, "acces", e.target.checked)} />
      ),
    },
    {
      cle: "note", titre: "Note (niveau)", rendu: (a) => (
        <input className="k-saisie" aria-label={`Note (niveau) pour ${a.nom}`} value={state[a.id]?.note || ""} disabled={!writable}
               placeholder="ex. admin, mêmes droits que..." onChange={(e) => setField(a.id, "note", e.target.value)} />
      ),
    },
    ...(writable ? [{
      cle: "enregistrer", titre: "Action", classe: "k-actions", rendu: (a) => (
        <Bouton petit aria-label={`Enregistrer l'accès à ${a.nom}`} onClick={() => save(a)}>Enregistrer</Bouton>
      ),
    }] : []),
  ];
  const colonnesCatalogue = [
    { cle: "nom", titre: "Application" },
    { cle: "description", titre: "Description", rendu: (a) => a.description || "-" },
    { cle: "entite", titre: "Entité", rendu: (a) => entiteNom(a.entite_id) },
    { cle: "actif", titre: "État", rendu: (a) => <BadgeStatut ton={a.actif ? "ok" : "neutre"}>{a.actif ? "Active" : "Inactive"}</BadgeStatut> },
    {
      cle: "periode", titre: "Période de revue", rendu: (a) => (
        <div className="k-rangee">
          <select className="k-saisie" aria-label={`Période de revue de ${a.nom}`}
                  value={periodesChoisies[a.id] ?? cleChoix(a.revue_periode_mois)} disabled={periodeGlobale === null}
                  onChange={(e) => { const valeur = e.target.value; setPeriodesChoisies((c) => ({ ...c, [a.id]: valeur })); }}>
            <option value="globale">{periodeGlobale === null ? "Globale" : libellePeriodeApplication(null, periodeGlobale)}</option>
            {PERIODES.map((p) => <option key={p} value={String(p)}>{libellePeriodeApplication(p, periodeGlobale)}</option>)}
          </select>
          <Bouton petit aria-label={`Appliquer la période de revue de ${a.nom}`} disabled={periodeGlobale === null}
                  onClick={(e) => appliquerPeriode(a, periodesChoisies[a.id] ?? cleChoix(a.revue_periode_mois), e.currentTarget)}>Appliquer</Bouton>
        </div>
      ),
    },
    {
      cle: "actions", titre: "Actions", classe: "k-actions", rendu: (a) => (
        <div className="k-rangee">
          <Bouton petit aria-label={`Modifier l'application ${a.nom}`} onClick={() => ouvrirModification(a)}>Modifier…</Bouton>
          <Bouton petit variante="danger-discret" aria-label={`Supprimer l'application ${a.nom}`} onClick={() => supprimerApp(a)}>Supprimer…</Bouton>
        </div>
      ),
    },
  ];

  return (
    <div>
      <div className="k-entete-page">
        <h1>Accès applicatifs</h1>
        {isIT && <Bouton variante="principal" onClick={ouvrirAjout}>Ajouter une application…</Bouton>}
      </div>
      <Feedback err={err} msg={msg} />

      <section className="card k-pile" aria-labelledby="titre-acces-salarie">
        <h2 id="titre-acces-salarie">Accès d'un salarié</h2>
        <Champ libelle="Salarié" element="select" className="k-champ-moyen" value={userId} onChange={(e) => setUserId(e.target.value)}>
          <option value="">Choisissez un salarié</option>
          {users.map((u) => <option key={u.id} value={u.id}>{nomSalarie(u)}</option>)}
        </Champ>
        {userId && (apps.length === 0
          ? <p className="muted">Aucune application dans le catalogue.</p>
          : <Tableau legende={`Applications de ${salarie ? nomSalarie(salarie) : "ce salarié"}`} colonnes={colonnesAcces} lignes={apps} empilable />)}
      </section>

      {isIT && (
        <section className="card k-pile" aria-labelledby="titre-catalogue">
          <h2 id="titre-catalogue">Catalogue des applications</h2>
          {apps.length === 0 ? <p className="muted">Aucune application : ajoutez la première.</p> : (
            <>
              <Tableau legende="Applications du catalogue" legendeMasquee colonnes={colonnesCatalogue} lignes={apps} empilable />
              <p className="k-aide">
                « Globale » suit la période de revue réglée dans Paramétrage, Revue des accès{periodeGlobale ? ` (actuellement ${libellePeriode(periodeGlobale)})` : ""}.
                Une période propre, plus courte ou plus longue, remplace la période globale pour cette application ; chaque changement est confirmé et tracé dans le journal d'audit.
              </p>
            </>
          )}
        </section>
      )}

      {isIT && (
        <Feuille ouverte={feuilleOuverte} onFermer={fermerFeuille} titre={appEditing ? `Modifier l'application ${appEditing.nom}` : "Ajouter une application"}>
          <FormulaireApplication form={appForm} setForm={setAppForm} editing={appEditing} entites={entites}
                                 erreur={errFeuille} envoi={envoi} onSubmit={enregistrerApp} onAnnuler={fermerFeuille} />
        </Feuille>
      )}
    </div>
  );
}

function FormulaireApplication({ form, setForm, editing, entites, erreur, envoi, onSubmit, onAnnuler }) {
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  return (
    <form className="k-formulaire" onSubmit={onSubmit}>
      <Champ libelle="Nom" value={form.nom} onChange={set("nom")} required />
      <Champ libelle="Description" value={form.description} onChange={set("description")} />
      <Champ libelle="Entité concernée" element="select" value={form.entite_id} onChange={set("entite_id")}>
        <option value="">Toutes</option>
        {entites.map((x) => <option key={x.id} value={x.id}>{x.nom}</option>)}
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
