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

export function cleBrouillon(type, id) {
  return `${type}:${id}`;
}

export function brouillonDe(brouillons, cle) {
  return (brouillons && brouillons[cle]) || null;
}

export function poserBrouillon(brouillons, cle, valeurs) {
  return { ...(brouillons || {}), [cle]: valeurs };
}

export function oublierBrouillon(brouillons, cle) {
  if (!brouillons || !(cle in brouillons)) return brouillons || {};
  const { [cle]: _oublie, ...reste } = brouillons;
  return reste;
}

// Brouillon d'un jeton : seuls les choix saisis (roles, hebergement, adresses), jamais un secret.
export function brouillonJeton(valeurs = {}) {
  const brouillon = {};
  if (Array.isArray(valeurs.roles)) brouillon.roles = [...valeurs.roles];
  if (typeof valeurs.hebergement === "string") brouillon.hebergement = valeurs.hebergement;
  if (typeof valeurs.ips === "string") brouillon.ips = valeurs.ips;
  return brouillon;
}

// Rejoue l'enregistrement seulement apres une nouvelle confirmation de l'utilisateur : un 503 n'ecrit rien et
// repropose la boite avec la saisie conservee, sans nouvel appel serveur automatique.
export async function enregistrerAvecReprise({ confirmer, enregistrer, surSucces, surEchec, surAnnulation }) {
  for (;;) {
    if (!(await confirmer())) {
      await surAnnulation();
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
