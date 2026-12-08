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

import { useAuth } from "../auth.jsx";
import { useEffect } from "react";
import { Link, useLocation } from "react-router-dom";
import { TITRE_INTROUVABLE } from "../nav.js";

// Page 404 unique : meme texte pour une adresse inconnue et pour un element qui existe mais n'est pas le votre
// (une confirmation d'un autre compte, par exemple) ; rien ne permet de distinguer les deux cas.
export default function PageIntrouvable() {
  const portail = useAuth().user.role === "demandeur";
  const { pathname } = useLocation();
  // Une page qui se declare introuvable de l'interieur (confirmation inconnue) garde le titre « Page introuvable », pas celui de sa route.
  useEffect(() => { document.title = TITRE_INTROUVABLE; }, [pathname]);
  return (
    <div className="card page-introuvable">
      <p className="code" aria-hidden="true">404</p>
      <h1>Page introuvable</h1>
      <p className="muted">Cette adresse n'existe pas ou n'est plus disponible.</p>
      <Link to={portail ? "/mes-tickets" : "/"}>{portail ? "Retour à mes tickets" : "Retour à Aujourd'hui"}</Link>
    </div>
  );
}
