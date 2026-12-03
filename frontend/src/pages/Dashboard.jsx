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
import Bouton from "../components/charte/Bouton.jsx";
import CarteAttention from "../components/charte/CarteAttention.jsx";
import CarteChiffre from "../components/charte/CarteChiffre.jsx";
import PanneauDetail from "../components/charte/PanneauDetail.jsx";
import Segmente from "../components/charte/Segmente.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { etatAccueil, normaliserAccueil, pourcentageAnneau, texteTroncatureDeparts } from "../departs.js";
import { formaterDate, formaterDateLongue } from "../format.js";
import { voitServiceEtDates } from "../lectureMinimisee.js";

export default function Dashboard() {
  const { user } = useAuth();
  const [backup, setBackup] = useState(null);
  const [maj, setMaj] = useState(null);
  const [accueil, setAccueil] = useState(null);
  // Besoins, anomalies et echeances depassees sont partages avec le menu (une seule lecture) ; revenir sur l'accueil
  // les relit si la derniere lecture n'est pas toute recente, tandis que GET /accueil renvoie les agregats a jour.
  const { valeurs, recharger } = useCompteurs();
  const [err, setErr] = useState(null);
  const [detail, setDetail] = useState(null);  // salarie en depart ouvert dans le panneau de detail
  const [vueDeparts, setVueDeparts] = useState("en_depart");

  const chargerAccueil = () => {
    setErr(null);
    api.get("/accueil")
      .then((donnees) => {
        setAccueil(donnees);
        setErr(null);
      })
      .catch((e) => setErr(e.message || "Erreur lors du chargement du tableau de bord."));
  };

  useEffect(() => {
    chargerAccueil();
    if (user.role === "informatique") {
      api.get("/backup/status").then(setBackup).catch(() => {});
      api.get("/apropos/mise-a-jour").then(setMaj).catch(() => {});
    }
    recharger();
  }, []);

  // Le role lecture ne recoit ni date_sortie ni sortis_recents (GET /accueil) : ni colonne ni ligne de detail, tri par nom.
  const avecDate = voitServiceEtDates(user.role);
  const etat = etatAccueil(accueil, err);
  const donnees = normaliserAccueil(accueil, { avecDate });

  const colonnesDeparts = [
    { cle: "salarie", titre: "Salarié", rendu: (u) => `${u.prenom || ""} ${u.nom || ""}`.trim() },
    { cle: "statut", titre: "Statut", rendu: (u) => <BadgeStatut domaine="salarie" code={u.statut} /> },
    avecDate && { cle: "date_sortie", titre: "Date de sortie", rendu: (u) => <span className="chiffres">{formaterDate(u.date_sortie)}</span> },
  ].filter(Boolean);

  let contenuAccueil = null;
  if (etat === "chargement") {
    contenuAccueil = (
      <section className="card" role="status" aria-live="polite" aria-busy="true">
        <p className="muted">Chargement du tableau de bord...</p>
        <div className="skeleton" aria-hidden="true">
          <span className="skeleton-bar" /><span className="skeleton-bar w80" /><span className="skeleton-bar w60" />
        </div>
      </section>
    );
  } else if (etat === "indisponible") {
    contenuAccueil = (
      <section className="card" role="status" aria-live="polite">
        <p className="muted">Les données du tableau de bord sont temporairement indisponibles.</p>
        <div className="k-rangee">
          <Bouton onClick={chargerAccueil}>Réessayer</Bouton>
        </div>
      </section>
    );
  } else {
    const { utilisateurs, actifs, compteurs: cAccueil, departs } = donnees;
    const nbUsers = utilisateurs.total;
    const nbEnDepart = utilisateurs.enDepart;
    const nbActifs = actifs.total;
    const nbAffectes = actifs.affecte;
    const nbStock = actifs.stock;
    const besoins = cAccueil.besoins ?? valeurs.besoins ?? 0;
    const anomalies = cAccueil.anomalies ?? valeurs.anomalies ?? 0;
    const retard = cAccueil.retard ?? valeurs.retard ?? 0;
    const { enDepart, enDepartTotal, sortisRecents, sortisRecentsTotal } = departs;
    const afficheSortis = avecDate && vueDeparts === "sortis";
    const sortants = afficheSortis ? sortisRecents : enDepart;
    const totalCourant = afficheSortis ? sortisRecentsTotal : enDepartTotal;
    const ordreDeparts = !avecDate
      ? "par ordre alphabétique"
      : afficheSortis
        ? "du plus récent au plus ancien"
        : "du plus proche au plus lointain";
    const noteTroncature = texteTroncatureDeparts(sortants.length, totalCourant, { ordre: ordreDeparts });
    const pctAffectes = pourcentageAnneau(nbAffectes, nbActifs);
    const pctStock = pourcentageAnneau(nbStock, nbActifs);
    const legendeDeparts = !avecDate
      ? "Salariés en départ, par nom"
      : afficheSortis
        ? "Salariés sortis depuis 90 jours au plus, du plus récent au plus ancien"
        : "Salariés en départ, du plus proche au plus lointain";
    const attentions = [
      user.role !== "rh" && {
        cle: "besoins", n: besoins, label: "Besoins à préparer",
        aide: besoins > 0 ? "Souhaits RH en attente de matériel" : "Aucun souhait RH en attente",
        action: "Préparer", vers: "/besoins", ton: besoins > 0 ? "info" : "neutre",
      },
      {
        cle: "anomalies", n: anomalies, label: "Anomalies d'accès",
        aide: anomalies > 0 ? "À traiter dans la revue des accès" : "Aucune anomalie à traiter",
        action: "Ouvrir la revue", vers: "/revues", ton: anomalies > 0 ? "danger" : "neutre",
      },
      user.role === "informatique" && {
        cle: "retard", n: retard, label: "Renouvellements en retard",
        aide: retard > 0 ? "Échéances dépassées, à arbitrer" : "Aucune échéance dépassée",
        action: "Voir les échéances", vers: "/renouvellements", ton: retard > 0 ? "attention" : "neutre",
      },
    ].filter(Boolean);
    const cartes = [
      {
        cle: "users", label: "Utilisateurs", n: nbUsers, vers: "/utilisateurs",
        aide: nbEnDepart > 0 ? `dont ${nbEnDepart} en départ` : "Aucun départ en cours",
      },
      {
        cle: "actifs", label: "Actifs", n: nbActifs, vers: "/materiel",
        aide: `${nbStock} en stock`,
      },
      {
        cle: "affectes", label: "Affectés", n: nbAffectes, vers: "/materiel?statut=affecte",
        aide: nbActifs > 0 ? `${nbAffectes} / ${nbActifs} actifs` : "Aucun actif",
        anneau: pctAffectes !== null ? { pct: pctAffectes, ton: "brand" } : null,
      },
      {
        cle: "stock", label: "En stock", n: nbStock, vers: "/materiel?statut=stock",
        aide: nbActifs > 0 ? `${nbStock} / ${nbActifs} actifs` : "Aucun actif",
        anneau: pctStock !== null ? { pct: pctStock, ton: "accent" } : null,
      },
    ];
    contenuAccueil = (
      <>
        <ul className="k-attention" aria-label="À traiter">
          {attentions.map((a) => (
            <CarteAttention key={a.cle} valeur={a.n} libelle={a.label} aide={a.aide} action={a.action} vers={a.vers} ton={a.ton} />
          ))}
        </ul>
        <ul className="k-chiffres k-chiffres-accueil" aria-label="Chiffres clés">
          {cartes.map((c) => <CarteChiffre key={c.cle} valeur={c.n} libelle={c.label} aide={c.aide} vers={c.vers} anneau={c.anneau} />)}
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
                      ["en_depart", `En départ (${enDepartTotal})`],
                      ["sortis", `Sortis récents (${sortisRecentsTotal})`],
                    ]}
                    valeur={vueDeparts}
                    onChange={setVueDeparts}
                  />
                )}
                <Link className="lien-texte" to="/sorties">Voir toutes les sorties</Link>
              </div>
            </div>
            <div role="status" aria-live="polite">
              {noteTroncature && <p id="note-troncature-departs" className="muted">{noteTroncature}</p>}
            </div>
            <p className="muted">Entrée ou un clic ouvre le détail d'une ligne.</p>
            <Tableau legende={legendeDeparts} colonnes={colonnesDeparts} lignes={sortants}
                     decritPar={noteTroncature ? "note-troncature-departs" : undefined}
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
      </>
    );
  }

  return (
    <div>
      <div className="k-entete-accueil">
        <h1>Tableau de bord</h1>
        <span className="k-date-accueil">{formaterDateLongue()}</span>
      </div>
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
      {contenuAccueil}
    </div>
  );
}
