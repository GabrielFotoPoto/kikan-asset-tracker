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
import { Link } from "react-router-dom";
import { api, errorText } from "../api.js";
import { Feedback } from "../components/Notifications.jsx";
import { Empty, Loading } from "../components/State.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { formaterDate } from "../format.js";
import { identifiantMateriel, nomMateriel } from "../support.js";

// Portail salarie, Mon materiel : materiel affecte au salarie, en lecture seule (cartes sur telephone) ; chaque ligne
// propose de signaler un probleme (feuille « Ouvrir un ticket » de Mes tickets, le materiel deja choisi).
export default function MonMateriel() {
  const [items, setItems] = useState(null);
  const [err, setErr] = useState(null);

  useEffect(() => {
    api.get("/mon-espace/materiel")
      .then((r) => setItems(r || []))
      .catch((e) => { setErr(errorText(e)); setItems([]); });
  }, []);

  const colonnes = [
    { cle: "nom", titre: "Matériel", rendu: (a) => <strong>{nomMateriel(a)}</strong> },
    { cle: "type", titre: "Type", rendu: (a) => a.type || "-" },
    { cle: "identifiant", titre: "Identifiant", rendu: (a) => <span className="k-id">{identifiantMateriel(a)}</span> },
    { cle: "date_remise", titre: "Remis le", rendu: (a) => <span className="chiffres">{formaterDate(a.date_remise)}</span> },
    {
      cle: "actions", titre: "Actions", classe: "k-actions", rendu: (a) => (
        <Link to={`/mes-tickets?nouveau=1&asset=${a.id}`} className="k-btn k-btn-secondaire k-btn-petit"
              aria-label={`Signaler un problème : ${nomMateriel(a)} ${identifiantMateriel(a)}`}>
          Signaler un problème
        </Link>
      ),
    },
  ];

  return (
    <div>
      <h1>Mon matériel</h1>
      <p className="k-intro">Le matériel qui vous est actuellement affecté, en lecture seule. Un problème ? Signalez-le depuis la ligne concernée.</p>
      <Feedback err={err} />
      <section className="card" aria-labelledby="titre-mon-materiel">
        <h2 id="titre-mon-materiel">Matériel affecté</h2>
        {items === null ? <Loading label="Chargement de votre matériel" />
          : items.length === 0 ? <Empty title="Aucun matériel ne vous est affecté" hint="Le matériel qui vous sera remis apparaîtra ici." />
          : <Tableau legende="Mon matériel" legendeMasquee colonnes={colonnes} lignes={items} empilable />}
      </section>
    </div>
  );
}
