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

import { useConfirm } from "../ConfirmDialog.jsx";

// Dialogue de suppression : formulation unique pour toute suppression definitive, sur la fenetre de confirmation commune
// (ConfirmDialog : focus de depart sur Annuler, Echap annule). elements : lignes affichees [{ cle, libelle, detail? }] ;
// motAConfirmer : mot a taper pour les suppressions de masse ou irreversibles.
//   const supprimer = useDialogueSuppression();
//   if (!(await supprimer({ quoi: "ce matériel", elements, motAConfirmer: "SUPPRIMER" }))) return;
export function useDialogueSuppression() {
  const confirm = useConfirm();
  return ({ quoi, elements = [], motAConfirmer, consequence = "Cette suppression est définitive." }) => confirm({
    title: `Supprimer ${quoi} ?`,
    message: consequence,
    details: elements.length ? (
      <ul className="confirm-list" tabIndex={0} aria-label="Éléments supprimés">
        {elements.map((el) => <li key={el.cle}><span>{el.libelle}</span>{el.detail && <span className="k-id">{el.detail}</span>}</li>)}
      </ul>
    ) : null,
    confirmLabel: "Supprimer",
    danger: true,
    requireText: motAConfirmer,
  });
}
