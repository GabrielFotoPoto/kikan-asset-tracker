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

import { useId } from "react";
import { t } from "../../i18n.js";

// Interrupteur : reglage actif ou non, applique tout de suite (pas de bouton Enregistrer). role="switch" : le lecteur
// d'ecran annonce « active » ou « desactive » ; l'etat est aussi ecrit en toutes lettres a cote de la piste.
export default function Interrupteur({ libelle, aide, coche, onChange, disabled = false }) {
  const id = useId();
  return (
    <div className="k-champ">
      <button type="button" role="switch" className="k-interrupteur" aria-checked={coche} disabled={disabled}
              aria-describedby={aide ? `${id}-aide` : undefined} onClick={() => onChange(!coche)}>
        <span className="k-piste" aria-hidden="true" />
        <span>{libelle}</span>
        <span className="k-etat-int" aria-hidden="true">{t(coche ? "cadre.interrupteur.active" : "cadre.interrupteur.desactive")}</span>
      </button>
      {aide && <span id={`${id}-aide`} className="k-aide">{aide}</span>}
    </div>
  );
}
