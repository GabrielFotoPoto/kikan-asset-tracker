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
import { api, errorText, setSession } from "../api.js";
import { t } from "../i18n.js";
import { messageConnexion } from "../connexion.js";
import { consommerSessionExpiree } from "../sessionChrono.js";
import { MessageErreur } from "../components/State.jsx";

// Motifs de refus renvoyes par la connexion Microsoft 365 (?sso_erreur=...).
const SSO_ERRORS = {
  role: "Votre compte Microsoft 365 n'a pas de rôle Kikan (Kikan.IT, Kikan.RH ou Kikan.Demandeur) : contactez l'administrateur.",
  mfa: "L'authentification multifacteur Microsoft est requise pour accéder à Kikan.",
  compte: "Accès non provisionné dans Kikan : contactez l'administrateur.",
  jeton: "La réponse de Microsoft n'a pas pu être vérifiée. Réessayez ; si le problème persiste, contactez l'administrateur.",
  session: "La connexion a expiré ou a été interrompue. Réessayez.",
  idp: "Microsoft a refusé ou annulé la connexion.",
  echange: "L'échange avec Microsoft a échoué. Réessayez ou contactez l'administrateur.",
  reseau: "Microsoft est injoignable depuis le serveur Kikan. Contactez l'administrateur.",
  config: "La connexion Microsoft 365 n'est pas correctement configurée. Contactez l'administrateur.",
  desactive: "La connexion Microsoft 365 est désactivée. Utilisez votre identifiant et mot de passe ou contactez l'administrateur.",
  trop_de_tentatives: "Trop de tentatives, réessayez dans quelques minutes.",
};

export default function Login({ onLogin, icone }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const [sso, setSso] = useState({ actif: false, mode_local: "autorise" });
  const [showLocal, setShowLocal] = useState(true);
  const [resetDispo, setResetDispo] = useState(false);
  const [oubli, setOubli] = useState(false);
  const [ident, setIdent] = useState("");
  const [info, setInfo] = useState(null);
  const champMotDePasse = useRef(null);

  useEffect(() => {
    const code = new URLSearchParams(window.location.search).get("sso_erreur");
    if (code) setErr(SSO_ERRORS[code] || "La connexion Microsoft 365 a échoué.");
    else if (consommerSessionExpiree()) setErr("Session expirée, reconnectez-vous.");
    api.get("/auth/reset/config").then((c) => setResetDispo(!!c.disponible)).catch(() => {});
    api.get("/auth/sso/config")
      .then((c) => { setSso(c); setShowLocal(!c.actif || c.mode_local === "autorise"); })
      .catch(() => {});
  }, []);

  const submit = async (e) => {
    e.preventDefault();
    setErr(null);
    setBusy(true);
    try {
      const res = await api.post("/auth/login", { username, password });
      setSession(true);
      onLogin({ username: res.username, role: res.role, mustChange: res.must_change_password });
    } catch (ex) {
      setErr(messageConnexion(ex.status, errorText(ex)));
      setPassword("");
      champMotDePasse.current?.focus();
    } finally {
      setBusy(false);
    }
  };

  const demander = async (e) => {
    e.preventDefault();
    setErr(null); setInfo(null); setBusy(true);
    try {
      const r = await api.post("/auth/forgot", { identifiant: ident });
      setInfo(r.detail);
    } catch (ex) { setErr(errorText(ex)); } finally { setBusy(false); }
  };

  return (
    <main className="login-wrap" id="contenu">
      <div className="card login">
        <img className="login-icone" src={icone} alt="" />
        <h1 className="login-titre">Kikan</h1>
        <p className="muted sans-marge-haut">Suivi des actifs - connexion</p>
        <MessageErreur>{err}</MessageErreur>

        {sso.actif && (
          <button type="button" className="login-sso" onClick={() => { window.location.href = "/api/auth/sso/login"; }}>
            Se connecter avec Microsoft 365
          </button>
        )}

        {oubli ? (
          <form className="login-form" onSubmit={demander}>
            <p className="muted login-note">Saisissez votre identifiant ou votre adresse e-mail : un lien de réinitialisation vous sera envoyé.</p>
            {info && <p className="ok-msg" role="status">{info}</p>}
            <label>Identifiant ou e-mail
              <input value={ident} autoComplete="username" onChange={(e) => setIdent(e.target.value)} autoFocus required />
            </label>
            <button type="submit" disabled={busy || !!info}>{busy ? "Envoi..." : "Envoyer le lien"}</button>
            <button type="button" className="lien" onClick={() => { setOubli(false); setErr(null); setInfo(null); }}>Retour à la connexion</button>
          </form>
        ) : showLocal ? (
          <form className="login-form" onSubmit={submit}>
            {sso.actif && <p className="muted login-note">Compte de secours (mot de passe)</p>}
            <label>Identifiant
              <input value={username} autoComplete="username" onChange={(e) => setUsername(e.target.value)} autoFocus={!sso.actif} required />
            </label>
            <label>Mot de passe
              <input ref={champMotDePasse} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            </label>
            <button type="submit" disabled={busy} className={sso.actif ? "ghost login-envoi" : "login-envoi"}>
              {busy ? t("cadre.connexion.en_cours") : t("cadre.connexion.se_connecter")}
            </button>
            {resetDispo && (
              <button type="button" className="lien lien-petit" onClick={() => { setOubli(true); setErr(null); }}>Mot de passe oublié ?</button>
            )}
          </form>
        ) : (
          <p className="muted login-secours">
            <button type="button" className="lien" onClick={() => setShowLocal(true)}>{t("cadre.connexion.secours")}</button>
          </p>
        )}
      </div>
    </main>
  );
}
