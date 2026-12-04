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

import { Children, useEffect } from "react";
import IllustrationVide from "./charte/IllustrationVide.jsx";
import { actionUniqueEtatVide } from "../illustrationsVide.js";
import { LIBELLES_CHAMPS } from "../api.js";

// Les trois etats d'une liste : chargement, vide, erreur.

export function Loading({ label = "Chargement en cours" }) {
  return (
    <div role="status" aria-label={label} className="skeleton">
      <span className="skeleton-bar" /><span className="skeleton-bar w80" /><span className="skeleton-bar w60" />
    </div>
  );
}

// Etat vide illustre (charte Nuit) : illustration SVG en ligne (aria-hidden), titre, phrase explicative et au plus une action de sortie.
export function Empty({ title, hint, illustration = "vide", compact = false, action = null, children }) {
  const actionSortie = actionUniqueEtatVide(action, Children.toArray(children));
  const classes = ["state-empty", "k-vide", compact && "k-vide-petit"].filter(Boolean).join(" ");
  return (
    <div className={classes}>
      <IllustrationVide nom={illustration} />
      <div className="k-vide-corps">
        <p className="k-vide-titre">{title}</p>
        {hint && <p className="k-vide-texte">{hint}</p>}
        {actionSortie && <div className="k-vide-actions">{actionSortie}</div>}
      </div>
    </div>
  );
}

export function ErrorState({ title = "Impossible de charger les données", message, onRetry }) {
  return (
    <div role="alert" className="state-error">
      <strong>{title}</strong>
      {message && <span>{message}</span>}
      {onRetry && <div><button type="button" onClick={onRetry}>Réessayer</button></div>}
    </div>
  );
}

// Message d'erreur pose dans la page apres une action (connexion, signature...) : annonce tout de suite par les lecteurs
// d'ecran (role alert). Pour une erreur de chargement de liste, preferer ErrorState ; pour un retour d'action dans une
// page outillee, Feedback (notification).
export function MessageErreur({ children, className = "" }) {
  if (!children) return null;
  return <p className={("err " + className).trim()} role="alert">{children}</p>;
}

// Apres un envoi refuse (erreur affichée) : le focus va au premier champ en erreur quand il est identifiable
// (attribut name, ou libelle du Champ retrouve par sa table de libelles), sinon sur le message d'erreur
// annonce (role="alert"). Le conteneur est la derniere feuille (dialog) ouverte, sinon la page.
// Le focus n'est deplace que si aucun element du conteneur ne l'a deja pris : un focus cible pose par
// l'appelant (ex. premier champ manquant d'une validation locale) est prioritaire, jamais ecrase.
export function useFocusErreur(erreur, champ) {
  useEffect(() => {
    if (!erreur) return;
    const dialogs = document.querySelectorAll("dialog[open]");
    const conteneur = dialogs.length ? dialogs[dialogs.length - 1] : document;
    const actif = document.activeElement;
    if (actif && actif !== document.body && actif !== document.documentElement && conteneur.contains(actif)) return;
    let cible = null;
    if (champ) {
      // champ vient du loc renvoye par le serveur : echappe pour le selecteur, avec garde sur SyntaxError.
      try { cible = conteneur.querySelector(`[name="${CSS.escape(champ)}"]`); } catch { cible = null; }
    }
    const libelle = champ ? LIBELLES_CHAMPS[champ] : undefined;
    if (!cible && libelle) {
      const label = [...conteneur.querySelectorAll("label")].find((l) => l.textContent.trim() === libelle);
      if (label && label.control) cible = label.control;
    }
    if (!cible && champ) cible = conteneur.querySelector(`#${CSS.escape(champ)}`);
    if (cible && !cible.disabled) { cible.focus(); return; }
    // Pas de champ identifiable : si une saisie a deja le focus (validation front qui le pose elle-meme,
    // ex. Assets), on ne le bouge pas ; sinon le focus va au message d'erreur.
    const actif = document.activeElement;
    if (actif && ["INPUT", "SELECT", "TEXTAREA"].includes(actif.tagName)) return;
    const alerte = conteneur.querySelector('[role="alert"]');
    if (alerte) { alerte.setAttribute("tabindex", "-1"); alerte.focus(); }
  }, [erreur, champ]);
}
