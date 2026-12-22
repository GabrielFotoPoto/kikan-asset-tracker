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
import { CRITICITE_TICKET_LABELS } from "../format.js";
import { t } from "../i18n.js";
import { estLienHttps } from "../support.js";
import LienExterne from "./LienExterne.jsx";
import Bouton from "./charte/Bouton.jsx";
import Champ from "./charte/Champ.jsx";
import Segmente from "./charte/Segmente.jsx";

const CHAMPS = ["lien", "titre", "applicabilite", "importance_choisie", "correctif_disponible", "analyse", "contournement"];

function Choix({ libelle, ...segmente }) {
  return (
    <div className="k-champ">
      <span className="k-libelle" aria-hidden="true">{libelle}</span>
      <Segmente libelle={libelle} {...segmente} />
    </div>
  );
}

// Fiche du correctif (informatique) : saisie a la main, envoyee en une fois. Lien, motif et echeance sont controles par le serveur.
export default function FicheCorrectif({ fiche, clos, onEnregistrer }) {
  const [saisie, setSaisie] = useState(() => Object.fromEntries(CHAMPS.map((c) => [c, fiche[c]])));
  const poser = (champ) => (valeur) => setSaisie((s) => ({ ...s, [champ]: valeur }));
  const texte = (champ) => ({ value: saisie[champ] || "", onChange: (e) => poser(champ)(e.target.value) });
  // Seuls les champs changes partent : une saisie d'un collegue sur un autre champ n'est pas ecrasee.
  const enregistrer = (e) => {
    e.preventDefault();
    onEnregistrer(Object.fromEntries(CHAMPS.filter((c) => saisie[c] !== fiche[c]).map((c) => [c, saisie[c] === "" ? null : saisie[c]])));
  };

  return (
    <section className="card" aria-labelledby="titre-fiche-correctif">
      <h2 id="titre-fiche-correctif">{t("tickets.correctif.fiche_titre")}</h2>
      <form className="k-pile" onSubmit={enregistrer}>
        <fieldset className="k-groupe-cases" disabled={clos} aria-labelledby="titre-fiche-correctif">
          {fiche.lien && (
            <p>
              {t("tickets.correctif.source")}{" "}
              {estLienHttps(fiche.lien)
                ? <LienExterne href={fiche.lien}>{fiche.titre || fiche.lien}</LienExterne>
                : <span>{fiche.lien}</span>}
            </p>
          )}
          <Champ libelle={t("tickets.correctif.lien")} inputMode="url" spellCheck={false} maxLength={500}
                 placeholder="https://editeur.exemple.test/avis" {...texte("lien")} />
          <Champ libelle={t("tickets.correctif.titre_avis")} maxLength={200} {...texte("titre")} />
          <Choix libelle={t("tickets.correctif.applicabilite")} valeur={saisie.applicabilite} onChange={poser("applicabilite")}
                 options={["concerne", "non_concerne", "a_analyser"].map((v) => [v, t(`tickets.correctif.applicabilite.${v}`)])} />
          <Choix libelle={t("tickets.correctif.importance")} valeur={saisie.importance_choisie} onChange={poser("importance_choisie")}
                 options={[[null, t("tickets.correctif.importance_non_renseignee")], ...Object.entries(CRITICITE_TICKET_LABELS)]} />
          <Choix libelle={t("tickets.correctif.publie")} valeur={saisie.correctif_disponible} onChange={poser("correctif_disponible")}
                 options={[[true, t("tickets.correctif.publie_oui")], [false, t("tickets.correctif.publie_non")]]} />
          {fiche.en_attente_correctif && (
            <p className="k-encadre attention">
              <span><strong>{t("tickets.correctif.en_attente")}</strong> {t("tickets.correctif.en_attente_suite")}</span>
            </p>
          )}
          <Champ libelle={t("tickets.correctif.analyse")} element="textarea" rows={3} maxLength={3000}
                 required={saisie.applicabilite === "non_concerne"} aide={t("tickets.correctif.aide_textes")} {...texte("analyse")} />
          <Champ libelle={t("tickets.correctif.contournement")} element="textarea" rows={2} maxLength={3000}
                 aide={t("tickets.correctif.aide_textes")} {...texte("contournement")} />
          {!clos && (
            <div className="k-rangee fin">
              <Bouton variante="principal" type="submit">{t("tickets.correctif.enregistrer")}</Bouton>
            </div>
          )}
        </fieldset>
      </form>
    </section>
  );
}
