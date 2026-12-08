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

import { forwardRef, useId } from "react";

// Champ de formulaire : libelle visible toujours present, aide et erreur reliees a la saisie (aria-describedby),
// erreur annoncee (aria-invalid, texte « ! » + message, jamais la seule couleur). element : input, textarea ou select.
// required : mention visible « (obligatoire) », masquee aux lecteurs d'ecran (l'attribut natif l'annonce deja, nom accessible inchange).
// id : facultatif, pour viser la saisie depuis la page (focus du premier champ manquant) ; sinon un id genere.
const Champ = forwardRef(function Champ({ libelle, aide, erreur, element = "input", className = "", id: idFourni, children, ...saisie }, ref) {
  const idGenere = useId();
  const id = idFourni || idGenere;
  const idAide = aide ? `${id}-aide` : null;
  const idErreur = erreur ? `${id}-erreur` : null;
  const Saisie = element;
  return (
    <div className={["k-champ", erreur && "erreur", className].filter(Boolean).join(" ")}>
      <label className="k-libelle" htmlFor={id}>{libelle}{saisie.required && <span className="k-obligatoire" aria-hidden="true"> (obligatoire)</span>}</label>
      <Saisie ref={ref} id={id} className="k-saisie" aria-invalid={erreur ? true : undefined}
              aria-describedby={[idAide, idErreur].filter(Boolean).join(" ") || undefined} {...saisie}>
        {children}
      </Saisie>
      {aide && <span id={idAide} className="k-aide">{aide}</span>}
      {erreur && <p id={idErreur} className="k-msg-erreur" role="alert">{`! ${erreur}`}</p>}
    </div>
  );
});

export default Champ;
