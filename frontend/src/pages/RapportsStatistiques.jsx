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

import { useSearchParams } from "react-router-dom";
import { useAuth } from "../auth.jsx";
import Segmente from "../components/charte/Segmente.jsx";
import { routeVisible } from "../nav.js";
import { t } from "../i18n.js";
import Reports from "./Reports.jsx";
import Stats from "./Stats.jsx";

// Pages jumelles fusionnees en vues (refonte Nuit, lot B3) : une destination « Rapports et statistiques » dans l'espace
// Parc. L'ancienne adresse /rapports redirige vers la vue Rapports (App.jsx) ; la vue vit dans l'adresse (?vue=rapports),
// comme les vues des statistiques (?tab=tickets) et de la page fusionnee du lot B5. Chaque vue garde le contenu, le
// titre et les droits de sa page : une vue non permise au role n'existe pas dans la page (filtre par la navigation,
// source unique des droits).
const VUES = [
  { vue: "statistiques", cleLibelle: "accueil.rapports.vue_statistiques", chemin: "/statistiques" },
  { vue: "rapports", cleLibelle: "accueil.rapports.vue_rapports", chemin: "/rapports" },
];

export default function RapportsStatistiques() {
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();

  // Une vue non permise n'existe ni dans le controle ni a l'ecran ; la vue demandee hors des vues permises retombe
  // sur la premiere vue permise (le serveur garde ses gardes : la page ne remplace jamais un refus de droits).
  const permises = VUES.filter((v) => routeVisible(v.chemin, user.role));
  const demandee = searchParams.get("vue");
  const vue = permises.some((v) => v.vue === demandee) ? demandee : permises[0]?.vue;

  const changerVue = (v) => {
    const p = new URLSearchParams(searchParams);
    if (v === "statistiques") p.delete("vue");
    else p.set("vue", v);
    setSearchParams(p, { replace: true });
  };

  return (
    <div>
      {permises.length > 1 && (
        <Segmente libelle={t("accueil.rapports.vue_libelle")} options={permises.map((v) => [v.vue, t(v.cleLibelle)])}
                  valeur={vue} onChange={changerVue} className="k-vues" />
      )}
      {vue === "rapports" ? <Reports /> : <Stats />}
    </div>
  );
}
