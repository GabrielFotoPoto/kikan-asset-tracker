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
import Pagination from "../components/Pagination.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { ErrorState, Loading } from "../components/State.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import CarteChiffre from "../components/charte/CarteChiffre.jsx";
import Champ from "../components/charte/Champ.jsx";
import Segmente from "../components/charte/Segmente.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { t, tn } from "../i18n.js";
import { barres, courbeTickets, heures, requeteStats } from "../pilotage.js";
import { paginer } from "../tableau.js";
import { useTableau } from "../useTableau.js";

const CRITICITES_CODES = ["faible", "moyenne", "haute", "critique"];
const SOUS_CAT_CODES = new Set(["phishing", "perte_vol_materiel", "malware", "acces_non_autorise", "fuite_donnees", "autre"]);
const CANAUX_CODES = new Set(["portail", "it", "api", "email"]);

const libelleSousCat = (code) => (SOUS_CAT_CODES.has(code) ? t(`accueil.stats.sous_cat.${code}`) : code);
const libelleCanal = (code) => (CANAUX_CODES.has(code) ? t(`accueil.stats.canal.${code}`) : code);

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
        <title id="courbe-titre">{t("accueil.stats.courbe_titre", { premier: c.periode.premier, dernier: c.periode.dernier })}</title>
        <desc id="courbe-description">
          {t("accueil.stats.courbe_desc", {
            crees: tn("accueil.stats.courbe_crees", c.totaux.crees),
            resolus: tn("accueil.stats.courbe_resolus", c.totaux.resolus),
          })}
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
            {t("accueil.stats.courbe_legende_crees")}
          </li>
          <li>
            <svg aria-hidden="true" focusable="false" viewBox="0 0 30 14">
              <path className="k-courbe-resolus" d="M2 7 H21" />
              <rect className="k-courbe-carre" x="21.5" y="3.5" width="7" height="7" rx="1.2" />
            </svg>
            {t("accueil.stats.courbe_legende_resolus")}
          </li>
        </ul>
      </figcaption>
    </figure>
  );
}

// Repartition : un tableau (libelle, nombre, barre), lisible sans la barre et par les lecteurs d'ecran.
function Repartition({ legende, items, libelle, valeur = "count", titreLibelle = t("accueil.stats.col_libelle") }) {
  const colonnes = [
    { cle: "libelle", titre: titreLibelle },
    { cle: "nombre", titre: t("accueil.stats.col_nombre"), classe: "k-nombre" },
    { cle: "barre", titre: t("accueil.stats.col_part"), classe: "k-col-barre", rendu: (l) => <Barre part={l.part} /> },
  ];
  return <Tableau legende={legende} legendeMasquee colonnes={colonnes} lignes={barres(items, valeur, libelle)} cleLigne={(l) => l.rang} empilable />;
}

function Exports({ formats, onExporter }) {
  const libelles = {
    csv: t("accueil.rapports.exporter_csv"),
    xlsx: t("accueil.rapports.exporter_xlsx"),
    pdf: t("accueil.rapports.exporter_pdf"),
  };
  return (
    <div className="k-rangee k-exports">
      {formats.map((f) => <Bouton key={f} onClick={() => onExporter(f)}>{libelles[f]}</Bouton>)}
    </div>
  );
}

function ChampsPeriode({ du, au, setDu, setAu }) {
  return (
    <>
      <Champ libelle={t("accueil.stats.periode_du")} type="date" value={du} max={au || undefined} onChange={(e) => setDu(e.target.value)} />
      <Champ libelle={t("accueil.stats.periode_au")} type="date" value={au} min={du || undefined} onChange={(e) => setAu(e.target.value)} />
    </>
  );
}

function ChampEntite({ entites, valeur, onChange }) {
  return (
    <Champ libelle={t("accueil.previsions.filtre_entite")} element="select" value={valeur} onChange={(e) => onChange(e.target.value)}>
      <option value="">{t("accueil.previsions.toutes")}</option>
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

  const criticites = CRITICITES_CODES.map((code) => [code, t(`accueil.stats.criticite.${code}`)]);
  const vuesEvolution = [["graphique", t("accueil.stats.vue_graphique")], ["tableau", t("accueil.stats.vue_tableau")]];

  const filtres = (
    <section className="card" aria-labelledby="titre-filtres-stats-tickets">
      <h2 id="titre-filtres-stats-tickets">{t("accueil.stats.filtres_exports")}</h2>
      <div className="k-filtres">
        <ChampEntite entites={entites} valeur={entiteId} onChange={setEntiteId} />
        <ChampsPeriode du={du} au={au} setDu={setDu} setAu={setAu} />
        <Champ libelle={t("accueil.stats.nature")} element="select" value={nature} onChange={(e) => setNature(e.target.value)}>
          <option value="">{t("accueil.previsions.toutes")}</option>
          {natures.map((n) => <option key={n.code} value={n.code}>{n.libelle}</option>)}
        </Champ>
        <Champ libelle={t("accueil.stats.criticite")} element="select" value={criticite} onChange={(e) => setCriticite(e.target.value)}>
          <option value="">{t("accueil.previsions.toutes")}</option>
          {criticites.map(([val, lbl]) => <option key={val} value={val}>{lbl}</option>)}
        </Champ>
        {(entiteId || du || au || nature || criticite) && (
          <div className="k-filtre-case"><Bouton variante="discret" onClick={resetFilters}>{t("accueil.stats.effacer_filtres")}</Bouton></div>
        )}
      </div>
      <Exports formats={["csv", "xlsx"]} onExporter={dl} />
      <p className="k-aide">{t("accueil.stats.aide_tickets")}</p>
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
  const stockCrit = criticites.map(([k, lbl]) => ({ label: lbl, count: a.stock_ouvert.par_criticite[k] || 0 }));
  const stockAnc = [
    { label: t("accueil.stats.anciennete_moins_24h"), count: a.stock_ouvert.par_anciennete.moins_24h || 0 },
    { label: t("accueil.stats.anciennete_1_7j"), count: a.stock_ouvert.par_anciennete["1_7j"] || 0 },
    { label: t("accueil.stats.anciennete_plus_7j"), count: a.stock_ouvert.par_anciennete.plus_7j || 0 },
  ];

  return (
    <div>
      <Feedback err={err} />
      {filtres}

      <ul className="k-chiffres" aria-label={t("accueil.stats.chiffres_tickets")}>
        <CarteChiffre valeur={a.crees} libelle={t("accueil.stats.tickets_crees")} />
        <CarteChiffre valeur={a.resolus} libelle={t("accueil.stats.tickets_resolus")} />
        <CarteChiffre valeur={a.stock_ouvert.total} libelle={t("accueil.stats.stock_ouvert_actuel")} />
        <CarteChiffre valeur={heures(r.mttr_heures.mediane)} libelle={t("accueil.stats.mttr_median")} />
      </ul>

      <section className="card" aria-labelledby="titre-stats-activite">
        <h2 id="titre-stats-activite">{t("accueil.stats.sec_activite")}</h2>
        <p className="muted">
          {t("accueil.stats.resume_activite", { fermes: a.fermes, annules: a.annules, ouvert: a.stock_ouvert.total })}
        </p>
        <div className="k-deux-colonnes">
          <div>
            <h3>{t("accueil.stats.stock_par_criticite")}</h3>
            <Repartition legende={t("accueil.stats.stock_par_criticite")} items={stockCrit} libelle={(i) => i.label} titreLibelle={t("accueil.stats.criticite")} />
          </div>
          <div>
            <h3>{t("accueil.stats.stock_par_anciennete")}</h3>
            <Repartition legende={t("accueil.stats.stock_par_anciennete")} items={stockAnc} libelle={(i) => i.label} titreLibelle={t("accueil.stats.col_anciennete")} />
          </div>
        </div>
        {a.evolution_mensuelle.length > 0 && (
          <>
            <div className="k-entete-liste">
              <h3>{t("accueil.stats.evolution_mensuelle")}</h3>
              <Segmente libelle={t("accueil.stats.affichage_evolution")} options={vuesEvolution}
                        valeur={vueEvolution} onChange={setVueEvolution} />
            </div>
            {vueEvolution === "tableau" ? (
              <Tableau legende={t("accueil.stats.legende_evolution")} legendeMasquee lignes={a.evolution_mensuelle} cleLigne={(m) => m.mois} empilable colonnes={[
                { cle: "mois", titre: t("accueil.previsions.col_mois") },
                { cle: "crees", titre: t("accueil.stats.col_crees"), classe: "k-nombre" },
                { cle: "resolus", titre: t("accueil.stats.col_resolus"), classe: "k-nombre" },
              ]} />
            ) : (
              <CourbeEvolution evolution={a.evolution_mensuelle} />
            )}
          </>
        )}
        {a.par_canal.length > 0 && (
          <>
            <h3>{t("accueil.stats.repartition_canal")}</h3>
            <Repartition legende={t("accueil.stats.legende_canal")} items={a.par_canal} libelle={(i) => libelleCanal(i.canal)} titreLibelle={t("accueil.stats.col_canal")} />
          </>
        )}
      </section>

      <section className="card" aria-labelledby="titre-stats-reactivite">
        <h2 id="titre-stats-reactivite">{t("accueil.stats.sec_reactivite")}</h2>
        <ul className="k-chiffres k-chiffres-carte" aria-label={t("accueil.stats.aria_reactivite")}>
          <CarteChiffre valeur={heures(r.mtta_heures.mediane)} libelle={t("accueil.stats.mtta_mediane")} aide={t("accueil.stats.moyenne", { valeur: heures(r.mtta_heures.moyenne) })} />
          <CarteChiffre valeur={heures(r.mttr_heures.mediane)} libelle={t("accueil.stats.mttr_median")} aide={t("accueil.stats.moyenne", { valeur: heures(r.mttr_heures.moyenne) })} />
          <CarteChiffre valeur={`${r.reouvertures.taux_pourcent}%`} libelle={t("accueil.stats.reouvertures")}
                        aide={tn("accueil.stats.reouvertures_aide", r.reouvertures.tickets_resolus, { reouverts: r.reouvertures.tickets_reouverts })} />
        </ul>
      </section>

      <section className="card" aria-labelledby="titre-stats-fiabilite">
        <h2 id="titre-stats-fiabilite">{t("accueil.stats.sec_fiabilite")}</h2>
        <h3>{t("accueil.stats.repartition_nature")}</h3>
        {f.par_nature.length === 0 ? <p className="muted">{t("accueil.stats.aucun_ticket_periode")}</p> : (
          <Repartition legende={t("accueil.stats.legende_nature")} items={f.par_nature} libelle={(i) => i.libelle} titreLibelle={t("accueil.stats.nature")} />
        )}
        <h3>{t("accueil.stats.top_modeles_pannes")}</h3>
        {f.top_materiels.length === 0 ? <p className="muted">{t("accueil.stats.aucune_panne_periode")}</p> : (
          <Tableau legende={t("accueil.stats.legende_top_modeles")} legendeMasquee lignes={f.top_materiels.map((m, rang) => ({ ...m, rang }))} cleLigne={(m) => m.rang} empilable colonnes={[
            { cle: "type", titre: t("accueil.previsions.col_type") },
            { cle: "marque", titre: t("accueil.previsions.col_marque") },
            { cle: "modele", titre: t("accueil.previsions.col_modele") },
            { cle: "incidents", titre: t("accueil.stats.col_incidents"), classe: "k-nombre" },
            { cle: "parc", titre: t("accueil.stats.col_parc"), classe: "k-nombre" },
            { cle: "taux_pourcent", titre: t("accueil.stats.col_taux"), classe: "k-nombre", rendu: (m) => (m.taux_pourcent !== null ? `${m.taux_pourcent}%` : "-") },
          ]} />
        )}
      </section>

      <section className="card" aria-labelledby="titre-stats-securite">
        <h2 id="titre-stats-securite">{t("accueil.stats.sec_securite")}</h2>
        <ul className="k-chiffres k-chiffres-carte" aria-label={t("accueil.stats.aria_securite")}>
          <CarteChiffre valeur={sec.signales_total} libelle={t("accueil.stats.signales")} aide={t("accueil.stats.signales_origine", { demandeur: sec.par_origine.demandeur, informatique: sec.par_origine.informatique })} />
          <CarteChiffre valeur={sec.escalades_incident} libelle={t("accueil.stats.escalades_incident")} />
          <CarteChiffre valeur={`${sec.taux_sans_suite_pourcent}%`} libelle={t("accueil.stats.classes_sans_suite")} aide={tn("accueil.stats.signalements", sec.classes_sans_suite)} />
          <CarteChiffre valeur={sec.violations_potentielles} libelle={t("accueil.stats.violations_potentielles")} />
        </ul>
        <p className="muted">
          {t("accueil.stats.qualification_retro", { delai: heures(sec.qualification_moyenne_heures), retro: sec.retrogradations })}
        </p>
        {sec.par_sous_categorie.length > 0 && (
          <>
            <h3>{t("accueil.stats.repartition_sous_cat")}</h3>
            <Repartition legende={t("accueil.stats.legende_sous_cat")} items={sec.par_sous_categorie}
                         libelle={(i) => libelleSousCat(i.sous_categorie)} titreLibelle={t("accueil.stats.col_sous_cat")} />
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
  const { taille, page, changerTaille, changerPage } = useTableau(searchParams, setSearchParams, []);
  // Tout changement de filtre ramene la liste des renouvellements a la premiere page.
  const filtrer = (poser) => (valeur) => { poser(valeur); changerPage(1); };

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

  const vues = [["parc", t("accueil.stats.vue_parc")], ["tickets", t("accueil.stats.vue_tickets")]];
  const fenetreDefaut = s && s.reglages ? s.reglages.fenetre_defaut_mois : 12;
  const entete = (
    <>
      <div className="k-entete-page">
        <h1>{tab === "tickets" ? t("accueil.stats.titre_tickets") : t("accueil.stats.titre_parc")}</h1>
      </div>
      {isIt && <Segmente libelle={t("accueil.stats.vue_libelle")} options={vues} valeur={tab} onChange={switchTab} className="k-vues" />}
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
      <h2 id="titre-filtres-stats">{t("accueil.stats.filtres_exports")}</h2>
      <div className="k-filtres">
        <ChampEntite entites={entites} valeur={entiteId} onChange={filtrer(setEntiteId)} />
        <ChampsPeriode du={du} au={au} setDu={filtrer(setDu)} setAu={filtrer(setAu)} />
        {(du || au) && <div className="k-filtre-case"><Bouton variante="discret" onClick={() => { setDu(""); setAu(""); changerPage(1); }}>{t("accueil.stats.effacer_periode")}</Bouton></div>}
      </div>
      <Exports formats={["csv", "xlsx", "pdf"]} onExporter={dl} />
      <p className="k-aide">{t("accueil.stats.aide_parc", { mois: fenetreDefaut })}</p>
    </section>
  );

  if (!s) return (
    <div>{entete}{filtres}
      {err ? <ErrorState message={err} onRetry={() => { setErr(null); api.get(query("json")).then(setS).catch((e) => setErr(e.message)); }} /> : <Loading />}</div>
  );
  const ren = s.renouvellements;
  const pag = paginer(ren.items, page, taille);
  const mv = s.mouvements;

  return (
    <div>
      {entete}
      <Feedback err={err} />
      {filtres}
      <ul className="k-chiffres" aria-label={t("accueil.stats.chiffres_parc")}>
        <CarteChiffre valeur={s.actifs_total} libelle={t("accueil.stats.actifs_total")} />
        <CarteChiffre valeur={`${s.taux_equipement.pourcentage}%`} libelle={t("accueil.stats.salaries_equipes")} />
        <CarteChiffre valeur={s.age_moyen_annees ?? "-"} libelle={t("accueil.stats.age_moyen")} />
        <CarteChiffre valeur={ren.count} libelle={t("accueil.stats.renouvellements_du_au", { du: ren.du, au: ren.au })} />
      </ul>

      {mv && (
        <section className="card" aria-labelledby="titre-stats-mouvements">
          <h2 id="titre-stats-mouvements">{t("accueil.stats.mouvements_periode")}</h2>
          <p>{tn("accueil.stats.mv_remis", mv.remis)} - {tn("accueil.stats.mv_restitues", mv.restitues)} - {tn("accueil.stats.mv_achetes", mv.achetes)}</p>
          {mv.par_mois.length > 0 && (
            <Tableau legende={t("accueil.stats.legende_mouvements")} legendeMasquee lignes={mv.par_mois} cleLigne={(m) => m.mois} empilable colonnes={[
              { cle: "mois", titre: t("accueil.previsions.col_mois") },
              { cle: "remis", titre: t("accueil.stats.col_remis"), classe: "k-nombre" },
              { cle: "restitues", titre: t("accueil.stats.col_restitues"), classe: "k-nombre" },
              { cle: "achetes", titre: t("accueil.stats.col_achetes"), classe: "k-nombre" },
            ]} />
          )}
        </section>
      )}

      <section className="card" aria-labelledby="titre-stats-modeles">
        <h2 id="titre-stats-modeles">{t("accueil.stats.top_modeles_distribues")}</h2>
        {s.top_modeles.length === 0 ? <p className="muted">{t("accueil.stats.aucun_actif_affecte")}</p> :
          <Repartition legende={t("accueil.stats.legende_modeles_distribues")} items={s.top_modeles} libelle={(i) => `${i.type} ${i.marque} ${i.modele}`} titreLibelle={t("accueil.previsions.col_modele")} />}
      </section>

      <section className="card" aria-labelledby="titre-stats-entites">
        <h2 id="titre-stats-entites">{t("accueil.stats.repartition_entite")}</h2>
        {s.par_entite.length === 0 ? <p className="muted">-</p> :
          <Repartition legende={t("accueil.stats.legende_entite")} items={s.par_entite} libelle={(i) => i.entite} titreLibelle={t("accueil.previsions.col_entite")} />}
      </section>

      {/* Role lecture : le serveur applique le seuil de 5 detenteurs (ou masque la repartition) ; l'ecran affiche ce qu'il recoit. */}
      <section className="card" aria-labelledby="titre-stats-services">
        <h2 id="titre-stats-services">{t("accueil.stats.repartition_service")}</h2>
        {s.par_service_masque ? <p className="muted">{s.par_service_masque}.</p> : s.par_service.length === 0 ? <p className="muted">-</p> :
          <Repartition legende={t("accueil.stats.legende_service")} items={s.par_service} libelle={(i) => i.service} titreLibelle={t("accueil.rapports.col_service")} />}
      </section>

      <section className="card" aria-labelledby="titre-stats-renouvellements">
        <h2 id="titre-stats-renouvellements">{t("accueil.stats.renouvellements_du_au", { du: ren.du, au: ren.au })}</h2>
        {ren.count === 0 ? <p className="muted">{t("accueil.stats.aucun")}</p> : (
          <>
          <Tableau legende={t("accueil.stats.legende_renouvellements")} legendeMasquee lignes={pag.tranche} empilable colonnes={[
            { cle: "identifiant_interne", titre: t("accueil.previsions.col_id_interne"), rendu: (r) => (r.identifiant_interne ? <span className="k-id">{r.identifiant_interne}</span> : "-") },
            { cle: "type", titre: t("accueil.previsions.col_type") },
            { cle: "marque", titre: t("accueil.previsions.col_marque") },
            { cle: "modele", titre: t("accueil.previsions.col_modele") },
            { cle: "echeance", titre: t("accueil.previsions.col_echeance") },
          ]} />
          <Pagination pag={pag} taille={taille} objet={t("materiel.pagination.materiel.one")}
                      objetPluriel={t("materiel.pagination.materiel.other")} onTaille={changerTaille} onPage={changerPage} />
          </>
        )}
      </section>
    </div>
  );
}
