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


import { useState } from "react";
import { CAUSES, champsAttendus, demandeResultat, resultatsPossibles } from "../appareils.js";
import { t } from "../i18n.js";
import Bouton from "./charte/Bouton.jsx";
import Champ from "./charte/Champ.jsx";

// Resultat d'un appareil, cas par cas : cause constatee, ce qui a ete fait ou pourquoi il sort de la file.
export default function ResultatAppareil({ appareil, nom, dateMin, dateMax, envoi, onValider, onAbandonner }) {
  const [saisie, setSaisie] = useState({
    cause: appareil.cause || "", action: "", motif: "", date_revue: "", date_resultat: dateMax,
  });
  const [choix, setChoix] = useState("");
  const resultats = resultatsPossibles(appareil, saisie.cause);
  const etat = resultats.includes(choix) ? choix : resultats.find((r) => r === "corrige") || resultats[0];
  const champs = champsAttendus(appareil, etat);
  const saisir = (champ) => (e) => setSaisie((s) => ({ ...s, [champ]: e.target.value }));
  const valider = (e) => {
    e.preventDefault();
    onValider(demandeResultat(appareil, etat, saisie));
  };

  return (
    <form className="k-pile k-encadre attention" onSubmit={valider} aria-labelledby="titre-resultat">
      <h3 id="titre-resultat">{t("tickets.appareils.resultat_de", { nom })}</h3>
      <div className="k-rangee">
        {champs.cause && (
          <Champ element="select" libelle={t("tickets.appareils.cause")} required value={saisie.cause} onChange={saisir("cause")}>
            <option value="">{t("tickets.appareils.cause.choisir")}</option>
            {CAUSES.map((c) => <option key={c} value={c}>{t(`tickets.appareils.cause.${c}`)}</option>)}
          </Champ>
        )}
        <Champ element="select" libelle={t("tickets.appareils.resultat")} value={etat} onChange={(e) => setChoix(e.target.value)}>
          {resultats.map((r) => <option key={r} value={r}>{t(`tickets.appareils.choix.${r}`)}</option>)}
        </Champ>
        <Champ libelle={t("tickets.appareils.date_resultat")} type="date" required min={dateMin} max={dateMax}
               value={saisie.date_resultat} onChange={saisir("date_resultat")} />
      </div>
      {champs.action && (
        <Champ element="textarea" rows={2} libelle={t("tickets.appareils.action")} aide={t("tickets.appareils.libre_aide")}
               required maxLength={1000} value={saisie.action} onChange={saisir("action")} />
      )}
      {champs.motif && (
        <Champ element="textarea" rows={2} libelle={t("tickets.appareils.motif")} aide={t("tickets.appareils.libre_aide")}
               required maxLength={1000} value={saisie.motif} onChange={saisir("motif")} />
      )}
      {champs.revue && (
        <Champ libelle={t("tickets.appareils.date_revue")} type="date" required min={dateMax} value={saisie.date_revue}
               onChange={saisir("date_revue")} />
      )}
      <div className="k-rangee fin">
        <Bouton disabled={envoi} onClick={onAbandonner}>{t("tickets.appareils.abandonner")}</Bouton>
        <Bouton variante="principal" type="submit" disabled={envoi}>{t("tickets.appareils.enregistrer")}</Bouton>
      </div>
    </form>
  );
}
