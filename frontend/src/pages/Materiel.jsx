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

// Pages jumelles fusionnees en vues (refonte Nuit, lot B2) : Matériel, Renouvellements et Prévisions deviennent les trois
// vues d'une seule destination « Matériel » de l'espace Parc (maquette v4 Nuit, decision 6). Les anciennes adresses
// /renouvellements et /previsions redirigent vers la bonne vue (App.jsx) ; la vue vit dans l'adresse (?vue=...), comme
// ?tab=tickets des statistiques. Les contenus des vues sont repris tels quels (Assets.jsx, Renouvellements.jsx,
// Previsions.jsx). Droits : la vue « À renouveler » est reservee a l'informatique - elle n'existe pas dans la page pour
// les autres roles, et l'ancienne adresse /renouvellements repond « Page introuvable » (routeVisible, nav.js) ;
// la fiche /renouveler en herite.

import { useEffect } from "react";
import { useSearchParams } from "react-router-dom";
import { useAuth } from "../auth.jsx";
import { useCompteurs } from "../compteurs.jsx";
import { t } from "../i18n.js";
import { ROLES_VUES } from "../nav.js";
import Segmente from "../components/charte/Segmente.jsx";
import Assets from "./Assets.jsx";
import ChangementsEdr from "./ChangementsEdr.jsx";
import Previsions from "./Previsions.jsx";
import Renouvellements from "./Renouvellements.jsx";

// [cle, cleI18n, roles] : une vue avec des roles n'est offerte qu'aux roles concernes.
const VUES = [
  ["inventaire", "materiel.vues.inventaire"],
  ["renouvellements", "materiel.vues.renouvellements", ROLES_VUES["/renouvellements"]],
  ["previsions", "materiel.vues.previsions"],
  ["changements-edr", "materiel.vues.changements_edr", ROLES_VUES["/changements-edr"]],
];

export default function Materiel() {
  const { user } = useAuth();
  const { valeurs: compteurs, chargerChangementsEdr } = useCompteurs();
  const [searchParams, setSearchParams] = useSearchParams();
  // Une vue non permise n'existe pas dans la page : elle n'est pas offerte, et ?vue= non permise retombe sur la vue par defaut.
  const vues = VUES.filter(([, , roles]) => !roles || roles.includes(user?.role));
  const demandee = searchParams.get("vue");
  const vue = vues.some(([v]) => v === demandee) ? demandee : "inventaire";

  // Le compteur Changements EDR n'est lu qu'a l'ouverture de la page Materiel (jamais sur les autres pages ni au focus).
  // Si l'utilisateur arrive directement sur la vue changements-edr, l'ecran met lui-meme le compteur a jour.
  useEffect(() => {
    if (user?.role === "informatique" && vue !== "changements-edr") {
      chargerChangementsEdr();
    }
  }, [user?.role, chargerChangementsEdr]);

  const changerVue = (v) => {
    const p = new URLSearchParams(searchParams);
    if (v === "inventaire") p.delete("vue");
    else p.set("vue", v);
    p.delete("page"); // la page d'une liste ne vaut pas pour une autre vue
    setSearchParams(p, { replace: true });
  };

  const nbChangementsEdr = Number(compteurs?.changements_edr) || 0;
  const options = vues.map(([v, cle]) => [
    v,
    v === "changements-edr" && nbChangementsEdr > 0
      ? t("materiel.vues.changements_edr_nb", { n: nbChangementsEdr })
      : t(cle),
  ]);

  return (
    <div>
      <Segmente libelle={t("materiel.vues.libelle")} options={options} valeur={vue} onChange={changerVue} className="k-vues" />
      {vue === "inventaire" && <Assets />}
      {vue === "renouvellements" && <Renouvellements />}
      {vue === "previsions" && <Previsions />}
      {vue === "changements-edr" && <ChangementsEdr />}
    </div>
  );
}
