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

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { t } from "../i18n.js";

// Fenetre de confirmation sur l'element natif <dialog> : le navigateur piege le focus, rend le reste
// de la page inerte, gere Echap et rend le focus au declencheur. Remplace window.confirm.
//   const confirm = useConfirm();
//   if (!(await confirm({ title, message, details, confirmLabel, danger, requireText }))) return;
// requireText : mot a taper pour debloquer le bouton (actions irreversibles).
const ConfirmContext = createContext(null);

export function ConfirmProvider({ children }) {
  const [req, setReq] = useState(null);
  const [saisie, setSaisie] = useState("");
  const dialogRef = useRef(null);
  const prochainId = useRef(0);

  const confirm = useCallback((opts) => new Promise((resolve) => {
    setSaisie("");
    prochainId.current += 1;
    setReq({ id: prochainId.current, opts, resolve });
  }), []);

  useEffect(() => {
    const d = dialogRef.current;
    if (!req || !d || d.open) return;
    d.showModal();
    // Le focus demarre sur Annuler, jamais sur l'action destructive.
    d.querySelector("[data-initial]")?.focus();
  }, [req]);

  const finish = (valeur) => {
    if (!req) return;
    dialogRef.current?.close();
    const { resolve } = req;
    setReq(null);
    resolve(valeur);
  };

  const opts = req?.opts;
  const autorise = !opts?.requireText || saisie.trim() === opts.requireText;

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      {req && (
        <dialog
          key={req.id}
          ref={dialogRef}
          className="confirm"
          role={opts.danger ? "alertdialog" : "dialog"}
          aria-labelledby="confirm-titre"
          aria-describedby="confirm-detail"
          onCancel={(e) => { e.preventDefault(); finish(false); }}
        >
          {/* Suppression : Ctrl Entree ne confirme pas (il faut viser le bouton), pour ne jamais detruire par reflexe. */}
          <form data-ctrl-entree={opts.danger ? "non" : undefined} onSubmit={(e) => { e.preventDefault(); if (autorise) finish(true); }}>
            <h2 id="confirm-titre">{opts.title}</h2>
            <div id="confirm-detail" className="confirm-detail">{opts.message}</div>
            {opts.erreur && <p className="k-msg-erreur" role="alert">{`! ${opts.erreur}`}</p>}
            {opts.details}
            {opts.requireText && (
              <label>
                <span>{t("cadre.confirmation.taper_debut")} <code>{opts.requireText}</code></span>
                <input value={saisie} onChange={(e) => setSaisie(e.target.value)} autoComplete="off" aria-describedby="confirm-aide" />
                <span id="confirm-aide" className="muted">{t("cadre.confirmation.aide_mot")}</span>
              </label>
            )}
            <div className="row confirm-actions">
              <button type="button" className="k-btn k-btn-secondaire" data-initial onClick={() => finish(false)}>{t("commun.annuler")}</button>
              <button type="submit" className={opts.danger ? "k-btn k-btn-danger" : "k-btn k-btn-principal"} disabled={!autorise}>{opts.confirmLabel || t("cadre.confirmation.confirmer")}</button>
            </div>
          </form>
        </dialog>
      )}
    </ConfirmContext.Provider>
  );
}

export function useConfirm() {
  return useContext(ConfirmContext) || ((opts) => Promise.resolve(window.confirm(opts.title)));
}
