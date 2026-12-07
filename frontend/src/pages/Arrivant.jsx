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
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, errorText } from "../api.js";
import { canWrite, useAuth } from "../auth.jsx";
import { EncartProchaineAction, EnteteParcours, EtapesParcours, JournalParcours, PastilleParcours } from "../components/EtapesParcours.jsx";
import { ErrorState, Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { etapesArrivee } from "../cycle.js";
import { formaterDate } from "../format.js";

// Parcours d'arrivee d'un salarie : les cinq etapes, de la fiche RH a la remise signee et aux acces. Meme vue pour les
// RH (qui suivent) et l'informatique (qui agit) ; l'avancement est calcule par le serveur (GET /arrivee/{id}).
const ACTIONS = {
  besoins: "Saisir les besoins",
  preparation: "Préparer le matériel",
  remise: "Ouvrir la remise",
  acces: "Accorder les accès",
};

const COLONNES_BESOINS = [
  { cle: "type", titre: "Matériel", rendu: (b) => <>{b.type}{b.gamme ? ` (${b.gamme})` : ""}{b.quantite > 1 ? ` x${b.quantite}` : ""}</> },
  { cle: "statut", titre: "Statut", rendu: (b) => <BadgeStatut domaine="besoin" code={b.statut} /> },
];

export default function Arrivant() {
  const { id } = useParams();
  const { user } = useAuth();
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [err, setErr] = useState(null);

  const load = () => {
    setErr(null);
    api.get(`/arrivee/${id}`).then(setData).catch((e) => setErr(errorText(e)));
  };
  useEffect(() => { setData(null); load(); }, [id]);

  if (err) return <div><h1>Parcours d'arrivée</h1><ErrorState message={err} onRetry={load} /></div>;
  if (!data) return <div><h1>Parcours d'arrivée</h1><Loading label="Chargement du parcours" /></div>;

  const s = data.salarie;
  const surtitre = [
    s.date_arrivee && `Arrivée le ${formaterDate(s.date_arrivee)}`,
    s.service,
    s.matricule && <>Matricule <span className="k-id">{s.matricule}</span></>,
  ];

  return (
    <div>
      <EnteteParcours surtitre={surtitre} titre={`Arrivée de ${s.prenom} ${s.nom}`} etapes={data.etapes}
                      badges={<PastilleParcours etapes={data.etapes} etapeCourante={data.etape_courante} />} />

      <EncartProchaineAction
        action={data.prochaine_action}
        role={user.role}
        libellesBouton={ACTIONS}
        onNaviguer={navigate}
        texteTermine="remise signée et accès accordés."
      />

      <div className="k-parcours">
        <EtapesParcours etapes={etapesArrivee(data.etapes)} etapeCourante={data.etape_courante} />
        <div>
          <section className="card" aria-labelledby="titre-besoins-arrivee">
            <h2 id="titre-besoins-arrivee">Matériel demandé</h2>
            <Tableau legende="Détail du matériel demandé" legendeMasquee colonnes={COLONNES_BESOINS} lignes={data.besoins}
                     vide="Aucun besoin saisi pour ce salarié." empilable />
            {canWrite(user.role, "besoins") && s.statut !== "sorti" && (
              <p><Link to={`/besoins?user=${s.id}`}>Ajouter ou corriger les besoins</Link></p>
            )}
          </section>
          <JournalParcours journal={data.journal} />
        </div>
      </div>
    </div>
  );
}
