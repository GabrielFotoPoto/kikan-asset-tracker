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

import { useState } from "react";
import { api, errorText } from "../api.js";
import { GroupeReglages } from "../components/Reglages.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { octetsEnBase64 } from "../fichiers.js";
import { compter, pluriel } from "../format.js";
import { EXEMPLE_CSV, aCreer, resultatImport } from "../postes.js";

const COLONNES = [
  { cle: "ligne", titre: "Ligne", classe: "k-nombre" },
  { cle: "code", titre: "Code", rendu: (l) => <span className="k-id">{l.code || "-"}</span> },
  { cle: "libelle", titre: "Libellé" },
  { cle: "resultat", titre: "Résultat", rendu: resultatImport },
];

// Parametrage > Postes : import d'une liste de postes en CSV (lot 0b-2). Simulation d'abord ; l'import reel cree seulement
// les postes nouveaux et il est refuse si le fichier a change depuis la simulation.
export default function ImportPostes({ setErr, setMsg, onImporte }) {
  const [contenu, setContenu] = useState(null);
  const [nom, setNom] = useState("");
  const [rapport, setRapport] = useState(null);

  const choisir = async (e) => {
    setRapport(null); setErr(null);
    const fichier = e.target.files?.[0];
    if (!fichier) { setContenu(null); return; }
    setNom(fichier.name);
    setContenu(octetsEnBase64(await fichier.arrayBuffer())); // decode par le serveur (UTF-8 ou Windows-1252)
  };

  const envoyer = async (simulation) => {
    setErr(null); setMsg(null);
    try {
      const r = await api.post("/parametres/postes/import", { fichier: contenu, simulation, empreinte: simulation ? null : rapport.empreinte });
      setRapport(r);
      if (!simulation) {
        const crees = r.resume.cree || 0;
        const ignores = r.resume.ignore || 0;
        const refuses = r.resume.refuse || 0;
        setMsg(`Import terminé : ${compter(crees, "poste")} ${pluriel(crees, "créé")}, ${ignores} ${pluriel(ignores, "ignoré")}, ${refuses} ${pluriel(refuses, "refusé")}.`);
        onImporte();
      }
    } catch (ex) { setErr(errorText(ex)); }
  };

  const n = aCreer(rapport);
  return (
    <GroupeReglages titre="Importer une liste de postes (CSV)"
      aide={<>
        Pour la première installation. Fichier CSV d'Excel (UTF-8 ou Windows-1252), séparateur point-virgule, une ligne d'en-tête <code>code;libelle;alias</code>.
        Alias séparés par des virgules ; un code vide est proposé depuis le libellé. Une ligne dont le code existe déjà est ignorée :
        l'import ne modifie ni ne désactive jamais un poste existant. Le fichier ne contient aucune donnée personnelle.
      </>}>
      <pre className="k-exemple" tabIndex={0} role="region" aria-label="Exemple de fichier CSV">{EXEMPLE_CSV}</pre>
      <div className="k-rangee">
        <label className="k-btn k-btn-secondaire k-depot">
          <input type="file" className="visually-hidden" accept=".csv,text/csv" onChange={choisir} />
          {nom ? "Changer de fichier CSV…" : "Choisir le fichier CSV des postes…"}
        </label>
        {nom && <span className="k-id k-coupe">{nom}</span>}
        <Bouton disabled={!contenu} onClick={() => envoyer(true)}>Simuler</Bouton>
        <Bouton variante="principal" disabled={n === 0} onClick={() => envoyer(false)}>Importer {compter(n, "poste")}</Bouton>
      </div>
      {rapport && (
        <div className="k-pile k-espace-haut">
          <p className="muted">
            {rapport.simulation ? `Simulation de ${nom} : rien n'est encore écrit.` : `Import de ${nom} réalisé.`}
            {rapport.simulation && " L'import réel est refusé si le fichier a changé depuis la simulation."}
          </p>
          {rapport.mention_encodage && <p className="k-encadre attention">{rapport.mention_encodage}</p>}
          <Tableau legende="Résultat ligne par ligne" legendeMasquee colonnes={COLONNES} lignes={rapport.lignes} cleLigne={(l) => l.ligne} empilable />
        </div>
      )}
    </GroupeReglages>
  );
}
