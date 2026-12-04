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
import { compter } from "../format.js";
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
      setMsg(`Compte ${r.username} créé.`);
      load();
    });
  };

  const enregistrerModification = (e) => {
    e.preventDefault();
    envoyer(async () => {
      await api.put(`/auth/accounts/${edition.id}`, corpsModificationCompte(edition));
      setMsg(`Compte ${edition.username} modifié.`);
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
      title: `Réinitialiser le mot de passe de ${a.username} ?`,
      message: "Un mot de passe provisoire est généré et ses sessions ouvertes sont fermées.",
      confirmLabel: "Confirmer la réinitialisation",
    });
    if (!ok) return;
    clear();
    try {
      const r = await api.post(`/auth/accounts/${a.id}/reset-password`, {});
      showSecret(a.username, r.mot_de_passe_provisoire);
      setMsg(`Mot de passe de ${a.username} réinitialisé : ses sessions ouvertes sont fermées.`);
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const link = (e) => {
    e.preventDefault();
    const { compte, upn } = liaison;
    envoyer(async () => {
      await api.post(`/auth/accounts/${compte.id}/lier-sso`, { upn });
      setMsg(`Liaison préparée : la première connexion Microsoft 365 de ${upn} sera rattachée au compte ${compte.username}.`);
      setLiaison(null);
      load();
    });
  };

  const unlink = async (a) => {
    const ok = await confirmer({
      title: `Délier ${a.username} de Microsoft 365 ?`,
      message: "Le compte ne pourra plus se connecter par Microsoft 365 tant qu'il n'est pas lié à nouveau.",
      confirmLabel: "Confirmer",
    });
    if (!ok) return;
    clear();
    try { await api.post(`/auth/accounts/${a.id}/delier-sso`, {}); setMsg(`Compte ${a.username} délié de Microsoft 365.`); load(); } catch (ex) { setErr(errorText(ex)); }
  };

  const desactiver = async (a) => {
    const ok = await confirmer({
      title: `Désactiver le compte ${a.username} ?`,
      message: "Ses sessions ouvertes sont fermées immédiatement. Le compte reste dans les journaux et peut être réactivé.",
      confirmLabel: "Confirmer la désactivation",
    });
    if (ok) update(a, { actif: false }, `Compte ${a.username} désactivé.`);
  };

  const copy = async () => {
    try { await navigator.clipboard.writeText(secret.pwd); setCopied(true); } catch { setCopied(false); }
  };

  const generic = items.find((a) => a.username === "admin" && !a.nom_affiche && a.actif);

  const colonnes = [
    {
      cle: "username", titre: "Identifiant", rendu: (a) => (
        <span className="k-badges"><span className="k-id">{a.username}</span>{a.username === user.username && <BadgeStatut ton="info">Vous</BadgeStatut>}</span>
      ),
    },
    { cle: "nom_affiche", titre: "Nom", rendu: (a) => a.nom_affiche || "-" },
    { cle: "role", titre: "Rôle", rendu: (a) => libelleRole(a.role) },
    { cle: "perimetre", titre: "Périmètre", rendu: (a) => libellePerimetre(a, entites) },
    { cle: "origine", titre: "Origine", rendu: (a) => <BadgeStatut ton="neutre">{origineCompte(a)}</BadgeStatut> },
    { cle: "etat", titre: "État", rendu: (a) => <EtatCompte compte={a} /> },
    { cle: "derniere_connexion", titre: "Dernière connexion", rendu: (a) => <span className="chiffres">{horodatage(a.derniere_connexion)}</span> },
  ];

  return (
    <div>
      <div className="k-entete-page">
        <h1>Comptes</h1>
        <Bouton variante="principal" onClick={() => { clear(); setForm(VIDE); setCreation(true); }}>Nouveau compte…</Bouton>
      </div>
      <p className="k-intro">
        Les comptes ne se suppriment pas (les journaux d'audit y font référence) : on les désactive. Changer le rôle, réinitialiser
        le mot de passe ou désactiver un compte ferme immédiatement ses sessions ouvertes.
      </p>
      <Feedback err={err} msg={msg} />

      {generic && (
        <p className="k-encadre attention k-marge-bas">
          Le compte générique « admin » existe encore. Créez des comptes nominatifs (un par personne), puis désactivez-le
          depuis un autre compte informatique.
        </p>
      )}

      <div className={detail ? "k-avec-panneau" : undefined}>
        <section className="card" aria-labelledby="titre-liste-comptes">
          <div className="k-entete-liste">
            <h2 id="titre-liste-comptes">Liste des comptes</h2>
            <p className="muted">{compter(items.length, "compte")}</p>
          </div>
          <p className="muted">Entrée ou un clic ouvre le détail d'un compte.</p>
          <Tableau legende="Comptes" legendeMasquee colonnes={colonnes} lignes={items} empilable vide="Aucun compte."
                   onOuvrir={(a) => setDetailId(a.id)} onActualiser={load} ligneActive={detailId ?? undefined} idLigne={(a) => `compte-${a.id}`} />
        </section>
        {detail && (
          <InspecteurCompte key={detail.id} compte={detail} entites={entites} moi={detail.username === user.username}
                            onFermer={() => setDetailId(null)}
                            onModifier={() => { clear(); setEdition(editionCompte(detail)); }}
                            onReinitialiser={() => reset(detail)}
                            onLier={() => { clear(); setLiaison({ compte: detail, upn: detail.sso_upn || "" }); }}
                            onDelier={() => unlink(detail)}
                            onDesactiver={() => desactiver(detail)}
                            onReactiver={() => update(detail, { actif: true }, `Compte ${detail.username} réactivé.`)}
                            onSecours={(v) => update(detail, { secours: v }, `Compte ${detail.username} : secours ${v ? "activé" : "retiré"}.`)} />
        )}
      </div>

      <Feuille ouverte={creation} onFermer={() => setCreation(false)} titre="Nouveau compte">
        <FormulaireCompte valeur={form} onChange={setForm} entites={entites} creation erreur={errFeuille} envoi={envoi}
                          onSubmit={create} onAnnuler={() => setCreation(false)} />
      </Feuille>

      <Feuille ouverte={!!edition} onFermer={() => setEdition(null)} titre={edition ? `Modifier le compte ${edition.username}` : "Modifier le compte"}>
        {edition && (
          <FormulaireCompte valeur={edition} onChange={setEdition} entites={entites} roleVerrouille={edition.sso_lie} erreur={errFeuille} envoi={envoi}
                            onSubmit={enregistrerModification} onAnnuler={() => setEdition(null)} />
        )}
      </Feuille>

      <Feuille ouverte={!!liaison} onFermer={() => setLiaison(null)} titre={liaison ? `Lier ${liaison.compte.username} à Microsoft 365` : "Lier à Microsoft 365"}>
        {liaison && (
          <form className="k-formulaire" onSubmit={link}>
            <Champ libelle="Compte Microsoft 365" value={liaison.upn} placeholder="prenom.nom@domaine" required spellCheck={false}
                   aide="La première connexion Microsoft 365 de ce compte sera rattachée au compte Kikan."
                   onChange={(e) => setLiaison({ ...liaison, upn: e.target.value })} />
            {errFeuille && <p className="k-msg-erreur" role="alert">{`! ${errFeuille}`}</p>}
            <div className="k-rangee fin">
              <Bouton onClick={() => setLiaison(null)}>Annuler</Bouton>
              <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={envoi}>Lier</Bouton>
            </div>
          </form>
        )}
      </Feuille>

      {/* Mot de passe montre une seule fois : Echap ne ferme pas, seul le bouton « J'ai noté » le fait. */}
      <Feuille ouverte={!!secret} onFermer={() => setSecret(null)} echapFerme={false} titre="Mot de passe provisoire">
        {secret && (
          <form className="k-formulaire" onSubmit={(e) => { e.preventDefault(); setSecret(null); }}>
            <p>
              Mot de passe provisoire de <strong className="k-id">{secret.username}</strong> : il <strong>n'est affiché qu'une seule fois</strong>.
              Transmettez-le à la personne ; elle devra le remplacer à sa première connexion.
            </p>
            <p className="k-secret-affiche"><code className="k-id">{secret.pwd}</code></p>
            <div className="k-rangee fin">
              <Bouton onClick={copy}>{copied ? "Copié" : "Copier"}</Bouton>
              <Bouton variante="principal" type="submit">J'ai noté le mot de passe</Bouton>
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
      <BadgeStatut ton={compte.actif ? "ok" : "danger"}>{compte.actif ? "Actif" : "Désactivé"}</BadgeStatut>
      {compte.must_change_password && <BadgeStatut ton="attention">Mot de passe à changer</BadgeStatut>}
    </span>
  );
}

// Inspecteur d'un compte : son detail et ses actions (memes conditions qu'avant la charte, verifiees par le serveur).
function InspecteurCompte({ compte, entites, moi, onFermer, onModifier, onReinitialiser, onLier, onDelier, onDesactiver, onReactiver, onSecours }) {
  const actions = actionsCompte(compte, moi);
  return (
    <PanneauDetail titre={compte.nom_affiche || compte.username} onFermer={onFermer}>
      <EtatCompte compte={compte} />
      <dl className="k-liste-def">
        <dt>Identifiant</dt><dd className="k-id">{compte.username}</dd>
        <dt>E-mail</dt><dd>{compte.email || "-"}</dd>
        <dt>Rôle</dt><dd>{libelleRole(compte.role)}</dd>
        <dt>Périmètre</dt><dd>{libellePerimetre(compte, entites)}</dd>
        <dt>Origine</dt><dd>{origineCompte(compte)}</dd>
        {compte.sso_upn && <><dt>Microsoft 365</dt><dd><span className="k-id k-coupe">{compte.sso_upn}</span>{compte.sso_lie ? "" : " (liaison en attente)"}</dd></>}
        <dt>Dernière connexion</dt><dd className="chiffres">{horodatage(compte.derniere_connexion)}</dd>
      </dl>
      {actions.secours && (
        <Interrupteur libelle="Compte de secours" coche={compte.secours} onChange={onSecours}
                      aide="Connexion par mot de passe autorisée quand le SSO est actif." />
      )}
      <div className="k-rangee">
        <Bouton onClick={onModifier}>Modifier…</Bouton>
        {actions.reinitialiser && <Bouton onClick={onReinitialiser}>Réinitialiser le mot de passe…</Bouton>}
        {actions.lier && <Bouton onClick={onLier}>Lier à Microsoft 365…</Bouton>}
        {actions.delier && <Bouton onClick={onDelier}>Délier de Microsoft 365…</Bouton>}
        {actions.desactiver && <Bouton onClick={onDesactiver}>Désactiver…</Bouton>}
        {actions.reactiver && <Bouton onClick={onReactiver}>Réactiver</Bouton>}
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
          <Champ libelle="Identifiant" value={valeur.username} onChange={set("username")} placeholder="prenom.nom" required spellCheck={false}
                 aide="3 à 64 caractères, minuscules, chiffres et . _ - @ (non modifiable ensuite). Un mot de passe provisoire est généré." className="k-pleine" />
        )}
        <Champ libelle="Nom de la personne" value={valeur.nom_affiche} maxLength={120} onChange={set("nom_affiche")} />
        <Champ libelle="E-mail" type="email" value={valeur.email} onChange={set("email")} />
        <Champ libelle="Rôle" element="select" value={valeur.role} onChange={set("role")} disabled={roleVerrouille}
               aide={roleVerrouille ? "Rôle géré par Microsoft 365." : undefined}>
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
        <Bouton onClick={onAnnuler}>Annuler</Bouton>
        <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={envoi}>{creation ? "Créer le compte" : "Enregistrer"}</Bouton>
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
      <legend>Périmètre</legend>
      <label className="k-case"><input type="radio" name={nom} checked={globale} onChange={() => onChange({ globale: true, ids: [] })} />Toute l'organisation</label>
      <label className="k-case"><input type="radio" name={nom} checked={!globale} onChange={() => onChange({ globale: false, ids })} />Entités choisies (sous-entités incluses)</label>
      {!globale && (
        entites.length === 0
          ? <p className="k-aide k-retrait">Aucune entité : créez-en dans la page Entités.</p>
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
