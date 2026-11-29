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
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { useCompteurs } from "../compteurs.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { trierDeparts } from "../departs.js";
import { formaterDate, libelleStatutSalarie } from "../format.js";

export default function Dashboard() {
  const { user } = useAuth();
  const [backup, setBackup] = useState(null);
  const [maj, setMaj] = useState(null);
  const [users, setUsers] = useState([]);
  const [assets, setAssets] = useState([]);
  // Besoins, anomalies et echeances depassees sont partages avec le menu (une seule lecture) ; revenir sur l'accueil
  // les relit si la derniere lecture n'est pas toute recente.
  const { valeurs, recharger } = useCompteurs();
  const besoins = valeurs.besoins ?? 0;
  const anomalies = valeurs.anomalies ?? 0;
  const retard = valeurs.retard ?? 0;
  const [err, setErr] = useState(null);

  useEffect(() => {
    Promise.all([api.get("/users"), api.get("/assets")])
      .then(([u, a]) => { setUsers(u); setAssets(a); })
      .catch((e) => setErr(e.message));
    if (user.role === "informatique") {
      api.get("/backup/status").then(setBackup).catch(() => {});
      api.get("/apropos/mise-a-jour").then(setMaj).catch(() => {});
    }
    recharger();
  }, []);

  const byStatus = (s) => assets.filter((a) => a.statut === s).length;
  const sortants = trierDeparts(users);
  // Chaque tuile mene a la liste deja filtree ; les alertes passent en rouge des qu'elles sont non nulles.
  const tuiles = [
    { cle: "users", label: "Utilisateurs", n: users.length, vers: "/utilisateurs", cible: "Ouvre Utilisateurs" },
    { cle: "actifs", label: "Actifs", n: assets.length, vers: "/materiel", cible: "Ouvre Matériel" },
    { cle: "affectes", label: "Affectés", n: byStatus("affecte"), vers: "/materiel?statut=affecte", cible: "Matériel, statut affecté" },
    { cle: "stock", label: "En stock", n: byStatus("stock"), vers: "/materiel?statut=stock", cible: "Matériel, statut stock" },
    user.role !== "rh" && { cle: "besoins", label: "Besoins à traiter", n: besoins, vers: "/besoins", cible: "Ouvre Besoins" },
    { cle: "anomalies", label: "Anomalies d'accès", n: anomalies, vers: "/revues", cible: "Ouvre Revue des accès", couleur: anomalies ? "var(--danger)" : null },
    user.role === "informatique" && { cle: "retard", label: "Échéances de renouvellement dépassées", n: retard, vers: "/renouvellements", cible: "Ouvre Renouvellements", couleur: retard ? "var(--danger)" : null },
  ].filter(Boolean);

  return (
    <div>
      <h1>Tableau de bord</h1>
      <Feedback err={err} />
      {backup?.alerte && (
        <div className="card" role="alert">
          <strong>Sauvegarde à vérifier.</strong>{" "}
          {backup.configure ? (backup.dernier_echec ? "La dernière tentative a échoué." : `La dernière sauvegarde réussie date de ${backup.age_heures} h.`) : "Aucune sauvegarde enregistrée."}{" "}
          <Link className="lien-texte" to="/sauvegarde">Voir le détail</Link>
        </div>
      )}
      {maj?.disponible && (
        <div className="card" role="status">
          <strong>Nouvelle version disponible : v{maj.derniere_version}</strong>
          {!maj.developpement && maj.version_actuelle && ` (version installée : v${maj.version_actuelle})`}.{" "}
          <Link to="/a-propos">Voir les instructions de mise à jour</Link>
        </div>
      )}
      <div className="tiles">
        {tuiles.map((t) => (
          <Link key={t.cle} to={t.vers} className="card tile">
            <div className="n" style={t.couleur ? { color: t.couleur } : undefined}>{t.n}</div>
            <div className="l">{t.label}</div>
            <div className="go">{t.cible}</div>
          </Link>
        ))}
      </div>

      <div className="card">
        <h2>Départs à suivre</h2>
        {sortants.length === 0 ? (
          <p className="muted">Aucun départ en cours.</p>
        ) : (
          <table>
            <thead><tr><th>Salarié</th><th>Statut</th><th>Date de sortie</th></tr></thead>
            <tbody>
              {sortants.map((u) => (
                <tr key={u.id}>
                  <td>{u.prenom} {u.nom}</td>
                  <td><span className="badge">{libelleStatutSalarie(u.statut)}</span></td>
                  <td>{formaterDate(u.date_sortie)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
