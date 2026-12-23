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

import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, downloadFile, errorText } from "../api.js";
import { useAuth } from "../auth.jsx";
import { Feedback } from "../components/Notifications.jsx";
import Pagination from "../components/Pagination.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { t, tn } from "../i18n.js";
import { colonnesPourRole } from "../lectureMinimisee.js";
import { lignesNumerotees, urlDetentions } from "../pilotage.js";
import { paginer } from "../tableau.js";
import { useTableau } from "../useTableau.js";

// Detentions a l'instant T : qui detient quel materiel, filtre par entite, exports CSV, Excel et PDF.
export default function Reports() {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const { taille, page, changerTaille, changerPage } = useTableau(params, setParams, []);
  const COLONNES = [
    { cle: "entite", titre: t("accueil.previsions.col_entite") },
    { cle: "service", titre: t("accueil.rapports.col_service") },
    { cle: "salarie", titre: t("accueil.dashboard.col_salarie"), rendu: (r) => `${r.prenom || ""} ${r.nom || ""}`.trim() },
    { cle: "type", titre: t("accueil.previsions.col_type") },
    { cle: "marque", titre: t("accueil.previsions.col_marque") },
    { cle: "modele", titre: t("accueil.previsions.col_modele") },
    { cle: "numero_serie", titre: t("accueil.rapports.col_serie"), rendu: (r) => (r.numero_serie ? <span className="k-id">{r.numero_serie}</span> : "-") },
    { cle: "date_remise", titre: t("accueil.rapports.col_remise") },
  ];
  // Role lecture : ni colonne Service a l'ecran ni dans les exports (le serveur la retire aussi des fichiers).
  const colonnes = colonnesPourRole(COLONNES, user.role, ["service"]);
  const [entites, setEntites] = useState([]);
  const [entiteId, setEntiteId] = useState("");
  const [data, setData] = useState({ date: "", count: 0, rows: [] });
  const [err, setErr] = useState(null);

  const load = () => api.get(urlDetentions("json", entiteId))
    .then((d) => { setData(d); setErr(null); })
    .catch((e) => { setErr(e.message); setData({ date: "", count: 0, rows: [] }); });
  useEffect(() => { api.get("/entites").then(setEntites); }, []);
  useEffect(() => { load(); }, [entiteId]);

  const changerEntite = (valeur) => { setEntiteId(valeur); changerPage(1); };
  const lignes = useMemo(() => lignesNumerotees(data.rows), [data.rows]);
  const pag = useMemo(() => paginer(lignes, page, taille), [lignes, page, taille]);

  const dl = async (fmt) => {
    setErr(null);
    try {
      await downloadFile(urlDetentions(fmt, entiteId), `kikan-detentions.${fmt}`);
    } catch (e) { setErr(errorText(e)); }
  };

  return (
    <div>
      <div className="k-entete-page">
        <h1>{t("accueil.rapports.titre")}</h1>
      </div>
      <p className="k-intro">{t("accueil.rapports.intro")}</p>
      <Feedback err={err} />
      <section className="card" aria-labelledby="titre-detentions">
        <div className="k-entete-liste">
          <h2 id="titre-detentions">{t("accueil.rapports.detentions")}</h2>
          <p className="muted" role="status">{t("accueil.rapports.edite_le", { lignes: tn("accueil.rapports.lignes", data.count), date: data.date })}</p>
        </div>
        <div className="k-filtres k-espace-haut">
          <Champ libelle={t("accueil.rapports.filtre_entite")} element="select" value={entiteId} onChange={(e) => changerEntite(e.target.value)}>
            <option value="">{t("accueil.previsions.toutes")}</option>
            {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
          </Champ>
        </div>
        <div className="k-rangee k-exports">
          <Bouton onClick={() => dl("csv")}>{t("accueil.rapports.exporter_csv")}</Bouton>
          <Bouton onClick={() => dl("xlsx")}>{t("accueil.rapports.exporter_xlsx")}</Bouton>
          <Bouton onClick={() => dl("pdf")}>{t("accueil.rapports.exporter_pdf")}</Bouton>
        </div>
        <Tableau legende={t("accueil.rapports.legende")} legendeMasquee colonnes={colonnes} lignes={pag.tranche}
                 cleLigne={(r) => r._rang} vide={t("accueil.rapports.vide")} empilable />
        <Pagination pag={pag} taille={taille} objet={t("accueil.rapports.pagination.one")}
                    objetPluriel={t("accueil.rapports.pagination.other")} onTaille={changerTaille} onPage={changerPage} />
      </section>
    </div>
  );
}
