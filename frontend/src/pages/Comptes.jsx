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

import { useEffect, useId, useState } from "react";
import { api, champErreur, errorText } from "../api.js";
import { useAuth } from "../auth.jsx";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { useFocusErreur } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Interrupteur from "../components/charte/Interrupteur.jsx";
import PanneauDetail from "../components/charte/PanneauDetail.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { t, tn } from "../i18n.js";
import {
  actionsCompte, corpsCreationCompte, corpsModificationCompte, editionCompte, horodatage, libellePerimetre, libelleRole, origineCompte,
  ROLES_COMPTE,
} from "../pilotage.js";

const VIDE = { username: "", nom_affiche: "", email: "", role: "rh", portee: { globale: false, ids: [] } };

// Gestion des comptes (informatique) : comptes nominatifs, mot de passe provisoire affiche une seule fois.
// Liste, inspecteur a cote (detail et actions du compte), creation et modification dans une feuille.
export default function Comptes() {
  const { user } = useAuth();
  const confirmer = useConfirm();
  const [items, setItems] = useState([]);
  const [entites, setEntites] = useState([]);
  const [creation, setCreation] = useState(false);
  const [form, setForm] = useState(VIDE);
  const [edition, setEdition] = useState(null);   // compte en modification dans la feuille
  const [liaison, setLiaison] = useState(null);   // { compte, upn } : feuille « Lier à Microsoft 365 »
  const [secret, setSecret] = useState(null);
  const [copied, setCopied] = useState(false);
  const [detailId, setDetailId] = useState(null);
  const [errFeuille, setErrFeuille] = useState(null);
  const [champErr, setChampErr] = useState(null);
  const [envoi, setEnvoi] = useState(false);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);

  const load = () => api.get("/auth/accounts").then(setItems).catch((e) => setErr(errorText(e)));
  useEffect(() => { load(); api.get("/entites").then(setEntites).catch(() => {}); }, []);

  const clear = () => { setErr(null); setMsg(null); setErrFeuille(null); setChampErr(null); };
  useFocusErreur(errFeuille, champErr);
  const showSecret = (username, pwd) => { setSecret({ username, pwd }); setCopied(false); };
  const detail = items.find((a) => a.id === detailId) || null;

  // Envoi depuis une feuille : l'erreur reste dans la feuille, ouverte ; pas de double envoi.
  const envoyer = async (action) => {
    if (envoi) return;
    clear(); setEnvoi(true);
    try { await action(); } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); } finally { setEnvoi(false); }
  };

  const create = (e) => {
    e.preventDefault();
    envoyer(async () => {
      const r = await api.post("/auth/accounts", corpsCreationCompte(form));
      setForm(VIDE);
      setCreation(false);
      showSecret(r.username, r.mot_de_passe_provisoire);
      setMsg(t("comptes.acces.cree", { username: r.username }));
      load();
    });
  };

  const enregistrerModification = (e) => {
    e.preventDefault();
    envoyer(async () => {
      await api.put(`/auth/accounts/${edition.id}`, corpsModificationCompte(edition));
      setMsg(t("comptes.acces.modifie", { username: edition.username }));
      setEdition(null);
      load();
    });
  };

  const update = async (a, patch, okMsg) => {
    clear();
    try {
      await api.put(`/auth/accounts/${a.id}`, patch);
      if (okMsg) setMsg(okMsg);
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const reset = async (a) => {
    const ok = await confirmer({
      title: t("comptes.acces.reset_titre", { username: a.username }),
      message: t("comptes.acces.reset_msg"),
      confirmLabel: t("comptes.acces.reset_confirmer"),
    });
    if (!ok) return;
    clear();
    try {
      const r = await api.post(`/auth/accounts/${a.id}/reset-password`, {});
      showSecret(a.username, r.mot_de_passe_provisoire);
      setMsg(t("comptes.acces.reset_ok", { username: a.username }));
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const link = (e) => {
    e.preventDefault();
    const { compte, upn } = liaison;
    envoyer(async () => {
      await api.post(`/auth/accounts/${compte.id}/lier-sso`, { upn });
      setMsg(t("comptes.acces.liaison_ok", { upn, username: compte.username }));
      setLiaison(null);
      load();
    });
  };

  const unlink = async (a) => {
    const ok = await confirmer({
      title: t("comptes.acces.delier_titre", { username: a.username }),
      message: t("comptes.acces.delier_msg"),
      confirmLabel: t("comptes.acces.delier_confirmer"),
    });
    if (!ok) return;
    clear();
    try { await api.post(`/auth/accounts/${a.id}/delier-sso`, {}); setMsg(t("comptes.acces.delier_ok", { username: a.username })); load(); } catch (ex) { setErr(errorText(ex)); }
  };

  const confirmerAdresse = async (a) => {
    const ok = await confirmer({
      title: t("comptes.acces.adresse_titre", { adresse: a.email, nom: a.nom_affiche || a.username }),
      message: t("comptes.acces.adresse_msg"),
    });
    if (!ok) return;
    await update(a, { adresse_confirmee: a.email }, t("comptes.acces.adresse_ok"));
    document.querySelector(".k-panneau-tete h2")?.focus();   // le bouton disparait avec l'encadre
  };

  const desactiver = async (a) => {
    const ok = await confirmer({
      title: t("comptes.acces.desactiver_titre", { username: a.username }),
      message: t("comptes.acces.desactiver_msg"),
      confirmLabel: t("comptes.acces.desactiver_confirmer"),
    });
    if (ok) update(a, { actif: false }, t("comptes.acces.desactiver_ok", { username: a.username }));
  };

  const copy = async () => {
    try { await navigator.clipboard.writeText(secret.pwd); setCopied(true); } catch { setCopied(false); }
  };

  const generic = items.find((a) => a.username === "admin" && !a.nom_affiche && a.actif);

  const colonnes = [
    {
      cle: "username", titre: t("comptes.acces.col_identifiant"), rendu: (a) => (
        <span className="k-badges"><span className="k-id">{a.username}</span>{a.username === user.username && <BadgeStatut ton="info">{t("comptes.acces.vous")}</BadgeStatut>}</span>
      ),
    },
    { cle: "nom_affiche", titre: t("comptes.acces.col_nom"), rendu: (a) => a.nom_affiche || "-" },
    { cle: "role", titre: t("comptes.acces.col_role"), rendu: (a) => libelleRole(a.role) },
    { cle: "perimetre", titre: t("comptes.acces.col_perimetre"), rendu: (a) => libellePerimetre(a, entites) },
    { cle: "origine", titre: t("comptes.acces.col_origine"), rendu: (a) => <BadgeStatut ton="neutre">{origineCompte(a)}</BadgeStatut> },
    { cle: "etat", titre: t("comptes.acces.col_etat"), rendu: (a) => <EtatCompte compte={a} /> },
    { cle: "derniere_connexion", titre: t("comptes.acces.col_derniere_connexion"), rendu: (a) => <span className="chiffres">{horodatage(a.derniere_connexion)}</span> },
  ];

  return (
    <div>
      <div className="k-entete-page">
        <h1>{t("comptes.acces.titre")}</h1>
        <Bouton variante="principal" onClick={() => { clear(); setForm(VIDE); setCreation(true); }}>{t("comptes.acces.nouveau_btn")}</Bouton>
      </div>
      <p className="k-intro">{t("comptes.acces.intro")}</p>
      <Feedback err={err} msg={msg} />

      {generic && (
        <p className="k-encadre attention k-marge-bas">{t("comptes.acces.alerte_admin")}</p>
      )}

      <div className={detail ? "k-avec-panneau" : undefined}>
        <section className="card" aria-labelledby="titre-liste-comptes">
          <div className="k-entete-liste">
            <h2 id="titre-liste-comptes">{t("comptes.acces.section_titre")}</h2>
            <p className="muted">{tn("comptes.nb.compte", items.length)}</p>
          </div>
          <p className="muted">{t("comptes.acces.aide_ouvrir")}</p>
          <Tableau legende={t("comptes.acces.titre")} legendeMasquee colonnes={colonnes} lignes={items} empilable vide={t("comptes.acces.vide")}
                   onOuvrir={(a) => setDetailId(a.id)} onActualiser={load} ligneActive={detailId ?? undefined} idLigne={(a) => `compte-${a.id}`} />
        </section>
        {detail && (
          <InspecteurCompte key={detail.id} compte={detail} entites={entites} moi={detail.username === user.username}
                            onFermer={() => setDetailId(null)}
                            onModifier={() => { clear(); setEdition(editionCompte(detail)); }}
                            onReinitialiser={() => reset(detail)}
                            onLier={() => { clear(); setLiaison({ compte: detail, upn: detail.sso_upn || "" }); }}
                            onDelier={() => unlink(detail)}
                            onConfirmerAdresse={() => confirmerAdresse(detail)}
                            onDesactiver={() => desactiver(detail)}
                            onReactiver={() => update(detail, { actif: true }, t("comptes.acces.reactiver_ok", { username: detail.username }))}
                            onSecours={(v) => update(detail, { secours: v }, t(v ? "comptes.acces.secours_active" : "comptes.acces.secours_retire", { username: detail.username }))} />
        )}
      </div>

      <Feuille ouverte={creation} onFermer={() => setCreation(false)} titre={t("comptes.acces.feuille_nouveau")}>
        <FormulaireCompte valeur={form} onChange={setForm} entites={entites} creation erreur={errFeuille} envoi={envoi}
                          onSubmit={create} onAnnuler={() => setCreation(false)} />
      </Feuille>

      <Feuille ouverte={!!edition} onFermer={() => setEdition(null)} titre={edition ? t("comptes.acces.feuille_modifier", { username: edition.username }) : t("comptes.acces.feuille_modifier_defaut")}>
        {edition && (
          <FormulaireCompte valeur={edition} onChange={setEdition} entites={entites} roleVerrouille={edition.sso_lie} erreur={errFeuille} envoi={envoi}
                            onSubmit={enregistrerModification} onAnnuler={() => setEdition(null)} />
        )}
      </Feuille>

      <Feuille ouverte={!!liaison} onFermer={() => setLiaison(null)} titre={liaison ? t("comptes.acces.feuille_lier", { username: liaison.compte.username }) : t("comptes.acces.feuille_lier_defaut")}>
        {liaison && (
          <form className="k-formulaire" onSubmit={link}>
            <Champ libelle={t("comptes.acces.m365_libelle")} value={liaison.upn} placeholder={t("comptes.acces.m365_placeholder")} required spellCheck={false}
                   aide={t("comptes.acces.m365_aide")}
                   onChange={(e) => setLiaison({ ...liaison, upn: e.target.value })} />
            {errFeuille && <p className="k-msg-erreur" role="alert">{`! ${errFeuille}`}</p>}
            <div className="k-rangee fin">
              <Bouton onClick={() => setLiaison(null)}>{t("commun.annuler")}</Bouton>
              <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={envoi}>{t("comptes.acces.lier_btn")}</Bouton>
            </div>
          </form>
        )}
      </Feuille>

      {/* Mot de passe montre une seule fois : Echap ne ferme pas, seul le bouton « J'ai noté » le fait. */}
      <Feuille ouverte={!!secret} onFermer={() => setSecret(null)} echapFerme={false} titre={t("comptes.acces.mdp_titre")}>
        {secret && (
          <form className="k-formulaire" onSubmit={(e) => { e.preventDefault(); setSecret(null); }}>
            <p>
              {t("comptes.acces.mdp_intro_avant")}<strong className="k-id">{secret.username}</strong>{t("comptes.acces.mdp_intro_milieu")}<strong>{t("comptes.acces.mdp_une_fois")}</strong>{t("comptes.acces.mdp_intro_apres")}
            </p>
            <p className="k-secret-affiche"><code className="k-id">{secret.pwd}</code></p>
            <div className="k-rangee fin">
              <Bouton onClick={copy}>{copied ? t("comptes.acces.copie") : t("comptes.acces.copier")}</Bouton>
              <Bouton variante="principal" type="submit">{t("comptes.acces.mdp_note_btn")}</Bouton>
            </div>
          </form>
        )}
      </Feuille>
    </div>
  );
}

function EtatCompte({ compte }) {
  return (
    <span className="k-badges">
      <BadgeStatut ton={compte.actif ? "ok" : "danger"}>{compte.actif ? t("comptes.acces.etat_actif") : t("comptes.acces.etat_desactive")}</BadgeStatut>
      {compte.must_change_password && <BadgeStatut ton="attention">{t("comptes.acces.etat_mdp_changer")}</BadgeStatut>}
      {compte.adresse_a_confirmer && <BadgeStatut ton="attention">{t("comptes.acces.adresse_a_confirmer")}</BadgeStatut>}
    </span>
  );
}

// Inspecteur d'un compte : son detail et ses actions (memes conditions qu'avant la charte, verifiees par le serveur).
function InspecteurCompte({ compte, entites, moi, onFermer, onModifier, onReinitialiser, onLier, onDelier, onDesactiver, onReactiver, onSecours, onConfirmerAdresse }) {
  const actions = actionsCompte(compte, moi);
  return (
    <PanneauDetail titre={compte.nom_affiche || compte.username} onFermer={onFermer}>
      <EtatCompte compte={compte} />
      {compte.adresse_a_confirmer && (
        <div className="k-encadre attention">
          <p>{t("comptes.acces.adresse_alerte")}</p>
          <Bouton variante="principal" onClick={onConfirmerAdresse}>{t("comptes.acces.adresse_bouton")}</Bouton>
        </div>
      )}
      <dl className="k-liste-def">
        <dt>{t("comptes.acces.col_identifiant")}</dt><dd className="k-id">{compte.username}</dd>
        <dt>{t("comptes.fiche.champ_email")}</dt><dd>{compte.email || "-"}</dd>
        <dt>{t("comptes.acces.col_role")}</dt><dd>{libelleRole(compte.role)}</dd>
        <dt>{t("comptes.acces.col_perimetre")}</dt><dd>{libellePerimetre(compte, entites)}</dd>
        <dt>{t("comptes.acces.col_origine")}</dt><dd>{origineCompte(compte)}</dd>
        {compte.sso_upn && <><dt>Microsoft 365</dt><dd><span className="k-id k-coupe">{compte.sso_upn}</span>{compte.sso_lie ? "" : t("comptes.acces.m365_en_attente")}</dd></>}
        <dt>{t("comptes.acces.col_derniere_connexion")}</dt><dd className="chiffres">{horodatage(compte.derniere_connexion)}</dd>
      </dl>
      {actions.secours && (
        <Interrupteur libelle={t("comptes.acces.secours_libelle")} coche={compte.secours} onChange={onSecours}
                      aide={t("comptes.acces.secours_aide")} />
      )}
      <div className="k-rangee">
        <Bouton onClick={onModifier}>{t("comptes.fiche.modifier")}</Bouton>
        {actions.reinitialiser && <Bouton onClick={onReinitialiser}>{t("comptes.acces.reset_btn")}</Bouton>}
        {actions.lier && <Bouton onClick={onLier}>{t("comptes.acces.lier_action")}</Bouton>}
        {actions.delier && <Bouton onClick={onDelier}>{t("comptes.acces.delier_action")}</Bouton>}
        {actions.desactiver && <Bouton onClick={onDesactiver}>{t("comptes.acces.desactiver_action")}</Bouton>}
        {actions.reactiver && <Bouton onClick={onReactiver}>{t("comptes.acces.reactiver_action")}</Bouton>}
      </div>
    </PanneauDetail>
  );
}

// Formulaire de la feuille, creation ou modification. Un compte informatique couvre toute l'organisation.
function FormulaireCompte({ valeur, onChange, entites, creation = false, roleVerrouille = false, erreur, envoi, onSubmit, onAnnuler }) {
  const set = (k) => (e) => onChange({ ...valeur, [k]: e.target.value });
  return (
    <form className="k-formulaire" onSubmit={onSubmit}>
      <div className="k-grille-form">
        {creation && (
          <Champ libelle={t("comptes.acces.col_identifiant")} value={valeur.username} onChange={set("username")} placeholder={t("comptes.acces.identifiant_placeholder")} required spellCheck={false}
                 aide={t("comptes.acces.identifiant_aide")} className="k-pleine" />
        )}
        <Champ libelle={t("comptes.acces.nom_personne")} value={valeur.nom_affiche} maxLength={120} onChange={set("nom_affiche")} />
        <Champ libelle={t("comptes.fiche.champ_email")} type="email" value={valeur.email} onChange={set("email")}
               readOnly={valeur.role === "demandeur"}
               aide={valeur.role === "demandeur" ? t("comptes.acces.email_fiche_aide") : undefined} />
        <Champ libelle={t("comptes.acces.col_role")} element="select" value={valeur.role} onChange={set("role")} disabled={roleVerrouille}
               aide={roleVerrouille ? t("comptes.acces.role_verrouille_aide") : undefined}>
          {ROLES_COMPTE.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </Champ>
        {valeur.role !== "informatique" && (
          <div className="k-pleine">
            <ChoixPerimetre valeur={valeur.portee} entites={entites} onChange={(portee) => onChange({ ...valeur, portee })} />
          </div>
        )}
      </div>
      {erreur && <p className="k-msg-erreur" role="alert">{`! ${erreur}`}</p>}
      <div className="k-rangee fin">
        <Bouton onClick={onAnnuler}>{t("commun.annuler")}</Bouton>
        <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={envoi}>{creation ? t("comptes.acces.creer_btn") : t("commun.enregistrer")}</Bouton>
      </div>
    </form>
  );
}

// Perimetre d'un compte RH ou lecture : toute l'organisation, ou des entites choisies (sous-entites incluses).
function ChoixPerimetre({ valeur, entites, onChange }) {
  const { globale, ids } = valeur;
  const nom = useId();
  const basculer = (id) => onChange({ globale: false, ids: ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id] });
  return (
    <fieldset className="k-groupe-cases">
      <legend>{t("comptes.acces.col_perimetre")}</legend>
      <label className="k-case"><input type="radio" name={nom} checked={globale} onChange={() => onChange({ globale: true, ids: [] })} />{t("comptes.acces.perimetre_toute")}</label>
      <label className="k-case"><input type="radio" name={nom} checked={!globale} onChange={() => onChange({ globale: false, ids })} />{t("comptes.acces.perimetre_choisies")}</label>
      {!globale && (
        entites.length === 0
          ? <p className="k-aide k-retrait">{t("comptes.acces.perimetre_aucune_entite")}</p>
          : (
            <ul className="k-liste-cases k-retrait k-colonnes-cases">
              {entites.map((e) => (
                <li key={e.id}><label className="k-case"><input type="checkbox" checked={ids.includes(e.id)} onChange={() => basculer(e.id)} />{e.nom}</label></li>
              ))}
            </ul>
          )
      )}
    </fieldset>
  );
}
