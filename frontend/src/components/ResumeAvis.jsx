/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google).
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

import { Fragment } from "react";
import { analyserResumeAvis } from "../resumeAvis.js";
import LienExterne from "./LienExterne.jsx";

function rendreInline(noeuds, prefixe) {
  return noeuds.map((n, i) => {
    const cle = `${prefixe}-${i}`;
    if (n.type === "texte") return <Fragment key={cle}>{n.valeur}</Fragment>;
    if (n.type === "br") return <br key={cle} />;
    if (n.type === "gras") return <strong key={cle}>{rendreInline(n.contenu, cle)}</strong>;
    if (n.type === "italique") return <em key={cle}>{rendreInline(n.contenu, cle)}</em>;
    if (n.type === "code") return <code key={cle}>{n.valeur}</code>;
    if (n.type === "lien") return <LienExterne key={cle} href={n.href}>{n.texte}</LienExterne>;
    return null;
  });
}

// Mise en forme sure du resume d'un avis CERT-FR (affichage uniquement, sans injection HTML).
export default function ResumeAvis({ texte, blocs: blocsFournis, siVide = null }) {
  const blocs = blocsFournis ?? analyserResumeAvis(texte);
  if (blocs.length === 0) return siVide;
  return (
    <div className="k-resume-avis">
      {blocs.map((b, i) => (b.type === "liste" ? (
        <ul key={i} className="k-liste-puces">
          {b.items.map((item, j) => <li key={j}>{rendreInline(item, `l${i}-${j}`)}</li>)}
        </ul>
      ) : (
        <p key={i}>{rendreInline(b.contenu, `p${i}`)}</p>
      )))}
    </div>
  );
}
