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
import { RecherchePaletteIntegree } from "../components/Palette.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import CarteAttention from "../components/charte/CarteAttention.jsx";
import CarteChiffre from "../components/charte/CarteChiffre.jsx";
import IllustrationVide from "../components/charte/IllustrationVide.jsx";
import PanneauDetail from "../components/charte/PanneauDetail.jsx";
import Segmente from "../components/charte/Segmente.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import {
  titreAccueil,
  titreDocumentAccueil,
  actionsFrequentesAccueil,
  cartesAttentionAccueil,
  phraseResumeAccueil,
  texteToutEstAJour,
  titreSectionAttention,
} from "../accueil.js";
import { etatAccueil, normaliserAccueil, pourcentageAnneau, texteTroncatureDeparts } from "../departs.js";
import { formaterDate, formaterDateLongue } from "../format.js";
import { t } from "../i18n.js";
import { voitServiceEtDates } from "../lectureMinimisee.js";
import { avertissementSauvegarde } from "../pilotage.js";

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
      .catch((e) => setErr(e.message || t("accueil.dashboard.erreur_chargement")));
  };

  useEffect(() => {
    chargerAccueil();
    if (user.role === "informatique") {
      api.get("/backup/status").then(setBackup).catch(() => {});
      api.get("/apropos/mise-a-jour").then(setMaj).catch(() => {});
    }
    recharger();
  }, []);

  // Titre de l'onglet « Aujourd'hui - Kikan » applique localement (sans modifier nav.js, en parallele sur le lot B1).
  // Un micro-rappel apres la passe d'effets garantit qu'il l'emporte sur l'effet parent d'App.jsx.
  useEffect(() => {
    let annule = false;
    document.title = titreDocumentAccueil();
    queueMicrotask(() => {
      if (!annule) document.title = titreDocumentAccueil();
    });
    return () => { annule = true; };
  }, [user]);

  // Le role lecture ne recoit ni date_sortie ni sortis_recents (GET /accueil) : ni colonne ni ligne de detail, tri par nom.
  const avecDate = voitServiceEtDates(user.role);
  const etat = etatAccueil(accueil, err);
  const donnees = normaliserAccueil(accueil, { avecDate });
  const actionsFrequentes = actionsFrequentesAccueil(user.role);

  const colonnesDeparts = [
    { cle: "salarie", titre: t("accueil.dashboard.col_salarie"), rendu: (u) => `${u.prenom || ""} ${u.nom || ""}`.trim() },
    { cle: "statut", titre: t("accueil.dashboard.col_statut"), rendu: (u) => <BadgeStatut domaine="salarie" code={u.statut} /> },
    avecDate && { cle: "date_sortie", titre: t("accueil.dashboard.col_date_sortie"), rendu: (u) => <span className="chiffres">{formaterDate(u.date_sortie)}</span> },
  ].filter(Boolean);

  let attentions = [];
  let contenuAccueil = null;
  if (etat === "chargement") {
    contenuAccueil = (
      <section className="card" role="status" aria-live="polite" aria-busy="true">
        <p className="muted">{t("accueil.dashboard.chargement")}</p>
        <div className="skeleton" aria-hidden="true">
          <span className="skeleton-bar" /><span className="skeleton-bar w80" /><span className="skeleton-bar w60" />
        </div>
      </section>
    );
  } else if (etat === "indisponible") {
    contenuAccueil = (
      <section className="card" role="status" aria-live="polite">
        <p className="muted">{t("accueil.dashboard.indisponible")}</p>
        <div className="k-rangee">
          <Bouton onClick={chargerAccueil}>{t("accueil.dashboard.reessayer")}</Bouton>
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
    const validations = valeurs.confirmations?.en_attente ?? 0;
    const tickets = valeurs.tickets ?? 0;
    const besoins = cAccueil.besoins ?? valeurs.besoins ?? 0;
    const anomalies = cAccueil.anomalies ?? valeurs.anomalies ?? 0;
    const retard = cAccueil.retard ?? valeurs.retard ?? 0;
    const { enDepart, enDepartTotal, sortisRecents, sortisRecentsTotal, joursSortisRecents } = departs;
    const afficheSortis = avecDate && vueDeparts === "sortis";
    const sortants = afficheSortis ? sortisRecents : enDepart;
    const totalCourant = afficheSortis ? sortisRecentsTotal : enDepartTotal;
    const ordreDeparts = !avecDate
      ? t("accueil.dashboard.ordre_alpha")
      : afficheSortis
        ? t("accueil.dashboard.ordre_recent")
        : t("accueil.dashboard.ordre_proche");
    const noteTroncature = texteTroncatureDeparts(sortants.length, totalCourant, { ordre: ordreDeparts });
    const pctAffectes = pourcentageAnneau(nbAffectes, nbActifs);
    const pctStock = pourcentageAnneau(nbStock, nbActifs);
    const legendeDeparts = !avecDate
      ? t("accueil.dashboard.legende_departs_nom")
      : afficheSortis
        ? t("accueil.dashboard.legende_sortis", { jours: joursSortisRecents })
        : t("accueil.dashboard.legende_departs");

    attentions = cartesAttentionAccueil(user.role, {
      validations,
      tickets,
      besoins,
      retard,
      anomalies,
      enDepart: enDepartTotal,
      avis: valeurs.avis_a_valider,
      veilleJours: valeurs.veille_jours_sans_lecture,
    });
    const etatOk = texteToutEstAJour(user.role);

    const cartes = [
      {
        cle: "users", label: t("accueil.dashboard.carte_utilisateurs"), n: nbUsers, vers: "/utilisateurs",
        aide: nbEnDepart > 0 ? t("accueil.dashboard.dont_en_depart", { n: nbEnDepart }) : t("accueil.dashboard.aucun_depart"),
      },
      {
        cle: "actifs", label: t("accueil.dashboard.carte_actifs"), n: nbActifs, vers: "/materiel",
        aide: t("accueil.dashboard.en_stock_n", { n: nbStock }),
      },
      {
        cle: "affectes", label: t("accueil.dashboard.carte_affectes"), n: nbAffectes, vers: "/materiel?statut=affecte",
        aide: nbActifs > 0 ? t("accueil.dashboard.ratio_actifs", { part: nbAffectes, total: nbActifs }) : t("accueil.dashboard.aucun_actif"),
        anneau: pctAffectes !== null ? { pct: pctAffectes, ton: "brand" } : null,
      },
      {
        cle: "stock", label: t("accueil.dashboard.carte_stock"), n: nbStock, vers: "/materiel?statut=stock",
        aide: nbActifs > 0 ? t("accueil.dashboard.ratio_actifs", { part: nbStock, total: nbActifs }) : t("accueil.dashboard.aucun_actif"),
        anneau: pctStock !== null ? { pct: pctStock, ton: "accent" } : null,
      },
    ];
    contenuAccueil = (
      <>
        {attentions.length > 0 ? (
          <section aria-labelledby="titre-attention">
            <h2 id="titre-attention" className="k-section-accueil">{titreSectionAttention(user.role)}</h2>
            <ul className="k-attention" aria-labelledby="titre-attention">
              {attentions.map((a) => (
                <CarteAttention key={a.cle} valeur={a.valeur ?? a.n} libelle={a.label} aide={a.aide} action={a.action} vers={a.vers} ton={a.ton} />
              ))}
            </ul>
          </section>
        ) : (
          <section className="card k-etat-ok" aria-labelledby="titre-etat-ok">
            <IllustrationVide nom="ok" className="k-etat-ok-illu" />
            <div className="k-etat-ok-corps">
              <h2 id="titre-etat-ok" className="k-etat-ok-titre">{etatOk.titre}</h2>
              <p className="k-etat-ok-phrase">{etatOk.phrase}</p>
            </div>
          </section>
        )}

        <section aria-labelledby="titre-parc">
          <h2 id="titre-parc" className="k-section-accueil">{t("accueil.dashboard.etat_parc")}</h2>
          <ul className="k-chiffres k-chiffres-accueil" aria-labelledby="titre-parc">
            {cartes.map((c) => <CarteChiffre key={c.cle} valeur={c.n} libelle={c.label} aide={c.aide} vers={c.vers} anneau={c.anneau} />)}
          </ul>
        </section>

        <div className={detail ? "k-avec-panneau" : undefined}>
          <section className="card" aria-labelledby="titre-departs">
            <div className="k-entete-liste">
              <h2 id="titre-departs">{t("accueil.dashboard.departs_a_suivre")}</h2>
              <div className="k-rangee">
                {avecDate && (
                  <Segmente
                    libelle={t("accueil.dashboard.vue_departs")}
                    options={[
                      ["en_depart", t("accueil.dashboard.en_depart_total", { n: enDepartTotal })],
                      ["sortis", t("accueil.dashboard.sortis_recents_total", { n: sortisRecentsTotal })],
                    ]}
                    valeur={vueDeparts}
                    onChange={setVueDeparts}
                  />
                )}
                <Link className="lien-texte" to="/sorties">{t("accueil.dashboard.voir_toutes_sorties")}</Link>
              </div>
            </div>
            <div role="status" aria-live="polite">
              {noteTroncature && <p id="note-troncature-departs" className="muted">{noteTroncature}</p>}
            </div>
            <p className="muted">{t("accueil.dashboard.aide_ouvrir_ligne")}</p>
            <Tableau legende={legendeDeparts} colonnes={colonnesDeparts} lignes={sortants}
                     decritPar={noteTroncature ? "note-troncature-departs" : undefined}
                     vide={afficheSortis
                       ? t("accueil.dashboard.vide_sortis", { jours: joursSortisRecents })
                       : t("accueil.dashboard.vide_departs")}
                     onOuvrir={setDetail} />
          </section>
          {detail && (
            <PanneauDetail key={detail.id} titre={`${detail.prenom || ""} ${detail.nom || ""}`.trim()} onFermer={() => setDetail(null)}>
              <dl className="k-liste-def">
                <dt>{t("accueil.dashboard.col_statut")}</dt><dd><BadgeStatut domaine="salarie" code={detail.statut} /></dd>
                <dt>{t("accueil.dashboard.matricule")}</dt><dd className="k-id">{detail.matricule || "-"}</dd>
                {avecDate && <><dt>{t("accueil.dashboard.col_date_sortie")}</dt><dd className="chiffres">{formaterDate(detail.date_sortie)}</dd></>}
              </dl>
              <div className="k-rangee"><Link className="k-btn k-btn-principal" to={`/depart/${detail.id}`}>{t("accueil.dashboard.suivre_parcours_depart")}</Link></div>
            </PanneauDetail>
          )}
        </div>
      </>
    );
  }

  const phraseResume = phraseResumeAccueil(user.role, attentions, { etat });

  return (
    <div>
      <div className="k-entete-accueil">
        <div className="k-entete-accueil-ligne">
          <h1>{titreAccueil()}</h1>
          <span className="k-date-accueil">{formaterDateLongue()}</span>
        </div>
        {phraseResume && <p className="k-resume-accueil">{phraseResume}</p>}
      </div>
      <RecherchePaletteIntegree />
      {actionsFrequentes.length > 0 && (
        <ul className="k-puces" aria-label={t("accueil.actions_frequentes")}>
          {actionsFrequentes.map((a) => (
            <li key={a.cle}>
              <Link to={a.vers} className="k-puce">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
                  <path d="M12 5v14M5 12h14" />
                </svg>
                <span>{a.libelle}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      <Feedback err={err} />
      {backup?.alerte && (
        <div className="card" role="alert">
          <strong>{t("accueil.dashboard.sauvegarde_verifier")}</strong>{" "}
          {backup.configure ? (backup.dernier_echec ? t("accueil.dashboard.sauvegarde_echec") : t("accueil.dashboard.sauvegarde_age", { age: backup.age_heures })) : t("accueil.dashboard.sauvegarde_aucune")}{" "}
          <Link className="lien-texte" to="/stockage?vue=sauvegarde">{t("accueil.dashboard.voir_detail")}</Link>
        </div>
      )}
      {avertissementSauvegarde(backup) && (
        <div className="card" role="alert">
          <strong>{t("accueil.dashboard.sauvegarde_cle_en_clair")}</strong>{" "}
          <Link className="lien-texte" to="/stockage?vue=sauvegarde">{t("accueil.dashboard.voir_detail")}</Link>
        </div>
      )}
      {maj?.disponible && (
        <div className="card" role="status">
          <strong>{t("accueil.dashboard.maj_disponible", { version: maj.derniere_version })}</strong>
          {!maj.developpement && maj.version_actuelle && t("accueil.dashboard.maj_installee", { version: maj.version_actuelle })}.{" "}
          <Link to="/a-propos">{t("accueil.dashboard.maj_instructions")}</Link>
        </div>
      )}
      {contenuAccueil}
    </div>
  );
}
