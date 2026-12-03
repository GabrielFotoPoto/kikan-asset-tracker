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

import { Children } from "react";
import IllustrationVide from "./charte/IllustrationVide.jsx";
import { actionUniqueEtatVide } from "../illustrationsVide.js";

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
