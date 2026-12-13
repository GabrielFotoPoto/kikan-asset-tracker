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

import { useEffect, useRef, useState } from "react";
import { t } from "../i18n.js";
import Bouton from "./charte/Bouton.jsx";
import { MASQUE_MS, actifsDeLaPage, bandeauVisible, creerVeille, verifierInterface } from "../versionInterface.js";

// Bandeau non bloquant : propose de recharger quand une nouvelle interface est en ligne. Jamais de rechargement
// automatique (une saisie en cours serait perdue) : seul le clic sur « Recharger » recharge la page.
export default function BandeauNouvelleVersion() {
  const [obsolete, setObsolete] = useState(false);
  const [masqueJusqua, setMasqueJusqua] = useState(0);
  const [maintenant, setMaintenant] = useState(() => Date.now());
  const minuteMasque = useRef(null);

  useEffect(() => {
    const veille = creerVeille({
      verifier: () => verifierInterface((...args) => fetch(...args), () => actifsDeLaPage()),
      estVisible: () => document.visibilityState === "visible",
      surObsolete: () => { setMaintenant(Date.now()); setObsolete(true); },
    });
    const auRetour = () => {
      setMaintenant(Date.now());
      veille.auRetourOnglet();
    };
    veille.demarrer();
    document.addEventListener("visibilitychange", auRetour);
    return () => {
      veille.arreter();
      document.removeEventListener("visibilitychange", auRetour);
      clearTimeout(minuteMasque.current);
    };
  }, []);

  const plusTard = () => {
    const maintenantExact = Date.now();
    setMasqueJusqua(maintenantExact + MASQUE_MS);
    setMaintenant(maintenantExact);
    clearTimeout(minuteMasque.current);
    minuteMasque.current = setTimeout(() => setMaintenant(Date.now()), MASQUE_MS);
  };
  const recharger = () => window.location.reload();

  if (!bandeauVisible(obsolete, masqueJusqua, maintenant)) return null;
  return (
    <div className="bandeau-version" role="status" aria-live="polite">
      <span className="bandeau-version-ico" aria-hidden="true">i</span>
      <span className="bandeau-version-texte">{t("cadre.version.message")}</span>
      <Bouton variante="principal" petit onClick={recharger}>{t("cadre.version.recharger")}</Bouton>
      <Bouton variante="secondaire" petit onClick={plusTard}>{t("cadre.version.plus_tard")}</Bouton>
    </div>
  );
}
