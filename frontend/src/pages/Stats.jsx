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
import { useSearchParams } from "react-router-dom";
import { api, downloadFile } from "../api.js";
import { useAuth } from "../auth.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { ErrorState, Loading } from "../components/State.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import CarteChiffre from "../components/charte/CarteChiffre.jsx";
import Champ from "../components/charte/Champ.jsx";
import Segmente from "../components/charte/Segmente.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { compter, libelleCanalTicket, pluriel } from "../format.js";
import { barres, courbeTickets, heures, requeteStats } from "../pilotage.js";

const CRITICITES = [
  ["faible", "Faible"],
  ["moyenne", "Moyenne"],
  ["haute", "Haute"],
  ["critique", "Critique"],
];

const SOUS_CAT_LABELS = {
  phishing: "Phishing / hameçonnage",
  perte_vol_materiel: "Perte ou vol de matériel",
  malware: "Malware / rançongiciel",
  acces_non_autorise: "Accès non autorisé",
  fuite_donnees: "Fuite de données",
  autre: "Autre",
};

const VUES = [["parc", "Parc matériel"], ["tickets", "Tickets"]];

const VUES_EVOLUTION = [["graphique", "Graphique"], ["tableau", "Tableau"]];

// Barre horizontale proportionnelle au plus grand nombre : dessin seulement (le nombre est ecrit dans la cellule voisine).
// SVG et attributs de presentation : aucune regle de style en ligne (preparation du retrait de 'unsafe-inline').
function Barre({ part }) {
  return (
    <svg className="k-barre" aria-hidden="true" focusable="false">
      {part > 0 && <rect width={`${part}%`} height="100%" rx="3" />}
    </svg>
  );
}

// Courbe « créés et résolus par mois » (refonte Nuit, lot F) : cyan de la charte en trait plein à ronds pour les créés,
// orange en pointillé à carrés pour les résolus - jamais la couleur seule, les marqueurs et les traits diffèrent aussi.
// SVG tracé par attributs et classes CSS (aucun style en ligne, CSP stricte), la géométrie vient de courbeTickets
// (pilotage.js) ; le tableau, offert par la bascule, reste l'équivalent accessible complet des valeurs.
function CourbeEvolution({ evolution }) {
  const c = courbeTickets(evolution);
  if (!c) return null;
  return (
    <figure className="k-courbe-cadre">
      <svg className="k-courbe" viewBox={`0 0 ${c.largeur} ${c.hauteur}`} role="img"
           aria-labelledby="courbe-titre courbe-description" focusable="false">
        <title id="courbe-titre">Tickets créés et résolus par mois, de {c.periode.premier} à {c.periode.dernier}</title>
        <desc id="courbe-description">
          {`Trait plein à ronds : tickets créés (${compter(c.totaux.crees, "créé")}). Pointillé à carrés : tickets résolus (${compter(c.totaux.resolus, "résolu")}). Les valeurs exactes de chaque mois sont dans le tableau, bascule Tableau.`}
        </desc>
        {c.grille.map((g) => (
          <g key={g.valeur}>
            <line className="k-courbe-grille" x1={c.x0} x2={c.x1} y1={g.y} y2={g.y} />
            <text className="k-courbe-texte" x={g.xTexte} y={g.yTexte}>{g.valeur}</text>
          </g>
        ))}
        {c.mois.filter((m) => m.affiche).map((m) => (
          <text key={m.label} className="k-courbe-texte k-courbe-mois" x={m.x} y={m.y}>{m.label}</text>
        ))}
        {c.cheminR && <path className="k-courbe-resolus" d={c.cheminR} />}
        {c.cheminC && <path className="k-courbe-crees" d={c.cheminC} />}
        {c.points.map((p) => (
          <rect key={`${p.mois}-r`} className="k-courbe-carre" x={p.x - 4.5} y={p.yR - 4.5} width="9" height="9" rx="1.5" />
        ))}
        {c.points.map((p) => (
          <circle key={`${p.mois}-c`} className="k-courbe-rond" cx={p.x} cy={p.yC} r="4.5" />
        ))}
      </svg>
      <figcaption>
        <ul className="k-courbe-legende">
          <li>
            <svg aria-hidden="true" focusable="false" viewBox="0 0 30 14">
              <path className="k-courbe-crees" d="M2 7 H21" />
              <circle className="k-courbe-rond" cx="25" cy="7" r="4" />
            </svg>
            Créés (trait plein à ronds)
          </li>
          <li>
            <svg aria-hidden="true" focusable="false" viewBox="0 0 30 14">
              <path className="k-courbe-resolus" d="M2 7 H21" />
              <rect className="k-courbe-carre" x="21.5" y="3.5" width="7" height="7" rx="1.2" />
            </svg>
            Résolus (pointillé à carrés)
          </li>
        </ul>
      </figcaption>
    </figure>
  );
}

// Repartition : un tableau (libelle, nombre, barre), lisible sans la barre et par les lecteurs d'ecran.
function Repartition({ legende, items, libelle, valeur = "count", titreLibelle = "Libellé" }) {
  const colonnes = [
    { cle: "libelle", titre: titreLibelle },
    { cle: "nombre", titre: "Nombre", classe: "k-nombre" },
    { cle: "barre", titre: "Part du plus grand", classe: "k-col-barre", rendu: (l) => <Barre part={l.part} /> },
  ];
  return <Tableau legende={legende} legendeMasquee colonnes={colonnes} lignes={barres(items, valeur, libelle)} cleLigne={(l) => l.rang} empilable />;
}

function Exports({ formats, onExporter }) {
  const libelles = { csv: "Exporter CSV", xlsx: "Exporter Excel", pdf: "Exporter PDF" };
  return (
    <div className="k-rangee k-exports">
      {formats.map((f) => <Bouton key={f} onClick={() => onExporter(f)}>{libelles[f]}</Bouton>)}
    </div>
  );
}

function ChampsPeriode({ du, au, setDu, setAu }) {
  return (
    <>
      <Champ libelle="Période : du" type="date" value={du} max={au || undefined} onChange={(e) => setDu(e.target.value)} />
      <Champ libelle="au" type="date" value={au} min={du || undefined} onChange={(e) => setAu(e.target.value)} />
    </>
  );
}

function ChampEntite({ entites, valeur, onChange }) {
  return (
    <Champ libelle="Filiale / entité (sous-entités incluses)" element="select" value={valeur} onChange={(e) => onChange(e.target.value)}>
      <option value="">Toutes</option>
      {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
    </Champ>
  );
}

function StatsTickets({ entites }) {
  const [data, setData] = useState(null);
  const [err, setErr] = useState(null);
  const [natures, setNatures] = useState([]);
  const [entiteId, setEntiteId] = useState("");
  const [du, setDu] = useState("");
  const [au, setAu] = useState("");
  const [nature, setNature] = useState("");
  const [criticite, setCriticite] = useState("");
  const [vueEvolution, setVueEvolution] = useState("graphique");

  const query = (fmt) => requeteStats("/stats/tickets", fmt, { entite_id: entiteId, du, au, nature, criticite });

  useEffect(() => {
    api.get("/tickets/natures").then((r) => setNatures(Array.isArray(r) ? r : [])).catch(() => {});
  }, []);

  useEffect(() => {
    setErr(null);
    api.get(query("json")).then(setData).catch((e) => setErr(e.message));
  }, [entiteId, du, au, nature, criticite]);

  const dl = async (fmt) => {
    setErr(null);
    try { await downloadFile(query(fmt), `kikan-statistiques-tickets.${fmt}`); } catch (e) { setErr(e.message); }
  };

  const resetFilters = () => {
    setEntiteId(""); setDu(""); setAu(""); setNature(""); setCriticite("");
  };

  const filtres = (
    <section className="card" aria-labelledby="titre-filtres-stats-tickets">
      <h2 id="titre-filtres-stats-tickets">Filtres et exports</h2>
      <div className="k-filtres">
        <ChampEntite entites={entites} valeur={entiteId} onChange={setEntiteId} />
        <ChampsPeriode du={du} au={au} setDu={setDu} setAu={setAu} />
        <Champ libelle="Nature" element="select" value={nature} onChange={(e) => setNature(e.target.value)}>
          <option value="">Toutes</option>
          {natures.map((n) => <option key={n.code} value={n.code}>{n.libelle}</option>)}
        </Champ>
        <Champ libelle="Criticité" element="select" value={criticite} onChange={(e) => setCriticite(e.target.value)}>
          <option value="">Toutes</option>
          {CRITICITES.map(([val, lbl]) => <option key={val} value={val}>{lbl}</option>)}
        </Champ>
        {(entiteId || du || au || nature || criticite) && (
          <div className="k-filtre-case"><Bouton variante="discret" onClick={resetFilters}>Effacer les filtres</Bouton></div>
        )}
      </div>
      <Exports formats={["csv", "xlsx"]} onExporter={dl} />
      <p className="k-aide">
        Indicateurs agrégés strictement sans donnée nominative (réservé au rôle informatique). Le stock ouvert décrit l'instant présent.
      </p>
    </section>
  );

  if (!data) {
    return (
      <div>
        {filtres}
        {err ? <ErrorState message={err} onRetry={() => { setErr(null); api.get(query("json")).then(setData).catch((e) => setErr(e.message)); }} /> : <Loading />}
      </div>
    );
  }

  const { activite: a, reactivite: r, fiabilite_parc: f, securite: sec } = data;
  const stockCrit = CRITICITES.map(([k, lbl]) => ({ label: lbl, count: a.stock_ouvert.par_criticite[k] || 0 }));
  const stockAnc = [
    { label: "Moins de 24 h", count: a.stock_ouvert.par_anciennete.moins_24h || 0 },
    { label: "1 à 7 jours", count: a.stock_ouvert.par_anciennete["1_7j"] || 0 },
    { label: "Plus de 7 jours", count: a.stock_ouvert.par_anciennete.plus_7j || 0 },
  ];

  return (
    <div>
      <Feedback err={err} />
      {filtres}

      <ul className="k-chiffres" aria-label="Chiffres clés des tickets">
        <CarteChiffre valeur={a.crees} libelle="Tickets créés" />
        <CarteChiffre valeur={a.resolus} libelle="Tickets résolus" />
        <CarteChiffre valeur={a.stock_ouvert.total} libelle="Stock ouvert actuel" />
        <CarteChiffre valeur={heures(r.mttr_heures.mediane)} libelle="MTTR net médian" />
      </ul>

      <section className="card" aria-labelledby="titre-stats-activite">
        <h2 id="titre-stats-activite">1. Activité et backlog</h2>
        <p className="muted">
          Fermés : {a.fermes} - Annulés : {a.annules} - Stock ouvert : {a.stock_ouvert.total}
        </p>
        <div className="k-deux-colonnes">
          <div>
            <h3>Stock ouvert par criticité</h3>
            <Repartition legende="Stock ouvert par criticité" items={stockCrit} libelle={(i) => i.label} titreLibelle="Criticité" />
          </div>
          <div>
            <h3>Stock ouvert par ancienneté</h3>
            <Repartition legende="Stock ouvert par ancienneté" items={stockAnc} libelle={(i) => i.label} titreLibelle="Ancienneté" />
          </div>
        </div>
        {a.evolution_mensuelle.length > 0 && (
          <>
            <div className="k-entete-liste">
              <h3>Évolution mensuelle</h3>
              <Segmente libelle="Affichage de l'évolution mensuelle" options={VUES_EVOLUTION}
                        valeur={vueEvolution} onChange={setVueEvolution} />
            </div>
            {vueEvolution === "tableau" ? (
              <Tableau legende="Évolution mensuelle des tickets" legendeMasquee lignes={a.evolution_mensuelle} cleLigne={(m) => m.mois} empilable colonnes={[
                { cle: "mois", titre: "Mois" },
                { cle: "crees", titre: "Créés", classe: "k-nombre" },
                { cle: "resolus", titre: "Résolus", classe: "k-nombre" },
              ]} />
            ) : (
              <CourbeEvolution evolution={a.evolution_mensuelle} />
            )}
          </>
        )}
        {a.par_canal.length > 0 && (
          <>
            <h3>Répartition par canal</h3>
            <Repartition legende="Tickets par canal" items={a.par_canal} libelle={(i) => libelleCanalTicket(i.canal)} titreLibelle="Canal" />
          </>
        )}
      </section>

      <section className="card" aria-labelledby="titre-stats-reactivite">
        <h2 id="titre-stats-reactivite">2. Réactivité et qualité</h2>
        <ul className="k-chiffres k-chiffres-carte" aria-label="Réactivité et qualité">
          <CarteChiffre valeur={heures(r.mtta_heures.mediane)} libelle="MTTA médiane" aide={`Moyenne : ${heures(r.mtta_heures.moyenne)}`} />
          <CarteChiffre valeur={heures(r.mttr_heures.mediane)} libelle="MTTR net médian" aide={`Moyenne : ${heures(r.mttr_heures.moyenne)}`} />
          <CarteChiffre valeur={`${r.reouvertures.taux_pourcent}%`} libelle="Réouvertures"
                        aide={`${r.reouvertures.tickets_reouverts} sur ${compter(r.reouvertures.tickets_resolus, "ticket")} ${pluriel(r.reouvertures.tickets_resolus, "résolu")}`} />
        </ul>
      </section>

      <section className="card" aria-labelledby="titre-stats-fiabilite">
        <h2 id="titre-stats-fiabilite">3. Fiabilité du parc matériel</h2>
        <h3>Répartition par nature</h3>
        {f.par_nature.length === 0 ? <p className="muted">Aucun ticket sur la période.</p> : (
          <Repartition legende="Tickets par nature" items={f.par_nature} libelle={(i) => i.libelle} titreLibelle="Nature" />
        )}
        <h3>Modèles les plus touchés (pannes matériel)</h3>
        {f.top_materiels.length === 0 ? <p className="muted">Aucune panne matériel sur la période.</p> : (
          <Tableau legende="Modèles les plus touchés" legendeMasquee lignes={f.top_materiels.map((m, rang) => ({ ...m, rang }))} cleLigne={(m) => m.rang} empilable colonnes={[
            { cle: "type", titre: "Type" },
            { cle: "marque", titre: "Marque" },
            { cle: "modele", titre: "Modèle" },
            { cle: "incidents", titre: "Incidents", classe: "k-nombre" },
            { cle: "parc", titre: "Parc", classe: "k-nombre" },
            { cle: "taux_pourcent", titre: "Taux", classe: "k-nombre", rendu: (m) => (m.taux_pourcent !== null ? `${m.taux_pourcent}%` : "-") },
          ]} />
        )}
      </section>

      <section className="card" aria-labelledby="titre-stats-securite">
        <h2 id="titre-stats-securite">4. Pilotage sécurité</h2>
        <ul className="k-chiffres k-chiffres-carte" aria-label="Pilotage sécurité">
          <CarteChiffre valeur={sec.signales_total} libelle="Signalés" aide={`Demandeurs : ${sec.par_origine.demandeur} - informatique : ${sec.par_origine.informatique}`} />
          <CarteChiffre valeur={sec.escalades_incident} libelle="Escalades en incident" />
          <CarteChiffre valeur={`${sec.taux_sans_suite_pourcent}%`} libelle="Classés sans suite" aide={compter(sec.classes_sans_suite, "signalement")} />
          <CarteChiffre valeur={sec.violations_potentielles} libelle="Violations potentielles" />
        </ul>
        <p className="muted">
          Délai moyen de qualification : {heures(sec.qualification_moyenne_heures)} - Rétrogradations : {sec.retrogradations}
        </p>
        {sec.par_sous_categorie.length > 0 && (
          <>
            <h3>Répartition par sous-catégorie</h3>
            <Repartition legende="Signalements par sous-catégorie" items={sec.par_sous_categorie}
                         libelle={(i) => SOUS_CAT_LABELS[i.sous_categorie] || i.sous_categorie} titreLibelle="Sous-catégorie" />
          </>
        )}
      </section>
    </div>
  );
}

export default function Stats() {
  const { user } = useAuth();
  const isIt = user?.role === "informatique";
  const [searchParams, setSearchParams] = useSearchParams();
  const requestedTab = searchParams.get("tab") === "tickets" ? "tickets" : "parc";
  const tab = isIt ? requestedTab : "parc";

  const [s, setS] = useState(null);
  const [err, setErr] = useState(null);
  const [entites, setEntites] = useState([]);
  const [entiteId, setEntiteId] = useState("");
  const [du, setDu] = useState("");
  const [au, setAu] = useState("");

  const query = (fmt) => requeteStats("/stats", fmt, { entite_id: entiteId, du, au });
  useEffect(() => { api.get("/entites").then(setEntites).catch(() => {}); }, []);
  useEffect(() => {
    if (tab !== "parc") return;
    setErr(null);
    api.get(query("json")).then(setS).catch((e) => setErr(e.message));
  }, [entiteId, du, au, tab]);

  const dl = async (fmt) => {
    setErr(null);
    try { await downloadFile(query(fmt), `kikan-statistiques.${fmt}`); } catch (e) { setErr(e.message); }
  };

  const switchTab = (next) => {
    const p = new URLSearchParams(searchParams);
    if (next === "tickets") p.set("tab", "tickets");
    else p.delete("tab");
    setSearchParams(p, { replace: true });
  };

  const entete = (
    <>
      <div className="k-entete-page">
        <h1>{tab === "tickets" ? "Statistiques" : "Statistiques du parc"}</h1>
      </div>
      {isIt && <Segmente libelle="Statistiques affichées" options={VUES} valeur={tab} onChange={switchTab} className="k-vues" />}
    </>
  );

  if (tab === "tickets") {
    return (
      <div>
        {entete}
        <StatsTickets entites={entites} />
      </div>
    );
  }

  const filtres = (
    <section className="card" aria-labelledby="titre-filtres-stats">
      <h2 id="titre-filtres-stats">Filtres et exports</h2>
      <div className="k-filtres">
        <ChampEntite entites={entites} valeur={entiteId} onChange={setEntiteId} />
        <ChampsPeriode du={du} au={au} setDu={setDu} setAu={setAu} />
        {(du || au) && <div className="k-filtre-case"><Bouton variante="discret" onClick={() => { setDu(""); setAu(""); }}>Effacer la période</Bouton></div>}
      </div>
      <Exports formats={["csv", "xlsx", "pdf"]} onExporter={dl} />
      <p className="k-aide">
        Les répartitions décrivent le parc à ce jour ; la période porte sur les mouvements (remises, restitutions, achats)
        et sur la fenêtre des renouvellements (sans période : 12 mois à partir d'aujourd'hui).
      </p>
    </section>
  );

  if (!s) return (
    <div>{entete}{filtres}
      {err ? <ErrorState message={err} onRetry={() => { setErr(null); api.get(query("json")).then(setS).catch((e) => setErr(e.message)); }} /> : <Loading />}</div>
  );
  const ren = s.renouvellements;
  const mv = s.mouvements;

  return (
    <div>
      {entete}
      <Feedback err={err} />
      {filtres}
      <ul className="k-chiffres" aria-label="Chiffres clés du parc">
        <CarteChiffre valeur={s.actifs_total} libelle="Actifs au total" />
        <CarteChiffre valeur={`${s.taux_equipement.pourcentage}%`} libelle="Salariés actifs équipés" />
        <CarteChiffre valeur={s.age_moyen_annees ?? "-"} libelle="Âge moyen du parc (ans)" />
        <CarteChiffre valeur={ren.count} libelle={`Renouvellements du ${ren.du} au ${ren.au}`} />
      </ul>

      {mv && (
        <section className="card" aria-labelledby="titre-stats-mouvements">
          <h2 id="titre-stats-mouvements">Mouvements de la période</h2>
          <p>{compter(mv.remis, "matériel")} remis - {mv.restitues} {pluriel(mv.restitues, "restitué")} - {mv.achetes} {pluriel(mv.achetes, "acheté")}</p>
          {mv.par_mois.length > 0 && (
            <Tableau legende="Mouvements par mois" legendeMasquee lignes={mv.par_mois} cleLigne={(m) => m.mois} empilable colonnes={[
              { cle: "mois", titre: "Mois" },
              { cle: "remis", titre: "Remis", classe: "k-nombre" },
              { cle: "restitues", titre: "Restitués", classe: "k-nombre" },
              { cle: "achetes", titre: "Achetés", classe: "k-nombre" },
            ]} />
          )}
        </section>
      )}

      <section className="card" aria-labelledby="titre-stats-modeles">
        <h2 id="titre-stats-modeles">Modèles les plus distribués</h2>
        {s.top_modeles.length === 0 ? <p className="muted">Aucun actif affecté.</p> :
          <Repartition legende="Détail des modèles les plus distribués" items={s.top_modeles} libelle={(i) => `${i.type} ${i.marque} ${i.modele}`} titreLibelle="Modèle" />}
      </section>

      <section className="card" aria-labelledby="titre-stats-entites">
        <h2 id="titre-stats-entites">Répartition par entité</h2>
        {s.par_entite.length === 0 ? <p className="muted">-</p> :
          <Repartition legende="Actifs par entité" items={s.par_entite} libelle={(i) => i.entite} titreLibelle="Entité" />}
      </section>

      {/* Role lecture : le serveur applique le seuil de 5 detenteurs (ou masque la repartition) ; l'ecran affiche ce qu'il recoit. */}
      <section className="card" aria-labelledby="titre-stats-services">
        <h2 id="titre-stats-services">Répartition par service</h2>
        {s.par_service_masque ? <p className="muted">{s.par_service_masque}.</p> : s.par_service.length === 0 ? <p className="muted">-</p> :
          <Repartition legende="Actifs par service" items={s.par_service} libelle={(i) => i.service} titreLibelle="Service" />}
      </section>

      <section className="card" aria-labelledby="titre-stats-renouvellements">
        <h2 id="titre-stats-renouvellements">Renouvellements du {ren.du} au {ren.au}</h2>
        {ren.count === 0 ? <p className="muted">Aucun.</p> : (
          <Tableau legende="Renouvellements de la période" legendeMasquee lignes={ren.items} empilable colonnes={[
            { cle: "identifiant_interne", titre: "Id interne", rendu: (r) => (r.identifiant_interne ? <span className="k-id">{r.identifiant_interne}</span> : "-") },
            { cle: "type", titre: "Type" },
            { cle: "marque", titre: "Marque" },
            { cle: "modele", titre: "Modèle" },
            { cle: "echeance", titre: "Échéance" },
          ]} />
        )}
      </section>
    </div>
  );
}
