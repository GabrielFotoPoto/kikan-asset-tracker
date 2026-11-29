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

import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, errorText } from "../api.js";
import CarteConfirmation from "../components/CarteConfirmation.jsx";
import PageIntrouvable from "../components/PageIntrouvable.jsx";
import { ErrorState, Loading } from "../components/State.jsx";

// Page seule d'une confirmation (lot 0c-2), ouverte depuis "A valider" ou un lien de l'assistant. Une confirmation n'existe
// que pour son delegant : pour tout autre compte, et pour un identifiant inconnu ou mal forme, la meme page 404.
const FORME_ID = /^[0-9a-f]{32}$/;

export default function Confirmation() {
  const { id } = useParams();
  const [carte, setCarte] = useState(null);
  const [introuvable, setIntrouvable] = useState(!FORME_ID.test(id || ""));
  const [err, setErr] = useState(null);

  const charger = () => {
    if (!FORME_ID.test(id || "")) { setIntrouvable(true); return; }
    setErr(null);
    api.get(`/confirmations/${id}`)
      .then((c) => { setCarte(c); setIntrouvable(false); })
      .catch((e) => { if (e.status === 404 || e.status === 422) setIntrouvable(true); else setErr(errorText(e)); });
  };
  useEffect(charger, [id]);

  if (introuvable) return <PageIntrouvable />;
  if (err) return <ErrorState message={err} onRetry={charger} />;
  if (!carte) return <Loading label="Chargement de la demande" />;
  return (
    <div>
      <h2>Confirmation {carte.numero}</h2>
      <p className="muted">
        Une action preparee par un assistant qui agit pour vous attend votre decision. Le recapitulatif ci-dessous est celui que Kikan
        a enregistre : c'est exactement ce qui sera ecrit si vous validez. <Link to="/a-valider">Toutes vos demandes a valider</Link>
      </p>
      <CarteConfirmation carte={carte} onIntrouvable={() => setIntrouvable(true)} />
    </div>
  );
}
