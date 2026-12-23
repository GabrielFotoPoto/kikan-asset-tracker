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
const SSO_ERROR_KEYS = {
  role: "cadre.connexion.sso_erreur.role",
  mfa: "cadre.connexion.sso_erreur.mfa",
  compte: "cadre.connexion.sso_erreur.compte",
  jeton: "cadre.connexion.sso_erreur.jeton",
  session: "cadre.connexion.sso_erreur.session",
  idp: "cadre.connexion.sso_erreur.idp",
  echange: "cadre.connexion.sso_erreur.echange",
  reseau: "cadre.connexion.sso_erreur.reseau",
  config: "cadre.connexion.sso_erreur.config",
  desactive: "cadre.connexion.sso_erreur.desactive",
  trop_de_tentatives: "cadre.connexion.sso_erreur.trop_de_tentatives",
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
    if (code) setErr(SSO_ERROR_KEYS[code] ? t(SSO_ERROR_KEYS[code]) : t("cadre.connexion.sso_echec"));
    else if (consommerSessionExpiree()) setErr(t("cadre.connexion.session_expiree"));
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
        <p className="muted sans-marge-haut">{t("cadre.connexion.sous_titre")}</p>
        <MessageErreur>{err}</MessageErreur>

        {sso.actif && (
          <button type="button" className="login-sso" onClick={() => { window.location.href = "/api/auth/sso/login"; }}>
            {t("cadre.connexion.sso")}
          </button>
        )}

        {oubli ? (
          <form className="login-form" onSubmit={demander}>
            <p className="muted login-note">{t("cadre.connexion.oubli_note")}</p>
            <p className="muted login-note">{t("cadre.connexion.oubli_portail")}</p>
            {info && <p className="ok-msg" role="status">{info}</p>}
            <label>{t("cadre.connexion.identifiant_ou_email")}
              <input value={ident} autoComplete="username" onChange={(e) => setIdent(e.target.value)} autoFocus required />
            </label>
            <button type="submit" disabled={busy || !!info}>{busy ? t("cadre.connexion.envoi_en_cours") : t("cadre.connexion.envoyer_lien")}</button>
            <button type="button" className="lien" onClick={() => { setOubli(false); setErr(null); setInfo(null); }}>{t("cadre.connexion.retour")}</button>
          </form>
        ) : showLocal ? (
          <form className="login-form" onSubmit={submit}>
            {sso.actif && <p className="muted login-note">{t("cadre.connexion.compte_secours")}</p>}
            <label>{t("cadre.connexion.identifiant")}
              <input value={username} autoComplete="username" onChange={(e) => setUsername(e.target.value)} autoFocus={!sso.actif} required />
            </label>
            <label>{t("cadre.connexion.mot_de_passe")}
              <input ref={champMotDePasse} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            </label>
            <button type="submit" disabled={busy} className={sso.actif ? "ghost login-envoi" : "login-envoi"}>
              {busy ? t("cadre.connexion.en_cours") : t("cadre.connexion.se_connecter")}
            </button>
            {resetDispo && (
              <button type="button" className="lien lien-petit" onClick={() => { setOubli(true); setErr(null); }}>{t("cadre.connexion.mot_de_passe_oublie")}</button>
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
