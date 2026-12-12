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
import { t } from "../i18n.js";
import { routeVisible } from "../nav.js";
import Acces from "./Acces.jsx";
import Revues from "./Revues.jsx";

// Vues de la destination : cle de l'adresse, cle i18n du libelle, ancienne adresse. Les pages Acces et Revues sont reprises telles
// quelles (chacune garde son titre et son contenu) : seule leur adresse change de forme.
const VUES = [
  ["acces", "chartes.acces_revues.vue_acces", "/acces"],
  ["revues", "chartes.acces_revues.vue_revues", "/revues"],
];

// Acces applicatifs et Revue des acces : deux vues d'une meme destination de l'espace Personnes (refonte Nuit, lot B4).
// La vue vit dans l'adresse (?vue=revues, comme ?tab=tickets des statistiques) ; l'ancienne adresse /revues redirige vers
// la vue Revue des acces (App.jsx). Une vue que le role n'a pas le droit d'ouvrir n'existe pas dans la page, et le controle
// segmente disparait quand il ne reste qu'une vue.
export default function AccesRevues() {
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const permises = VUES.filter(([, , chemin]) => routeVisible(chemin, user.role));
  const demandee = searchParams.get("vue");
  const vue = (permises.find(([cle]) => cle === demandee) || permises[0] || VUES[0])[0];

  const changerVue = (v) => {
    const p = new URLSearchParams(searchParams);
    if (v === VUES[0][0]) p.delete("vue");
    else p.set("vue", v);
    setSearchParams(p, { replace: true });
  };

  return (
    <div>
      {permises.length > 1 && (
        <Segmente libelle={t("chartes.acces_revues.libelle")} options={permises.map(([cle, cleLibelle]) => [cle, t(cleLibelle)])}
                  valeur={vue} onChange={changerVue} className="k-vues" />
      )}
      {vue === "revues" ? <Revues /> : <Acces />}
    </div>
  );
}
