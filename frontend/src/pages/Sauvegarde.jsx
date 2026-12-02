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
import { Feedback } from "../components/Notifications.jsx";
import { Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import { pluriel } from "../format.js";
import { etatSauvegarde, horodatageUtc, tailleSauvegarde } from "../pilotage.js";

// Etat de la sauvegarde (lecture seule) : l'outil de sauvegarde ecrit son etat, Kikan l'affiche et alerte si elle est ancienne.
export default function Sauvegarde() {
  const [s, setS] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => { api.get("/backup/status").then(setS).catch((e) => setErr(errorText(e))); }, []);
  const etat = etatSauvegarde(s);

  return (
    <div>
      <div className="k-entete-page">
        <h1>Sauvegarde</h1>
      </div>
      <Feedback err={err} />
      {!s && !err && <Loading label="Chargement de l'état de la sauvegarde" />}
      {s && (
        <section className="card" aria-labelledby="titre-sauvegarde">
          <div className="k-entete-liste">
            <h2 id="titre-sauvegarde">Dernière sauvegarde</h2>
            <BadgeStatut ton={etat.ton}>{etat.libelle}</BadgeStatut>
          </div>
          {!s.configure ? (
            <p className="k-encadre danger k-espace-haut">{s.message}</p>
          ) : (
            <dl className="k-liste-def k-espace-haut">
              <dt>Dernière sauvegarde réussie</dt>
              <dd>{horodatageUtc(s.dernier_succes)}{s.age_heures != null && ` - il y a ${s.age_heures} h`}</dd>
              <dt>Fichier</dt><dd><span className="k-id k-coupe">{s.fichier || "-"}</span> ({tailleSauvegarde(s.taille)})</dd>
              <dt>Destination</dt><dd>{s.destination || "-"}</dd>
              <dt>Rétention</dt><dd>{s.retention || "-"} ; {s.conserves ?? "-"} {pluriel(s.conserves, "sauvegarde")} {pluriel(s.conserves, "conservée")}</dd>
              <dt>Durée</dt><dd>{s.duree_s != null ? `${s.duree_s} s` : "-"}</dd>
              {s.dernier_echec && (
                <><dt>Dernier échec</dt><dd><BadgeStatut ton="danger">Échec</BadgeStatut> {horodatageUtc(s.dernier_echec)} : {s.message}</dd></>
              )}
            </dl>
          )}
          <p className="k-aide k-espace-haut">
            Alerte si la dernière sauvegarde date de plus de {s.seuil_heures} h ou si la dernière tentative a échoué. Kikan ne lance pas les
            sauvegardes : elles sont planifiées sur le serveur (docs/SAUVEGARDE.md). La clé privée de déchiffrement doit être conservée
            <strong> hors du serveur</strong> : sans elle, aucune sauvegarde ne peut être restaurée.
          </p>
        </section>
      )}
    </div>
  );
}
