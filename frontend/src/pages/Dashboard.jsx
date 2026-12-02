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
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import CarteChiffre from "../components/charte/CarteChiffre.jsx";
import PanneauDetail from "../components/charte/PanneauDetail.jsx";
import Segmente from "../components/charte/Segmente.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { separerDeparts } from "../departs.js";
import { formaterDate } from "../format.js";
import { voitServiceEtDates } from "../lectureMinimisee.js";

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
  const [detail, setDetail] = useState(null);  // salarie en depart ouvert dans le panneau de detail
  const [vueDeparts, setVueDeparts] = useState("en_depart");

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
  // Le role lecture ne recoit pas la date de sortie (GET /users) : ni colonne ni ligne de detail, tri par nom.
  const avecDate = voitServiceEtDates(user.role);
  const { enDepart, sortisRecents } = separerDeparts(users, { parDate: avecDate });
  const afficheSortis = avecDate && vueDeparts === "sortis";
  const sortants = afficheSortis ? sortisRecents : enDepart;
  const legendeDeparts = !avecDate
    ? "Salariés en départ, par nom"
    : afficheSortis
      ? "Salariés sortis depuis 90 jours au plus, du plus récent au plus ancien"
      : "Salariés en départ, du plus proche au plus lointain";
  // Chaque carte mene a la liste deja filtree ; une alerte non nulle passe en rouge et le dit en mots.
  const cartes = [
    { cle: "users", label: "Utilisateurs", n: users.length, vers: "/utilisateurs", aide: "Ouvre Utilisateurs" },
    { cle: "actifs", label: "Actifs", n: assets.length, vers: "/materiel", aide: "Ouvre Matériel" },
    { cle: "affectes", label: "Affectés", n: byStatus("affecte"), vers: "/materiel?statut=affecte", aide: "Matériel, statut affecté" },
    { cle: "stock", label: "En stock", n: byStatus("stock"), vers: "/materiel?statut=stock", aide: "Matériel, statut stock" },
    user.role !== "rh" && { cle: "besoins", label: "Besoins à traiter", n: besoins, vers: "/besoins", aide: "Ouvre Besoins" },
    { cle: "anomalies", label: "Anomalies d'accès", n: anomalies, vers: "/revues", aide: anomalies ? "À traiter : ouvre Revue des accès" : "Ouvre Revue des accès", alerte: anomalies > 0 },
    user.role === "informatique" && { cle: "retard", label: "Échéances de renouvellement dépassées", n: retard, vers: "/renouvellements", aide: retard ? "En retard : ouvre Renouvellements" : "Ouvre Renouvellements", alerte: retard > 0 },
  ].filter(Boolean);
  const colonnesDeparts = [
    { cle: "salarie", titre: "Salarié", rendu: (u) => `${u.prenom || ""} ${u.nom || ""}`.trim() },
    { cle: "statut", titre: "Statut", rendu: (u) => <BadgeStatut domaine="salarie" code={u.statut} /> },
    avecDate && { cle: "date_sortie", titre: "Date de sortie", rendu: (u) => <span className="chiffres">{formaterDate(u.date_sortie)}</span> },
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
      <ul className="k-chiffres" aria-label="Chiffres clés">
        {cartes.map((c) => <CarteChiffre key={c.cle} valeur={c.n} libelle={c.label} aide={c.aide} vers={c.vers} alerte={c.alerte} />)}
      </ul>

      <div className={detail ? "k-avec-panneau" : undefined}>
        <section className="card" aria-labelledby="titre-departs">
          <div className="k-entete-liste">
            <h2 id="titre-departs">Départs à suivre</h2>
            <div className="k-rangee">
              {avecDate && (
                <Segmente
                  libelle="Vue des départs"
                  options={[
                    ["en_depart", `En départ (${enDepart.length})`],
                    ["sortis", `Sortis récents (${sortisRecents.length})`],
                  ]}
                  valeur={vueDeparts}
                  onChange={setVueDeparts}
                />
              )}
              <Link className="lien-texte" to="/sorties">Voir toutes les sorties</Link>
            </div>
          </div>
          <p className="muted">Entrée ou un clic ouvre le détail d'une ligne.</p>
          <Tableau legende={legendeDeparts} colonnes={colonnesDeparts} lignes={sortants}
                   vide={afficheSortis ? "Aucun salarié sorti au cours des 90 derniers jours." : "Aucun départ en cours."}
                   onOuvrir={setDetail} />
        </section>
        {detail && (
          <PanneauDetail key={detail.id} titre={`${detail.prenom || ""} ${detail.nom || ""}`.trim()} onFermer={() => setDetail(null)}>
            <dl className="k-liste-def">
              <dt>Statut</dt><dd><BadgeStatut domaine="salarie" code={detail.statut} /></dd>
              <dt>Matricule</dt><dd className="k-id">{detail.matricule || "-"}</dd>
              {avecDate && <><dt>Date de sortie</dt><dd className="chiffres">{formaterDate(detail.date_sortie)}</dd></>}
            </dl>
            <div className="k-rangee"><Link className="k-btn k-btn-principal" to={`/depart/${detail.id}`}>Suivre le parcours de départ</Link></div>
          </PanneauDetail>
        )}
      </div>
    </div>
  );
}
