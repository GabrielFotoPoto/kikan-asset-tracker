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
import { t, tn } from "../i18n.js";
import { cartesPermissions } from "../jetons.js";

function CarteGenre({ genre, icone, titre, compteur, explication, groupes, vide }) {
  const idTitre = useId();
  return (
    <section className={`k-perm ${genre}`} aria-labelledby={idTitre}>
      <h4 id={idTitre} className="k-perm-titre">
        <IconeEtat nom={icone} />
        <span>{titre}</span>
        {compteur && <span className="k-perm-compteur">{compteur}</span>}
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
        titre={t("jetons.cartes.lecture_titre")}
        compteur={tn("jetons.commun.droits", cartes.lecture.total)}
        explication={estAssistant ? t("jetons.cartes.lecture_assistant") : t("jetons.cartes.lecture_outil")}
        groupes={cartes.lecture.groupes}
        vide={t("jetons.cartes.lecture_vide")}
      />
      <CarteGenre
        genre="action"
        icone="main"
        titre={estAssistant ? t("jetons.cartes.action_assistant_titre") : t("jetons.cartes.action_outil_titre")}
        compteur={tn("jetons.commun.droits", cartes.action.total)}
        explication={estAssistant ? t("jetons.cartes.action_assistant") : t("jetons.cartes.action_outil")}
        groupes={cartes.action.groupes}
        vide={t("jetons.cartes.action_vide")}
      />
      <CarteGenre
        genre="jamais"
        icone="interdit"
        titre={t("jetons.cartes.jamais_titre")}
        compteur={t("jetons.cartes.jamais_compteur")}
        explication={t("jetons.cartes.jamais_explication")}
        groupes={cartes.jamais.groupes}
        vide=""
      />
    </div>
  );
}
