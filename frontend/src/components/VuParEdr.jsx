/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini).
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
import { api } from "../api.js";
import { Donnee } from "../donnee.js";
import { formaterDateHeure } from "../format.js";
import { t } from "../i18n.js";

// Encart « Vu par l'EDR » sur la fiche materiel (reserve au role informatique, date, sans validation).
export default function VuParEdr({ assetId }) {
  const [donnees, setDonnees] = useState(null);
  const [erreur, setErreur] = useState(false);

  useEffect(() => {
    let annule = false;
    setDonnees(null);
    setErreur(false);
    api.get(`/edr/materiel/${assetId}/vu-par-edr`)
      .then((res) => { if (!annule) setDonnees(res); })
      .catch(() => { if (!annule) setErreur(true); });
    return () => { annule = true; };
  }, [assetId]);

  if (erreur || !donnees || !donnees.source_active) return null;

  const systeme = [donnees.os_nom, donnees.os_version].filter(Boolean).join(" ");

  return (
    <section className="k-edr-vu" aria-label={t("materiel.edr.vu_titre")}>
      <div className="k-edr-vu-entete">
        <h3>{t("materiel.edr.vu_titre")}</h3>
        {donnees.derniere_lecture_le && (
          <span className="muted chiffres">
            {t("materiel.edr.vu_le", { date: formaterDateHeure(donnees.derniere_lecture_le) })}
          </span>
        )}
      </div>
      {donnees.source_injoignable && donnees.avertissement && (
        <p className="card k-edr-avert" role="alert">{donnees.avertissement}</p>
      )}
      {!donnees.vu ? (
        <p className="muted">{t("materiel.edr.vu_non")}</p>
      ) : (
        <dl className="k-liste-def">
          <dt>{t("materiel.edr.vu_nom")}</dt>
          <dd className="k-id"><Donnee>{donnees.nom_hote || "-"}</Donnee></dd>
          <dt>{t("materiel.edr.vu_serie")}</dt>
          <dd className="k-id"><Donnee>{donnees.numero_serie || "-"}</Donnee></dd>
          <dt>{t("materiel.edr.vu_systeme")}</dt>
          <dd><Donnee>{systeme || "-"}</Donnee></dd>
          <dt>{t("materiel.edr.vu_derniere_vue")}</dt>
          <dd className="chiffres">{donnees.derniere_vue_le ? formaterDateHeure(donnees.derniere_vue_le) : "-"}</dd>
        </dl>
      )}
      <p className="muted">{t("materiel.edr.vu_note")}</p>
    </section>
  );
}
