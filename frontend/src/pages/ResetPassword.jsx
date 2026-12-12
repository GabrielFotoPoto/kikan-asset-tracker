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

import { useEffect, useState } from "react";
import { api, errorText } from "../api.js";
import { t } from "../i18n.js";
import { MessageErreur } from "../components/State.jsx";

// Page ouverte depuis le lien recu par e-mail (/reinitialisation?token=...) : choix d'un nouveau mot de passe.
export default function ResetPassword() {
  const [token] = useState(() => new URLSearchParams(window.location.search).get("token") || "");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [err, setErr] = useState(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  // Le jeton ne reste pas dans la barre d'adresse ni dans l'historique du navigateur.
  useEffect(() => { window.history.replaceState(null, "", "/reinitialisation"); }, []);

  const submit = async (e) => {
    e.preventDefault();
    setErr(null);
    if (pw !== pw2) { setErr(t("cadre.reinitialisation.erreur_differents")); return; }
    setBusy(true);
    try {
      await api.post("/auth/reset", { token, new_password: pw });
      setDone(true);
    } catch (ex) { setErr(errorText(ex)); } finally { setBusy(false); }
  };

  return (
    <main className="login-wrap" id="contenu">
      <div className="card login">
        <h1 className="login-titre">Kikan</h1>
        <p className="muted sans-marge-haut">{t("cadre.reinitialisation.sous_titre")}</p>
        {done ? (
          <>
            <p className="ok-msg" role="status">{t("cadre.reinitialisation.succes")}</p>
            <a href="/">{t("cadre.reinitialisation.aller_connexion")}</a>
          </>
        ) : !token ? (
          <>
            <p className="err" role="alert">{t("cadre.reinitialisation.lien_incomplet")}</p>
            <a href="/">{t("cadre.connexion.retour")}</a>
          </>
        ) : (
          <form className="login-form" onSubmit={submit}>
            <MessageErreur>{err}</MessageErreur>
            <label>{t("cadre.reinitialisation.nouveau")}
              <input type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoFocus required autoComplete="new-password" />
            </label>
            <label>{t("cadre.reinitialisation.confirmation")}
              <input type="password" value={pw2} onChange={(e) => setPw2(e.target.value)} required autoComplete="new-password" />
            </label>
            <button type="submit" disabled={busy}>{busy ? t("cadre.reinitialisation.enregistrement") : t("commun.enregistrer")}</button>
          </form>
        )}
      </div>
    </main>
  );
}
