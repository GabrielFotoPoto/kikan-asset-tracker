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

import { useState } from "react";
import { api, errorText, setSession } from "../api.js";
import { t } from "../i18n.js";
import { MessageErreur } from "../components/State.jsx";

// Ecran affiche seul tant que le mot de passe est provisoire : rien d'autre n'est accessible avant.
export default function ForcePassword({ user, onDone, onLogout, deconnexion = false }) {
  const [oldPw, setOldPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [confirm, setConfirm] = useState("");
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    if (deconnexion) return;
    setErr(null);
    if (newPw !== confirm) { setErr(t("cadre.mdp_provisoire.erreur_differents")); return; }
    setBusy(true);
    try {
      const res = await api.post("/auth/change-password", { old_password: oldPw, new_password: newPw });
      setSession(true);
      onDone();
    } catch (ex) {
      setErr(errorText(ex));
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="login-wrap" id="contenu">
      <form className="card login" onSubmit={submit}>
        <h1 className="login-titre">Kikan</h1>
        <p className="sans-marge-haut">
          {t("cadre.mdp_provisoire.bonjour")} <b>{user.username}</b>. {t("cadre.mdp_provisoire.invite")}
        </p>
        <MessageErreur>{err}</MessageErreur>
        <label>{t("cadre.mdp_provisoire.actuel")}
          <input type="password" value={oldPw} autoComplete="current-password" onChange={(e) => setOldPw(e.target.value)} autoFocus required />
        </label>
        <label>{t("cadre.mdp_provisoire.nouveau")}
          <input type="password" value={newPw} autoComplete="new-password" onChange={(e) => setNewPw(e.target.value)} minLength={12} required />
        </label>
        <label>{t("cadre.mdp_provisoire.confirmation")}
          <input type="password" value={confirm} autoComplete="new-password" onChange={(e) => setConfirm(e.target.value)} minLength={12} required />
        </label>
        <div className="row login-actions">
          <button type="submit" disabled={busy || deconnexion}>{busy ? t("cadre.mdp_provisoire.enregistrement") : t("cadre.mdp_provisoire.enregistrer")}</button>
          <button type="button" className="ghost" onClick={onLogout} disabled={deconnexion} aria-busy={deconnexion || undefined}>{t("cadre.app.se_deconnecter")}</button>
        </div>
      </form>
    </main>
  );
}
