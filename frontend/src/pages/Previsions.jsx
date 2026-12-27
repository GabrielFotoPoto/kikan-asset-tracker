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
import Tableau from "../components/charte/Tableau.jsx";
import { formaterDate, formaterMontant } from "../format.js";
import { t, tn } from "../i18n.js";
import { largeurBarre } from "../parc.js";
import { paginer } from "../tableau.js";
import { useTableau } from "../useTableau.js";

const montant = (v) => <span className="chiffres">{formaterMontant(v)}</span>;

function Repartition({ id, titre, legende, items, cle, label }) {
  const colonnes = [
    { cle, titre: label },
    { cle: "nombre", titre: t("accueil.previsions.col_materiels"), classe: "k-nombre", rendu: (i) => <span className="chiffres">{i.nombre}</span> },
    { cle: "montant", titre: t("accueil.previsions.budget_estime"), classe: "k-nombre", rendu: (i) => montant(i.montant) },
    { cle: "sans_estimation", titre: t("accueil.previsions.col_sans_estimation"), classe: "k-nombre", rendu: (i) => i.sans_estimation || "-" },
  ];
  return (
    <section className="card" aria-labelledby={id}>
      <h2 id={id}>{titre}</h2>
      <Tableau legende={legende} legendeMasquee colonnes={colonnes} lignes={items} cleLigne={(i) => i[cle]} vide={t("accueil.previsions.aucune_echeance")} empilable />
    </section>
  );
}

// Barre horizontale proportionnelle au budget du mois : dessin seulement (le montant est ecrit dans la cellule voisine).
// SVG et attributs de presentation : aucune regle de style en ligne (preparation du retrait de 'unsafe-inline').
function Barre({ pourcentage }) {
  return (
    <svg className="k-barre" aria-hidden="true" focusable="false">
      {pourcentage > 0 && <rect width={`${pourcentage}%`} height="100%" rx="3" />}
    </svg>
  );
}

export default function Previsions() {
  const { user } = useAuth();
  const [p, setP] = useState(null);
  const [err, setErr] = useState(null);
  const [entites, setEntites] = useState([]);
  const [entiteId, setEntiteId] = useState("");
  const [du, setDu] = useState("");
  const [au, setAu] = useState("");
  const [params, setParams] = useSearchParams();
  const { taille, page, changerTaille, changerPage } = useTableau(params, setParams, []);
  // Tout changement de filtre ramene le detail a la premiere page.
  const filtrer = (poser) => (valeur) => { poser(valeur); changerPage(1); };

  const query = (fmt) => {
    const q = new URLSearchParams({ format: fmt });
    if (entiteId) q.set("entite_id", entiteId);
    if (du) q.set("du", du);
    if (au) q.set("au", au);
    return `/previsions?${q}`;
  };
  const charger = () => { setErr(null); api.get(query("json")).then(setP).catch((e) => setErr(e.message)); };
  useEffect(() => { api.get("/entites").then(setEntites).catch(() => {}); }, []);
  useEffect(charger, [entiteId, du, au]);

  const dl = async (fmt) => {
    setErr(null);
    try { await downloadFile(query(fmt), `kikan-previsions.${fmt}`); } catch (e) { setErr(e.message); }
  };
  const fenetreDefaut = p && p.reglages ? p.reglages.fenetre_defaut_mois : 12;
  const maxPrevisions = p && p.reglages ? p.reglages.previsions_max_mois : 60;

  const filtres = (
    <section className="card k-pile" aria-label={t("accueil.previsions.periode_exports")}>
      <div className="k-filtres">
        <Champ libelle={t("accueil.previsions.filtre_entite")} element="select" value={entiteId} onChange={(e) => filtrer(setEntiteId)(e.target.value)}>
          <option value="">{t("accueil.previsions.toutes")}</option>
          {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
        </Champ>
        <Champ libelle={t("accueil.previsions.echeances_du")} type="date" value={du} max={au || undefined} onChange={(e) => filtrer(setDu)(e.target.value)} />
        <Champ libelle={t("accueil.previsions.jusqu_au")} type="date" value={au} min={du || undefined} onChange={(e) => filtrer(setAu)(e.target.value)} />
        {(du || au) && <div className="k-filtre-case"><Bouton variante="discret" onClick={() => { setDu(""); setAu(""); changerPage(1); }}>{t("accueil.previsions.revenir_12_mois", { mois: fenetreDefaut })}</Bouton></div>}
      </div>
      <div className="k-rangee" role="group" aria-labelledby="libelle-exporter">
        <span className="k-libelle" id="libelle-exporter">{t("accueil.previsions.exporter")}</span>
        <Bouton petit onClick={() => dl("csv")}>CSV</Bouton>
        <Bouton petit onClick={() => dl("xlsx")}>Excel</Bouton>
        <Bouton petit onClick={() => dl("pdf")}>PDF</Bouton>
      </div>
      <p className="muted">{t("accueil.previsions.aide_budget", { mois: fenetreDefaut })}</p>
      <p className="muted">{t("accueil.previsions.aide_max", { max: maxPrevisions })}</p>
    </section>
  );

  if (!p) return (
    <div><h1>{t("accueil.previsions.titre")}</h1>{filtres}
      {err ? <ErrorState message={err} onRetry={charger} /> : <Loading />}</div>
  );
  const tot = p.total;
  const pag = paginer(p.items, page, taille);
  const maxMois = Math.max(1, ...p.par_mois.map((m) => m.montant));
  const colonnesMois = [
    { cle: "mois", titre: t("accueil.previsions.col_mois") },
    { cle: "nombre", titre: t("accueil.previsions.col_materiels"), classe: "k-nombre", rendu: (m) => <span className="chiffres">{m.nombre}</span> },
    {
      cle: "montant", titre: t("accueil.previsions.budget_estime"), classe: "k-nombre", rendu: (m) => (
        <>{montant(m.montant)}{m.sans_estimation > 0 && <span className="muted">{t("accueil.previsions.plus_sans_cout", { n: m.sans_estimation })}</span>}</>
      ),
    },
    { cle: "barre", titre: t("accueil.previsions.col_part_mois"), classe: "k-col-barre", rendu: (m) => <Barre pourcentage={largeurBarre(m.montant, maxMois)} /> },
  ];
  const colonnesDetail = [
    { cle: "echeance", titre: t("accueil.previsions.col_echeance"), rendu: (i) => <span className="chiffres">{formaterDate(i.echeance)}</span> },
    { cle: "entite", titre: t("accueil.previsions.col_entite") },
    { cle: "identifiant_interne", titre: t("accueil.previsions.col_id_interne"), rendu: (i) => (i.identifiant_interne ? <span className="k-id">{i.identifiant_interne}</span> : "-") },
    { cle: "type", titre: t("accueil.previsions.col_type") },
    { cle: "marque", titre: t("accueil.previsions.col_marque") },
    { cle: "modele", titre: t("accueil.previsions.col_modele") },
    {
      cle: "cout", titre: t("accueil.previsions.col_cout_estime"), classe: "k-nombre", rendu: (i) => (
        <>{i.cout === null ? <span className="muted">{t("accueil.previsions.non_renseigne")}</span> : montant(i.cout)}
          {i.source_cout === "modele" && <span className="muted">{t("accueil.previsions.source_modele")}</span>}</>
      ),
    },
  ];

  return (
    <div>
      <h1>{t("accueil.previsions.titre")}</h1>
      <Feedback err={err} />
      {filtres}
      <ul className="k-chiffres k-chiffres-montants" aria-label={t("accueil.previsions.chiffres_cles")}>
        <CarteChiffre valeur={formaterMontant(tot.montant)} libelle={t("accueil.previsions.budget_estime")} aide={t("accueil.previsions.du_au", { du: formaterDate(p.periode.du), au: formaterDate(p.periode.au) })} />
        <CarteChiffre valeur={tot.nombre} libelle={t("accueil.previsions.materiels_renouveler")} />
        <CarteChiffre valeur={tot.sans_estimation} libelle={t("accueil.previsions.sans_estimation_cout")} />
        <CarteChiffre valeur={p.en_retard.nombre} libelle={t("accueil.previsions.echeances_depassees")} aide={formaterMontant(p.en_retard.montant)} />
      </ul>
      {(tot.sans_estimation > 0 || p.couts_renseignes === 0) && (
        <div className="card" role="status">
          {p.couts_renseignes === 0 ? t("accueil.previsions.aucun_cout") : tn("accueil.previsions.sans_cout_hors_budget", tot.sans_estimation)}{" "}
          {user.role === "informatique" ? t("accueil.previsions.renseigner_it") : t("accueil.previsions.renseigner_autre")}
        </div>
      )}

      <section className="card" aria-labelledby="titre-par-mois">
        <h2 id="titre-par-mois">{t("accueil.previsions.par_mois")}</h2>
        <Tableau legende={t("accueil.previsions.legende_par_mois")} legendeMasquee colonnes={colonnesMois} lignes={p.par_mois} cleLigne={(m) => m.mois} vide={t("accueil.previsions.aucune_echeance")} empilable />
      </section>

      <Repartition id="titre-par-annee" titre={t("accueil.previsions.par_annee")} legende={t("accueil.previsions.legende_par_annee")} items={p.par_annee} cle="annee" label={t("accueil.previsions.col_annee")} />
      <Repartition id="titre-par-type" titre={t("accueil.previsions.par_type")} legende={t("accueil.previsions.legende_par_type")} items={p.par_type} cle="type" label={t("accueil.previsions.col_type")} />
      <Repartition id="titre-par-entite" titre={t("accueil.previsions.par_entite")} legende={t("accueil.previsions.legende_par_entite")} items={p.par_entite} cle="entite" label={t("accueil.previsions.col_entite")} />

      <section className="card" aria-labelledby="titre-detail-previsions">
        <h2 id="titre-detail-previsions">{t("accueil.previsions.detail_titre")}</h2>
        <Tableau legende={t("accueil.previsions.detail_legende")} legendeMasquee colonnes={colonnesDetail} lignes={pag.tranche} vide={t("accueil.previsions.aucune_echeance_periode")} empilable />
        <Pagination pag={pag} taille={taille} objet={t("materiel.pagination.materiel.one")}
                    objetPluriel={t("materiel.pagination.materiel.other")} onTaille={changerTaille} onPage={changerPage} />
      </section>
    </div>
  );
}
