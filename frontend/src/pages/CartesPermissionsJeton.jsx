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
import { IconeEtat } from "../components/charte/PastilleEtat.jsx";
import { compter } from "../format.js";
import { cartesPermissions } from "../jetons.js";

function CarteGenre({ genre, icone, titre, compteur, explication, groupes, vide }) {
  const idTitre = useId();
  return (
    <section className={`k-perm ${genre}`} aria-labelledby={idTitre}>
      <h4 id={idTitre} className="k-perm-titre">
        <IconeEtat nom={icone} />
        <span>{titre}</span>
        <span className="k-perm-compteur">{compteur}</span>
      </h4>
      <p className="k-perm-def">{explication}</p>
      {groupes.length > 0 ? (
        <ul className="k-perm-liste">
          {groupes.map((g) => (
            <li key={g.id}>
              <strong>{g.nom} :</strong> {g.droits.join(", ")}
            </li>
          ))}
        </ul>
      ) : (
        <p className="k-perm-def">{vide}</p>
      )}
    </section>
  );
}

// 3 cartes de permissions (Lecture en cyan, Actions en jaune, Jamais autorise en rouge).
export default function CartesPermissionsJeton({ droits, usage = "assistant", roles = null }) {
  const cartes = cartesPermissions(droits, usage, usage === "assistant" ? roles : null);
  const estAssistant = usage === "assistant";
  return (
    <div className="k-perm-cartes">
      <CarteGenre
        genre="lecture"
        icone="oeil"
        titre="Lecture"
        compteur={compter(cartes.lecture.total, "droit")}
        explication={estAssistant ? "L'assistant consulte, il ne modifie rien." : "L'outil consulte, il ne modifie rien."}
        groupes={cartes.lecture.groupes}
        vide="Aucun droit de lecture attribué."
      />
      <CarteGenre
        genre="action"
        icone="main"
        titre={estAssistant ? "Actions avec votre confirmation" : "Actions d'écriture directe"}
        compteur={compter(cartes.action.total, "droit")}
        explication={estAssistant
          ? "Chaque action passe par une carte de confirmation que vous validez."
          : "Cet outil automatique écrit directement dans ses droits et son périmètre."}
        groupes={cartes.action.groupes}
        vide="Aucune action attribuée pour ce profil."
      />
      <CarteGenre
        genre="jamais"
        icone="interdit"
        titre="Jamais autorisé"
        compteur={compter(cartes.jamais.total, "interdiction")}
        explication="Réservé à une personne : signatures, décisions de revue, purges, comptes, jetons, connexion."
        groupes={cartes.jamais.groupes}
        vide=""
      />
    </div>
  );
}
