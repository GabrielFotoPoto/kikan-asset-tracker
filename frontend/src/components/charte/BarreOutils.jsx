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

import { libelleTouche } from "../../raccourcis.js";
import { t } from "../../i18n.js";
import { usePalette } from "../Palette.jsx";

// Barre d'outils du haut de la coque : fil d'Ariane (enfants) a gauche, recherche Ctrl K a droite. Translucide avec repli
// opaque, comme la barre laterale. recherche={false} : pas de palette (portail salarie).
export default function BarreOutils({ recherche = true, children }) {
  const { ouvrir } = usePalette();
  const onRechercher = recherche ? ouvrir : null;
  return (
    <header className="k-outils">
      {children}
      <span className="k-espace" />
      {onRechercher && (
        <button type="button" className="k-recherche" onClick={onRechercher} aria-keyshortcuts="Control+K Meta+K">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
          <span>{t("cadre.app.rechercher_ou_aller")}</span>
          <kbd className="k-touche" aria-hidden="true">{libelleTouche("Ctrl K")}</kbd>
        </button>
      )}
    </header>
  );
}
