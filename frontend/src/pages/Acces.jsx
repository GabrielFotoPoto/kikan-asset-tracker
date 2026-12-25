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
import { formaterDate, formaterJour } from "../format.js";
import { t } from "../i18n.js";
import { nomSalarie, tonDeClasse } from "../personnes.js";
import { avertissementApplication, badgeEtatApplication, cleChoix, libellePeriode, libellePeriodeApplication } from "../revuePeriode.js";
import {
  brouillonDe, cleBrouillon, enregistrerAvecReprise, oublierBrouillon, poserBrouillon, rechargerApresEchec,
} from "../saisieErreur.js";

const VIDE = { nom: "", description: "", entite_id: "", actif: true };
const PERIODES = [1, 3, 6, 12];

function BadgeApplication({ etat }) {
  const b = badgeEtatApplication(etat.etat, etat.jours_restants);
  return <BadgeStatut ton={tonDeClasse(b.classe)}>{b.texte}</BadgeStatut>;
}

const echeanceTexte = (e) => (e ? formaterDate(e) : t("chartes.acces.des_maintenant"));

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
  const [brouillons, setBrouillons] = useState({});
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
  useEffect(() => { setMsg(null); setBrouillons({}); loadAcces(userId).catch((e) => setErr(errorText(e))); }, [userId]);

  // --- Catalogue des applications (informatique) ---
  const reloadApps = () => api.get("/applications").then(setApps);
  const entiteNom = (id) => entites.find((e) => e.id === id)?.nom || t("chartes.commun.toutes");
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
      setMsg(t(appEditing ? "chartes.acces.msg_app_modifiee" : "chartes.acces.msg_app_ajoutee", { nom: appForm.nom }));
      fermerFeuille();
      await reloadApps();
    } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); } finally { setEnvoi(false); }
  };
  const supprimerApp = async (a) => {
    setErr(null); setMsg(null);
    const ok = await demanderSuppression({
      quoi: t("chartes.acces.supp_quoi"),
      elements: [{ cle: a.id, libelle: a.nom }],
      consequence: t("chartes.acces.supp_consequence"),
    });
    if (!ok) return;
    try {
      await api.del(`/applications/${a.id}`);
      setMsg(t("chartes.acces.msg_app_supprimee", { nom: a.nom }));
      await reloadApps();
    } catch (ex) { setErr(errorText(ex)); }
  };

  // Valeur choisie dans la liste et pas encore appliquee : changer la liste n'ouvre rien (RGAA 7.4).
  const [periodesChoisies, setPeriodesChoisies] = useState({});
  const oublierChoix = (appId) => {
    setPeriodesChoisies(({ [appId]: _, ...reste }) => reste);
    setBrouillons((b) => oublierBrouillon(b, cleBrouillon("periode", appId)));
  };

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
    const cle = cleBrouillon("periode", a.id);
    const saisie = brouillonDe(brouillons, cle) || { reference: "" };
    const avant = vue.apercu[cleChoix(vue.periode_mois)];
    const apres = vue.apercu[cleChoix(choix)];
    const alerte = avertissementApplication(vue, choix);
    const derniere = vue.derniere_revue
      ? t("chartes.acces.derniere_revue", { titre: vue.derniere_revue.titre, date: formaterJour(vue.derniere_revue.cloture_le) })
      : t("chartes.commun.aucune");
    let erreur = null;
    await enregistrerAvecReprise({
      confirmer: () => {
        declencheur.focus();  // la boite rend le focus a l'element actif a son ouverture
        return confirm({
          title: t("chartes.acces.confirm_periode_titre", {
            nom: a.nom,
            avant: libellePeriodeApplication(vue.periode_mois, vue.periode_globale),
            apres: libellePeriodeApplication(choix, vue.periode_globale),
          }),
          message: (
            <ul className="k-liste-puces muted">
              <li>{t("chartes.acces.confirm_periode_1", { derniere })}</li>
              <li>{t("chartes.acces.confirm_periode_2")}</li>
              <li>{t("chartes.acces.confirm_periode_3")}</li>
            </ul>
          ),
          erreur,
          details: (
            <div className="k-pile">
              <table className="k-tableau k-comparatif">
                <caption className="visually-hidden">{t("chartes.acces.comparatif_caption")}</caption>
                <thead><tr><td /><th scope="col">{t("chartes.acces.avant")}</th><th scope="col">{t("chartes.acces.apres")}</th></tr></thead>
                <tbody>
                  <tr><th scope="row">{t("chartes.acces.periode")}</th><td>{libellePeriodeApplication(vue.periode_mois, vue.periode_globale)}</td><td>{libellePeriodeApplication(choix, vue.periode_globale)}</td></tr>
                  <tr><th scope="row">{t("chartes.acces.prochaine_echeance")}</th><td>{echeanceTexte(avant.echeance)}</td><td>{echeanceTexte(apres.echeance)}</td></tr>
                  <tr><th scope="row">{t("chartes.acces.etat")}</th><td><BadgeApplication etat={avant} /></td><td><BadgeApplication etat={apres} /></td></tr>
                </tbody>
              </table>
              {alerte && <p className={`k-encadre ${alerte.niveau === "err" ? "danger" : "attention"}`}>{alerte.texte}</p>}
              <Champ libelle={t("chartes.acces.ref_smsi_libelle", { max: vue.reference_max })} maxLength={vue.reference_max}
                     placeholder={t("chartes.acces.ref_smsi_placeholder")} autoComplete="off"
                     defaultValue={saisie.reference} onChange={(e) => { saisie.reference = e.target.value; }}
                     aide={t("chartes.acces.ref_smsi_aide")} />
            </div>
          ),
          confirmLabel: t("chartes.acces.confirmer_changement"),
          danger: alerte?.niveau === "err",
        });
      },
      enregistrer: () => {
        setErr(null); setMsg(null);
        return api.put(`/parametres/revue-acces/applications/${a.id}`, {
          periode_mois: choix, periode_actuelle: vue.periode_mois, reference: saisie.reference.trim() || null,
        });
      },
      surSucces: async (d) => {
        setBrouillons((b) => oublierBrouillon(b, cle));
        setMsg(t("chartes.acces.msg_periode_enregistree", {
          nom: a.nom,
          periode: libellePeriodeApplication(d.periode_mois, d.periode_globale),
          echeance: echeanceTexte(d.apercu[cleChoix(d.periode_mois)].echeance),
        }));
        await reloadApps();
        oublierChoix(a.id);
      },
      surEchec: async (e, reprise) => {
        const message = errorText(e);
        setErr(message);
        if (reprise) {
          erreur = message;
          setBrouillons((b) => poserBrouillon(b, cle, { reference: saisie.reference }));
          return;
        }
        setBrouillons((b) => oublierBrouillon(b, cle));
        if (rechargerApresEchec(e)) {
          await reloadApps();
          oublierChoix(a.id);
        }
      },
      surAnnulation: () => oublierChoix(a.id),
    });
  };

  const setField = (appId, field, value) =>
    setState((s) => ({ ...s, [appId]: { ...(s[appId] || { acces: false, note: "" }), [field]: value } }));

  const save = async (a) => {
    setErr(null); setMsg(null);
    const cur = state[a.id] || { acces: false, note: "" };
    try {
      await api.post(`/users/${userId}/applications`, { application_id: a.id, acces: !!cur.acces, note: cur.note || null });
      setMsg(t("chartes.acces.msg_acces_enregistre", { nom: a.nom }));
      await loadAcces(userId);
    } catch (e) { setErr(errorText(e)); }
  };

  const salarie = users.find((u) => String(u.id) === String(userId));
  const colonnesAcces = [
    { cle: "nom", titre: t("chartes.commun.application") },
    {
      cle: "acces", titre: t("chartes.acces.col_acces"), rendu: (a) => (
        <input type="checkbox" className="k-coche" aria-label={t("chartes.acces.aria_acces", { nom: a.nom })} checked={!!state[a.id]?.acces} disabled={!writable}
               onChange={(e) => setField(a.id, "acces", e.target.checked)} />
      ),
    },
    {
      cle: "note", titre: t("chartes.acces.col_note"), rendu: (a) => (
        <input className="k-saisie" aria-label={t("chartes.acces.aria_note", { nom: a.nom })} value={state[a.id]?.note || ""} disabled={!writable}
               placeholder={t("chartes.acces.placeholder_note")} onChange={(e) => setField(a.id, "note", e.target.value)} />
      ),
    },
    ...(writable ? [{
      cle: "enregistrer", titre: t("chartes.commun.action"), classe: "k-actions", rendu: (a) => (
        <Bouton petit aria-label={t("chartes.acces.aria_enregistrer", { nom: a.nom })} onClick={() => save(a)}>{t("chartes.commun.enregistrer")}</Bouton>
      ),
    }] : []),
  ];
  const colonnesCatalogue = [
    { cle: "nom", titre: t("chartes.commun.application") },
    { cle: "description", titre: t("chartes.acces.col_description"), rendu: (a) => a.description || "-" },
    { cle: "entite", titre: t("chartes.commun.entite"), rendu: (a) => entiteNom(a.entite_id) },
    { cle: "actif", titre: t("chartes.acces.etat"), rendu: (a) => <BadgeStatut ton={a.actif ? "ok" : "neutre"}>{a.actif ? t("chartes.acces.active") : t("chartes.acces.inactive")}</BadgeStatut> },
    {
      cle: "periode", titre: t("chartes.acces.col_periode_revue"), rendu: (a) => (
        <div className="k-rangee">
          <select className="k-saisie" aria-label={t("chartes.acces.aria_periode_revue", { nom: a.nom })}
                  value={periodesChoisies[a.id] ?? cleChoix(a.revue_periode_mois)} disabled={periodeGlobale === null}
                  onChange={(e) => {
                    const valeur = e.target.value;
                    setPeriodesChoisies((c) => ({ ...c, [a.id]: valeur }));
                    setBrouillons((b) => oublierBrouillon(b, cleBrouillon("periode", a.id)));
                  }}>
            <option value="globale">{periodeGlobale === null ? t("chartes.acces.globale") : libellePeriodeApplication(null, periodeGlobale)}</option>
            {PERIODES.map((p) => <option key={p} value={String(p)}>{libellePeriodeApplication(p, periodeGlobale)}</option>)}
          </select>
          <Bouton petit aria-label={t("chartes.acces.aria_appliquer_periode", { nom: a.nom })} disabled={periodeGlobale === null}
                  onClick={(e) => appliquerPeriode(a, periodesChoisies[a.id] ?? cleChoix(a.revue_periode_mois), e.currentTarget)}>{t("chartes.acces.appliquer")}</Bouton>
        </div>
      ),
    },
    {
      cle: "actions", titre: t("chartes.commun.actions"), classe: "k-actions", rendu: (a) => (
        <div className="k-rangee">
          <Bouton petit aria-label={t("chartes.acces.aria_modifier_app", { nom: a.nom })} onClick={() => ouvrirModification(a)}>{t("chartes.commun.modifier")}</Bouton>
          <Bouton petit variante="danger-discret" aria-label={t("chartes.acces.aria_supprimer_app", { nom: a.nom })} onClick={() => supprimerApp(a)}>{t("chartes.commun.supprimer")}</Bouton>
        </div>
      ),
    },
  ];

  return (
    <div>
      <div className="k-entete-page">
        <h1>{t("chartes.acces.titre_page")}</h1>
        {isIT && <Bouton variante="principal" onClick={ouvrirAjout}>{t("chartes.acces.ajouter_app_btn")}</Bouton>}
      </div>
      <Feedback err={err} msg={msg} />

      <section className="card k-pile" aria-labelledby="titre-acces-salarie">
        <h2 id="titre-acces-salarie">{t("chartes.acces.titre_acces_salarie")}</h2>
        <Champ libelle={t("chartes.acces.salarie")} element="select" className="k-champ-moyen" value={userId} onChange={(e) => setUserId(e.target.value)}>
          <option value="">{t("chartes.acces.choisir_salarie")}</option>
          {users.map((u) => <option key={u.id} value={u.id}>{nomSalarie(u)}</option>)}
        </Champ>
        {userId && (apps.length === 0
          ? <p className="muted">{t("chartes.acces.aucune_app_catalogue")}</p>
          : <Tableau legende={t("chartes.acces.legende_apps_salarie", { nom: salarie ? nomSalarie(salarie) : t("chartes.acces.ce_salarie") })} colonnes={colonnesAcces} lignes={apps} empilable />)}
      </section>

      {isIT && (
        <section className="card k-pile" aria-labelledby="titre-catalogue">
          <h2 id="titre-catalogue">{t("chartes.acces.titre_catalogue")}</h2>
          {apps.length === 0 ? <p className="muted">{t("chartes.acces.aucune_app_ajouter")}</p> : (
            <>
              <Tableau legende={t("chartes.acces.legende_catalogue")} legendeMasquee colonnes={colonnesCatalogue} lignes={apps} empilable />
              <p className="k-aide">
                {t("chartes.acces.aide_catalogue_1")}{periodeGlobale ? t("chartes.acces.aide_catalogue_actuelle", { periode: libellePeriode(periodeGlobale) }) : ""}{t("chartes.acces.aide_catalogue_2")}
              </p>
            </>
          )}
        </section>
      )}

      {isIT && (
        <Feuille ouverte={feuilleOuverte} onFermer={fermerFeuille} titre={appEditing ? t("chartes.acces.feuille_modifier", { nom: appEditing.nom }) : t("chartes.acces.feuille_ajouter")}>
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
      <Champ libelle={t("chartes.acces.champ_nom")} value={form.nom} onChange={set("nom")} required />
      <Champ libelle={t("chartes.acces.col_description")} value={form.description} onChange={set("description")} />
      <Champ libelle={t("chartes.acces.champ_entite_concernee")} element="select" value={form.entite_id} onChange={set("entite_id")}>
        <option value="">{t("chartes.commun.toutes")}</option>
        {entites.map((x) => <option key={x.id} value={x.id}>{x.nom}</option>)}
      </Champ>
      <label className="k-case">
        <input type="checkbox" checked={form.actif} onChange={(e) => setForm({ ...form, actif: e.target.checked })} />{t("chartes.acces.active")}
      </label>
      {erreur && <p className="k-msg-erreur" role="alert">{`! ${erreur}`}</p>}
      <div className="k-rangee fin">
        <Bouton onClick={onAnnuler}>{t("chartes.commun.annuler")}</Bouton>
        <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={envoi}>{editing ? t("chartes.commun.enregistrer") : t("chartes.commun.ajouter")}</Bouton>
      </div>
    </form>
  );
}
