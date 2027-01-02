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

import { createContext, useContext, useEffect, useId, useRef } from "react";
import { t } from "../../i18n.js";
import Bouton from "../charte/Bouton.jsx";
import { IconeEtat } from "../charte/PastilleEtat.jsx";

// Cartes encore modifiees de l'ecran Parametrage : chacune signale son etat sous son propre id (et le retire en se
// demontant). La page previent alors avant de quitter une section dont les brouillons seraient perdus. Hors
// fournisseur, rien n'est signale.
const ContexteCartesModifiees = createContext(null);
const ContexteSuivreLienParametrage = createContext(null);

export function FournisseurCartesModifiees({ signaler, suivreLien = null, children }) {
  return (
    <ContexteCartesModifiees.Provider value={signaler}>
      <ContexteSuivreLienParametrage.Provider value={suivreLien}>
        {children}
      </ContexteSuivreLienParametrage.Provider>
    </ContexteCartesModifiees.Provider>
  );
}

// Navigation gardee vers une autre page (ex. /import?source=edr) depuis une carte du Parametrage :
// declenche la confirmation « Quitter sans enregistrer ? » si une carte a des brouillons,
// tout en preservant Ctrl+clic / clic du milieu. Retourne null hors de Parametres.jsx.
export function useSuivreLienParametrage() {
  return useContext(ContexteSuivreLienParametrage);
}

// Carte d'un reglage de l'ecran Parametrage : un titre, une phrase d'aide et le contenu du reglage, dans le cadre commun
// de la charte ; un theme en aligne plusieurs. Une carte qui s'enregistre (onEnregistrer) porte son etat en toutes lettres
// et avec son icone (« Enregistre » ou « Modifications non enregistrees »), son bouton « Annuler » quand elle est modifiee
// et son bouton « Enregistrer » (actif seulement s'il y a quelque chose a enregistrer). Le contenu est alors un formulaire
// unique : Entree enregistre, comme le bouton. Rendu identique a GroupeReglages pour une carte sans enregistrement.
// La carte signale son etat a la page (FournisseurCartesModifiees) et, quand « Annuler » disparait apres un
// enregistrement, rend le focus perdu a son titre.
export default function CarteParametre({ titre, aide, children, className, role, modifie = false,
                                        onEnregistrer, onAnnuler, libelleEnregistrer }) {
  const id = useId();
  const titreRef = useRef(null);
  const signaler = useContext(ContexteCartesModifiees);
  const enregistrable = !!onEnregistrer;
  const etaitModifie = useRef(modifie);

  useEffect(() => {
    if (!signaler || !enregistrable) return undefined;
    signaler(id, modifie);
    return () => signaler(id, false);
  }, [signaler, id, enregistrable, modifie]);

  useEffect(() => {
    // « Annuler » disparait des que la carte revient a l'etat enregistre : le focus perdu revient sur le titre de la carte.
    const perdu = etaitModifie.current && !modifie && document.activeElement === document.body;
    etaitModifie.current = modifie;
    if (perdu) titreRef.current?.focus();
  }, [modifie]);

  const pied = onEnregistrer && (
    <div className="k-carte-pied">
      <span className="k-carte-etat" data-modifie={modifie ? "1" : "0"} role="status">
        <IconeEtat nom={modifie ? "info" : "ok"} />
        <span>{modifie ? t("parametrage.carte.modifie") : t("parametrage.carte.enregistre")}</span>
      </span>
      {onAnnuler && modifie && <Bouton onClick={onAnnuler}>{t("parametrage.carte.annuler")}</Bouton>}
      <Bouton type="submit" variante={modifie ? "principal" : "secondaire"} disabled={!modifie}>
        {libelleEnregistrer ?? t("parametrage.carte.enregistrer")}
      </Bouton>
    </div>
  );
  return (
    <section className="k-groupe" aria-labelledby={titre ? id : undefined}>
      {titre && <h3 id={id} className="k-groupe-titre" ref={titreRef} tabIndex={-1}>{titre}</h3>}
      <div className={["card", className].filter(Boolean).join(" ")} role={role}>
        {aide && <p className="k-intro">{aide}</p>}
        {onEnregistrer
          ? <form className="k-carte-corps" onSubmit={onEnregistrer}>{children}{pied}</form>
          : children}
      </div>
    </section>
  );
}
