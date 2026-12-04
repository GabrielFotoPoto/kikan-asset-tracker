/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Mistral, Mistral AI).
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

import { useEffect, useRef } from "react";

// Garde des modifications non enregistrees contre les sorties du navigateur lui-meme : rechargement et fermeture
// (beforeunload, texte du navigateur non personnalisable) et boutons precedent / suivant (entree d'historique
// sentinelle + popstate, sans changer de routeur : useBlocker de React Router 7 exige un routeur de donnees, le
// BrowserRouter actuel ne l'offre pas). L'etat garde vit en memoire de la page : aucun stockage, aucune donnee nouvelle.

// Marque de la sentinelle dans l'etat d'historique. L'etat du routeur ({usr, key, idx}) est recopie tel quel : le
// routeur ne voit aucune difference (meme index, delta nul), la marque voyage a cote.
export const MARQUEUR_SENTINELLE = "kikanGardeModifications";

// Vrai si l'entree d'historique courante est notre sentinelle.
export function estSurSentinelle(histoire = window.history) {
  return Boolean(histoire.state?.[MARQUEUR_SENTINELLE]);
}

// Pousse une entree sentinelle a l'adresse courante : le bouton precedent du navigateur revient d'abord dessus
// (meme adresse, la page ne bouge pas), ce qui laisse le temps de demander confirmation avant le vrai depart.
export function pousserSentinelle(histoire = window.history, adresse = window.location.href) {
  histoire.pushState({ ...(histoire.state || {}), [MARQUEUR_SENTINELLE]: true }, "", adresse);
}

// Retire la sentinelle en revenant d'une entree (silencieux : meme adresse, la page ne bouge pas). Renvoie vrai si
// ce retour est parti, faux s'il n'y avait pas de sentinelle a retirer.
export function retirerSentinelle(histoire = window.history) {
  if (!estSurSentinelle(histoire)) return false;
  histoire.back();
  return true;
}

// Decision a la reception d'un popstate : "garder" ouvre la confirmation (l'utilisateur revient de la sentinelle
// vers l'entree de la page, encore sur place), "ignorer" ne fait rien.
//   - retourInterne : la garde vient de demander elle-meme un retour (retrait de la sentinelle apres enregistrement) ;
//   - sortieConfirmee : l'utilisateur a confirme le depart, le retour en cours est le sien ;
//   - !modifie : rien a garder ;
//   - surSentinelle : l'utilisateur revient sur la sentinelle (bouton suivant), la page n'a pas bouge ;
//   - !memeAdresse : le depart vers une autre adresse est deja pris, il est trop tard pour retenir la page :
//     ouvrir la confirmation ne ramenerait rien et la moitie des clics tomberait sur une page demontee.
export function decisionSurPopstate({ modifie, sortieConfirmee, retourInterne, surSentinelle, memeAdresse }) {
  if (retourInterne || sortieConfirmee || !modifie || surSentinelle || !memeAdresse) return "ignorer";
  return "garder";
}

// Pose la garde : `modifie` dit si des saisies non enregistrees existent, `confirmer` ouvre la confirmation de la
// page (useConfirm) et repond vrai pour "Quitter". Sans modification, rien n'est pose et le navigateur sort librement.
export function useGardeModifications({ modifie, confirmer }) {
  const modifieRef = useRef(modifie);
  modifieRef.current = modifie;
  const confirmerRef = useRef(confirmer);
  confirmerRef.current = confirmer;
  const retourInterne = useRef(false);
  const sortieConfirmee = useRef(false);
  const adresseGardee = useRef(null);

  // Sentinelle posee tant qu'une carte est modifiee, retiree des qu'il n'y en a plus (enregistrement ou annulation).
  // Au demontage, si la page part vraiment, l'entree courante n'est plus la sentinelle et il n'y a rien a retirer.
  useEffect(() => {
    if (!modifie) return undefined;
    sortieConfirmee.current = false;
    pousserSentinelle();
    adresseGardee.current = window.location.href;
    return () => { retourInterne.current = retirerSentinelle() || retourInterne.current; };
  }, [modifie]);

  // Boutons precedent et suivant : la confirmation s'ouvre sur le retour de la sentinelle (la page est encore la) ;
  // Annuler remet la sentinelle, Quitter laisse partir.
  useEffect(() => {
    const surPopstate = () => {
      if (retourInterne.current) { retourInterne.current = false; return; }
      if (decisionSurPopstate({
        modifie: modifieRef.current,
        sortieConfirmee: sortieConfirmee.current,
        retourInterne: false,
        surSentinelle: estSurSentinelle(),
        memeAdresse: window.location.href === adresseGardee.current,
      }) !== "garder") return;
      (async () => {
        if (await confirmerRef.current()) {
          sortieConfirmee.current = true;
          window.history.back();
        } else {
          pousserSentinelle();
        }
      })();
    };
    window.addEventListener("popstate", surPopstate);
    return () => window.removeEventListener("popstate", surPopstate);
  }, []);

  // Rechargement et fermeture : avant de partir, le navigateur demande lui-meme (texte non personnalisable).
  // Pose seulement quand il y a quelque chose a perdre, retire au retour a l'etat enregistre, silencieux une fois la
  // sortie confirmee : l'utilisateur vient de repondre, le navigateur ne repose pas sa question.
  useEffect(() => {
    if (!modifie) return undefined;
    const surFermeture = (e) => {
      if (sortieConfirmee.current) return;
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", surFermeture);
    return () => window.removeEventListener("beforeunload", surFermeture);
  }, [modifie]);
}
