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

import { useId } from "react";
import Bouton from "../charte/Bouton.jsx";
import { IconeEtat } from "../charte/PastilleEtat.jsx";

// Carte d'un reglage de l'ecran Parametrage : un titre, une phrase d'aide et le contenu du reglage, dans le cadre commun
// de la charte ; un theme en aligne plusieurs. Une carte qui s'enregistre (onEnregistrer) porte son etat en toutes lettres
// et avec son icone (« Enregistre » ou « Modifications non enregistrees »), son bouton « Annuler » quand elle est modifiee
// et son bouton « Enregistrer » (actif seulement s'il y a quelque chose a enregistrer). Le contenu est alors un formulaire
// unique : Entree enregistre, comme le bouton. Rendu identique a GroupeReglages pour une carte sans enregistrement.
export default function CarteParametre({ titre, aide, children, className, role, modifie = false,
                                        onEnregistrer, onAnnuler, libelleEnregistrer = "Enregistrer" }) {
  const id = useId();
  const pied = onEnregistrer && (
    <div className="k-carte-pied">
      <span className="k-carte-etat" data-modifie={modifie ? "1" : "0"} role="status">
        <IconeEtat nom={modifie ? "info" : "ok"} />
        <span>{modifie ? "Modifications non enregistrées" : "Enregistré"}</span>
      </span>
      {onAnnuler && modifie && <Bouton onClick={onAnnuler}>Annuler</Bouton>}
      <Bouton type="submit" variante={modifie ? "principal" : "secondaire"} disabled={!modifie}>
        {libelleEnregistrer}
      </Bouton>
    </div>
  );
  return (
    <section className="k-groupe" aria-labelledby={titre ? id : undefined}>
      {titre && <h3 id={id} className="k-groupe-titre">{titre}</h3>}
      <div className={["card", className].filter(Boolean).join(" ")} role={role}>
        {aide && <p className="k-intro">{aide}</p>}
        {onEnregistrer
          ? <form className="k-carte-corps" onSubmit={onEnregistrer}>{children}{pied}</form>
          : children}
      </div>
    </section>
  );
}
