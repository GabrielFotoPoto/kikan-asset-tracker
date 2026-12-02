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
import { api, downloadFile } from "../api.js";
import { useAuth } from "../auth.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { ErrorState, Loading } from "../components/State.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import CarteChiffre from "../components/charte/CarteChiffre.jsx";
import Champ from "../components/charte/Champ.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { compter, formaterDate, pluriel } from "../format.js";
import { largeurBarre } from "../parc.js";

const eur = new Intl.NumberFormat("fr-FR", { style: "currency", currency: "EUR" });
const montant = (v) => <span className="chiffres">{eur.format(v)}</span>;

function Repartition({ id, titre, items, cle, label }) {
  const colonnes = [
    { cle, titre: label },
    { cle: "nombre", titre: "Matériels", classe: "k-nombre", rendu: (i) => <span className="chiffres">{i.nombre}</span> },
    { cle: "montant", titre: "Budget estimé", classe: "k-nombre", rendu: (i) => montant(i.montant) },
    { cle: "sans_estimation", titre: "Sans estimation", classe: "k-nombre", rendu: (i) => i.sans_estimation || "-" },
  ];
  return (
    <section className="card" aria-labelledby={id}>
      <h2 id={id}>{titre}</h2>
      <Tableau legende={`Budget estimé ${titre.toLowerCase()}`} legendeMasquee colonnes={colonnes} lignes={items} cleLigne={(i) => i[cle]} vide="Aucune échéance." empilable />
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

  const filtres = (
    <section className="card k-pile" aria-label="Période et exports">
      <div className="k-filtres">
        <Champ libelle="Filiale / entité (sous-entités incluses)" element="select" value={entiteId} onChange={(e) => setEntiteId(e.target.value)}>
          <option value="">Toutes</option>
          {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
        </Champ>
        <Champ libelle="Échéances du" type="date" value={du} max={au || undefined} onChange={(e) => setDu(e.target.value)} />
        <Champ libelle="Jusqu'au" type="date" value={au} min={du || undefined} onChange={(e) => setAu(e.target.value)} />
        {(du || au) && <div className="k-filtre-case"><Bouton variante="discret" onClick={() => { setDu(""); setAu(""); }}>Revenir aux 12 mois à venir</Bouton></div>}
      </div>
      <div className="k-rangee" role="group" aria-labelledby="libelle-exporter">
        <span className="k-libelle" id="libelle-exporter">Exporter :</span>
        <Bouton petit onClick={() => dl("csv")}>CSV</Bouton>
        <Bouton petit onClick={() => dl("xlsx")}>Excel</Bouton>
        <Bouton petit onClick={() => dl("pdf")}>PDF</Bouton>
      </div>
      <p className="muted">
        Budget estimé = somme des coûts de remplacement du matériel dont l'échéance de renouvellement tombe dans la période
        (matériel réformé exclu). Sans période : du mois en cours aux 12 mois suivants.
      </p>
    </section>
  );

  if (!p) return (
    <div><h1>Prévisions de renouvellement</h1>{filtres}
      {err ? <ErrorState message={err} onRetry={charger} /> : <Loading />}</div>
  );
  const t = p.total;
  const maxMois = Math.max(1, ...p.par_mois.map((m) => m.montant));
  const colonnesMois = [
    { cle: "mois", titre: "Mois" },
    { cle: "nombre", titre: "Matériels", classe: "k-nombre", rendu: (m) => <span className="chiffres">{m.nombre}</span> },
    {
      cle: "montant", titre: "Budget estimé", classe: "k-nombre", rendu: (m) => (
        <>{montant(m.montant)}{m.sans_estimation > 0 && <span className="muted"> (+{m.sans_estimation} sans coût)</span>}</>
      ),
    },
    { cle: "barre", titre: "Part du mois le plus chargé", classe: "k-col-barre", rendu: (m) => <Barre pourcentage={largeurBarre(m.montant, maxMois)} /> },
  ];
  const colonnesDetail = [
    { cle: "echeance", titre: "Échéance", rendu: (i) => <span className="chiffres">{formaterDate(i.echeance)}</span> },
    { cle: "entite", titre: "Entité" },
    { cle: "identifiant_interne", titre: "Id interne", rendu: (i) => (i.identifiant_interne ? <span className="k-id">{i.identifiant_interne}</span> : "-") },
    { cle: "type", titre: "Type" },
    { cle: "marque", titre: "Marque" },
    { cle: "modele", titre: "Modèle" },
    {
      cle: "cout", titre: "Coût estimé", classe: "k-nombre", rendu: (i) => (
        <>{i.cout === null ? <span className="muted">non renseigné</span> : montant(i.cout)}
          {i.source_cout === "modele" && <span className="muted"> (modèle)</span>}</>
      ),
    },
  ];

  return (
    <div>
      <h1>Prévisions de renouvellement</h1>
      <Feedback err={err} />
      {filtres}
      <ul className="k-chiffres k-chiffres-montants" aria-label="Chiffres clés">
        <CarteChiffre valeur={eur.format(t.montant)} libelle="Budget estimé" aide={`Du ${formaterDate(p.periode.du)} au ${formaterDate(p.periode.au)}`} />
        <CarteChiffre valeur={t.nombre} libelle="Matériels à renouveler" />
        <CarteChiffre valeur={t.sans_estimation} libelle="Sans estimation de coût" />
        <CarteChiffre valeur={p.en_retard.nombre} libelle="Échéances dépassées avant la période" aide={eur.format(p.en_retard.montant)} />
      </ul>
      {(t.sans_estimation > 0 || p.couts_renseignes === 0) && (
        <div className="card" role="status">
          {p.couts_renseignes === 0 ? "Aucun coût de remplacement n'est renseigné : le budget est à zéro. " : `${compter(t.sans_estimation, "matériel")} ${pluriel(t.sans_estimation, "n'a pas de coût et n'est pas", "n'ont pas de coût et ne sont pas")} dans le budget. `}
          {user.role === "informatique" ? "Renseignez-les dans Paramétrage, onglet Coûts de remplacement." : "L'informatique peut les renseigner dans le Paramétrage."}
        </div>
      )}

      <section className="card" aria-labelledby="titre-par-mois">
        <h2 id="titre-par-mois">Par mois</h2>
        <Tableau legende="Budget estimé par mois" legendeMasquee colonnes={colonnesMois} lignes={p.par_mois} cleLigne={(m) => m.mois} vide="Aucune échéance." empilable />
      </section>

      <Repartition id="titre-par-annee" titre="Par année" items={p.par_annee} cle="annee" label="Année" />
      <Repartition id="titre-par-type" titre="Par type de matériel" items={p.par_type} cle="type" label="Type" />
      <Repartition id="titre-par-entite" titre="Par entité" items={p.par_entite} cle="entite" label="Entité" />

      <section className="card" aria-labelledby="titre-detail-previsions">
        <h2 id="titre-detail-previsions">Détail des matériels à renouveler</h2>
        <Tableau legende="Matériels à renouveler sur la période" legendeMasquee colonnes={colonnesDetail} lignes={p.items} vide="Aucune échéance sur la période." empilable />
      </section>
    </div>
  );
}
