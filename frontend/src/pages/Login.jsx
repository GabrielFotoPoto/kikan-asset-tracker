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
import { messageConnexion } from "../connexion.js";
import { MessageErreur } from "../components/State.jsx";

// Motifs de refus renvoyes par la connexion Microsoft 365 (?sso_erreur=...).
const SSO_ERRORS = {
  role: "Votre compte Microsoft 365 n'a pas de role Kikan (Kikan.IT, Kikan.RH ou Kikan.Demandeur) : contactez l'administrateur.",
  mfa: "L'authentification multifacteur Microsoft est requise pour acceder a Kikan.",
  compte: "Acces non provisionne dans Kikan : contactez l'administrateur.",
  jeton: "La reponse de Microsoft n'a pas pu etre verifiee. Reessayez ; si le probleme persiste, contactez l'administrateur.",
  session: "La connexion a expire ou a ete interrompue. Reessayez.",
  idp: "Microsoft a refuse ou annule la connexion.",
  echange: "L'echange avec Microsoft a echoue. Reessayez ou contactez l'administrateur.",
  reseau: "Microsoft est injoignable depuis le serveur Kikan. Contactez l'administrateur.",
  config: "La connexion Microsoft 365 n'est pas correctement configuree. Contactez l'administrateur.",
  desactive: "La connexion Microsoft 365 est desactivee. Utilisez votre identifiant et mot de passe ou contactez l'administrateur.",
  trop_de_tentatives: "Trop de tentatives, reessayez dans quelques minutes.",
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
    if (code) setErr(SSO_ERRORS[code] || "La connexion Microsoft 365 a echoue.");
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
    <div className="login-wrap">
      <div className="card login">
        <img src={icone} alt="" style={{ width: 64, height: 64, objectFit: "contain", alignSelf: "flex-start" }} />
        <h1 style={{ color: "var(--brand)", margin: "0 0 4px" }}>Kikan</h1>
        <p className="muted" style={{ marginTop: 0 }}>Suivi des actifs - connexion</p>
        <MessageErreur>{err}</MessageErreur>

        {sso.actif && (
          <button type="button" onClick={() => { window.location.href = "/api/auth/sso/login"; }} style={{ width: "100%", marginBottom: 10 }}>
            Se connecter avec Microsoft 365
          </button>
        )}

        {oubli ? (
          <form onSubmit={demander} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <p className="muted" style={{ margin: "4px 0" }}>Saisissez votre identifiant ou votre adresse e-mail : un lien de reinitialisation vous sera envoye.</p>
            {info && <p className="ok-msg">{info}</p>}
            <label>Identifiant ou e-mail
              <input value={ident} onChange={(e) => setIdent(e.target.value)} autoFocus required />
            </label>
            <button type="submit" disabled={busy || !!info}>{busy ? "Envoi..." : "Envoyer le lien"}</button>
            <button type="button" className="lien" onClick={() => { setOubli(false); setErr(null); setInfo(null); }}>Retour a la connexion</button>
          </form>
        ) : showLocal ? (
          <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {sso.actif && <p className="muted" style={{ margin: "4px 0" }}>Compte de secours (mot de passe)</p>}
            <label>Identifiant
              <input value={username} autoComplete="username" onChange={(e) => setUsername(e.target.value)} autoFocus={!sso.actif} required />
            </label>
            <label>Mot de passe
              <input ref={champMotDePasse} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            </label>
            <button type="submit" disabled={busy} className={sso.actif ? "ghost" : ""} style={{ marginTop: 6 }}>
              {busy ? "Connexion..." : "Se connecter"}
            </button>
            {resetDispo && (
              <button type="button" className="lien lien-petit" onClick={() => { setOubli(true); setErr(null); }}>Mot de passe oublie ?</button>
            )}
          </form>
        ) : (
          <p className="muted" style={{ textAlign: "center" }}>
            <button type="button" className="lien" onClick={() => setShowLocal(true)}>Connexion de secours (mot de passe)</button>
          </p>
        )}
      </div>
    </div>
  );
}
