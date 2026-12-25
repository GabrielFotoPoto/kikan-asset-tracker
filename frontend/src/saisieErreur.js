/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (DeepSeek).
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

import { estModificationConcurrente } from "./api.js";

// 503 : le serveur n'a rien ecrit (journal d'audit indisponible, etc.), la saisie reste valable et doit etre reproposee.
export function estEchec503(ex) {
  return Boolean(ex) && ex.status === 503;
}

// Acces et ParametresRevue : recharger les valeurs du serveur apres un echec, sauf 503 (saisie gardee) et
// 409 modification_concurrente (interblocage reessayable, comportement actuel de #729).
export function rechargerApresEchec(ex) {
  return !estEchec503(ex) && !estModificationConcurrente(ex);
}

// L'enregistrement a reussi : un echec du rechargement de la liste s'affiche sans etre pris pour un echec
// d'enregistrement ni rouvrir la boite de confirmation.
export async function rechargerApresSucces(recharger, surErreur) {
  try {
    await recharger();
    return true;
  } catch (ex) {
    surErreur(ex);
    return false;
  }
}

// Rejoue l'enregistrement seulement apres une nouvelle confirmation de l'utilisateur : un 503 n'ecrit rien et
// repropose la boite avec la saisie conservee, sans nouvel appel serveur automatique.
export async function enregistrerAvecReprise({ confirmer, enregistrer, surSucces, surEchec, surAnnulation }) {
  for (;;) {
    if (!(await confirmer())) {
      await surAnnulation?.();
      return false;
    }
    let resultat;
    try {
      resultat = await enregistrer();
    } catch (ex) {
      const reprise = estEchec503(ex);
      await surEchec(ex, reprise);
      if (!reprise) return false;
      continue;
    }
    await surSucces(resultat);
    return true;
  }
}
