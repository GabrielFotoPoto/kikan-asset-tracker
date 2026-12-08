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
import { api, errorText } from "../api.js";
import { useAuth } from "../auth.jsx";
import { MessageErreur } from "../components/State.jsx";

export default function APropos() {
  const { user } = useAuth();
  const it = user?.role === "informatique";
  const [d, setD] = useState(null);
  const [maj, setMaj] = useState(null);
  const [verif, setVerif] = useState(false);
  const [err, setErr] = useState(null);

  useEffect(() => {
    api.get("/apropos").then(setD).catch((e) => setErr(errorText(e)));
    if (it) api.get("/apropos/mise-a-jour").then(setMaj).catch(() => {});
  }, [it]);

  const verifierMaintenant = () => {
    setVerif(true);
    api.get("/apropos/mise-a-jour?forcer=true")
      .then(setMaj)
      .catch(() => {})
      .finally(() => setVerif(false));
  };

  if (err) return <div><h1>À propos</h1><MessageErreur>{err}</MessageErreur></div>;
  if (!d) return <div><h1>À propos</h1><p className="muted" role="status">Chargement...</p></div>;

  return (
    <div>
      <h1 className="apropos-titre">
        <img className="apropos-icone" src="/icon-192.png" alt="" width={40} height={40} />À propos de {d.application}
      </h1>

      <div className="card">
        <h2>Version</h2>
        {d.developpement ? (
          <p><strong>Version de développement</strong>{" "}
            <span className="muted">(construction locale : le numéro de version n'est renseigné que sur les images publiées)</span></p>
        ) : (
          <p><strong>{d.version}</strong>{d.date_publication && <span className="muted"> - publiée le {d.date_publication}</span>}</p>
        )}
        <p>
          {d.liens.version && <><a href={d.liens.version} target="_blank" rel="noopener noreferrer">Notes de cette version</a> - </>}
          <a href={d.liens.journal} target="_blank" rel="noopener noreferrer">Historique des changements</a>
        </p>
        {it && maj && maj.verification_active && (
          <div className="apropos-maj">
            {maj.disponible ? (
              <div>
                <p>
                  <span className="badge bad">Mise à jour disponible</span>{" "}
                  <strong>v{maj.derniere_version}</strong>
                  {maj.date_publication && <span className="muted"> (publiée le {maj.date_publication})</span>}
                  {" - "}
                  <a href={maj.url_release} target="_blank" rel="noopener noreferrer">Voir les notes de version</a>
                </p>
                <p className="muted apropos-maj-aide">
                  Après avoir lu le journal des changements, lancez sur le serveur (sauvegarde préalable puis bascule des conteneurs) :
                </p>
                <pre className="k-exemple" tabIndex={0} role="region" aria-label="Commande de mise à jour">
                  <code>{`./scripts/update.sh ${maj.derniere_version}`}</code>
                </pre>
              </div>
            ) : maj.erreur ? (
              <p className="muted" role="status">
                Vérification des mises à jour : {maj.erreur}{" "}
                <button type="button" className="ghost apropos-action" disabled={verif} onClick={verifierMaintenant}>
                  {verif ? "Vérification..." : "Réessayer"}
                </button>
              </p>
            ) : (
              <p>
                <span className="badge ok">À jour</span>{" "}
                {maj.derniere_version && <span className="muted">Dernière version publiée sur GitHub : v{maj.derniere_version}</span>}
                <button type="button" className="ghost apropos-action" disabled={verif} onClick={verifierMaintenant}>
                  {verif ? "Vérification..." : "Vérifier maintenant"}
                </button>
              </p>
            )}
          </div>
        )}
        <p className="muted apropos-python">Python {d.python}</p>
      </div>

      <div className="card">
        <h2>Licence et auteur</h2>
        <p>{d.copyright}.</p>
        <p>
          Logiciel libre distribué sous licence <strong>{d.licence.nom}</strong>.{" "}
          <a href={d.licence.texte} target="_blank" rel="noopener noreferrer">Texte de la licence</a>
        </p>
        <p className="muted">Ce programme est distribué dans l'espoir qu'il sera utile, mais SANS AUCUNE GARANTIE. {d.ia}</p>
        <p>
          <a href={d.liens.depot} target="_blank" rel="noopener noreferrer">Code source sur GitHub</a> -{" "}
          <a href={d.liens.problemes} target="_blank" rel="noopener noreferrer">Signaler un problème</a>
        </p>
      </div>

      <div className="card">
        <h2>Composants et licences tierces</h2>
        <div className="k-defile" tabIndex={0} role="region" aria-label="Composants et licences tierces">
          <table>
            <caption className="visually-hidden">Composants et licences tierces</caption>
            <thead><tr><th scope="col">Composant</th><th scope="col">Rôle</th><th scope="col">Version</th><th scope="col">Licence</th></tr></thead>
            <tbody>
              {d.composants.map((c) => (
                <tr key={c.nom}><td>{c.nom}</td><td>{c.role}</td><td>{c.version || "-"}</td><td>{c.licence}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
