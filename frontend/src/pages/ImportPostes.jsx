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
import { octetsEnBase64 } from "../fichiers.js";
import { EXEMPLE_CSV, aCreer, resultatImport } from "../postes.js";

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
        setMsg(`Import terminé : ${r.resume.cree || 0} poste(s) créé(s), ${r.resume.ignore || 0} ignoré(s), ${r.resume.refuse || 0} refusé(s).`);
        onImporte();
      }
    } catch (ex) { setErr(errorText(ex)); }
  };

  const n = aCreer(rapport);
  return (
    <div className="card">
      <h2 style={{ marginTop: 0 }}>Importer une liste de postes (CSV)</h2>
      <p className="muted">
        Pour la première installation. Fichier CSV d'Excel (UTF-8 ou Windows-1252), séparateur point-virgule, une ligne d'en-tête <code>code;libelle;alias</code>.
        Alias séparés par des virgules ; un code vide est proposé depuis le libellé. Une ligne dont le code existe déjà est ignorée :
        l'import ne modifie ni ne désactive jamais un poste existant. Le fichier ne contient aucune donnée personnelle.
      </p>
      <pre className="muted" style={{ margin: "0 0 10px" }}>{EXEMPLE_CSV}</pre>
      <div className="row" style={{ alignItems: "center" }}>
        <input type="file" accept=".csv,text/csv" aria-label="Fichier CSV des postes" onChange={choisir} />
        <button type="button" disabled={!contenu} onClick={() => envoyer(true)}>Simuler</button>
        <button type="button" disabled={n === 0} onClick={() => envoyer(false)}>Importer {n} poste(s)</button>
      </div>
      {rapport && (
        <>
          <p className="muted">
            {rapport.simulation ? `Simulation de ${nom} : rien n'est encore écrit.` : `Import de ${nom} réalisé.`}
            {rapport.simulation && " L'import réel est refusé si le fichier a changé depuis la simulation."}
          </p>
          {rapport.mention_encodage && <p className="warn">{rapport.mention_encodage}</p>}
          <table>
            <thead><tr><th>Ligne</th><th>Code</th><th>Libellé</th><th>Résultat</th></tr></thead>
            <tbody>
              {rapport.lignes.map((l) => (
                <tr key={l.ligne}>
                  <td>{l.ligne}</td><td><code>{l.code || "-"}</code></td><td>{l.libelle}</td><td>{resultatImport(l)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}
