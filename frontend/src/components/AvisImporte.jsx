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
import { api, errorText } from "../api.js";
import { formaterDate } from "../format.js";
import { t } from "../i18n.js";
import { differencesAvis, estMajTotauxSeule, libelleValeurDifference } from "../support.js";
import { analyserResumeAvis } from "../resumeAvis.js";
import AvisCertFr from "./AvisCertFr.jsx";
import ResumeAvis from "./ResumeAvis.jsx";
import Bouton from "./charte/Bouton.jsx";

function ValeurDifference({ champ, etiquette, valeur }) {
  if (champ === "resume") {
    const blocs = analyserResumeAvis(valeur);
    if (blocs.length > 0) {
      return (
        <li>
          <span>{t(etiquette, { valeur: "" }).trimEnd()}</span>
          <ResumeAvis blocs={blocs} />
        </li>
      );
    }
    return <li className="k-message-texte">{t(etiquette, { valeur: libelleValeurDifference(champ, "") })}</li>;
  }
  return <li className="k-message-texte">{t(etiquette, { valeur: libelleValeurDifference(champ, valeur) })}</li>;
}

function Difference({ champ, liste, ajoutes, retires, avant, apres }) {
  return (
    <li>
      <strong>{t(`tickets.certfr.champ.${champ}`)}</strong>
      {liste ? (
        <ul className="k-liste-puces">
          {ajoutes.map((e) => <li key={`+${e}`}>{t("tickets.certfr.ajoute", { valeur: e })}</li>)}
          {retires.map((e) => <li key={`-${e}`}>{t("tickets.certfr.retire", { valeur: e })}</li>)}
          {ajoutes.length === 0 && retires.length === 0 && <li>{t("tickets.certfr.reordonne")}</li>}
        </ul>
      ) : (
        <ul className="k-liste-puces">
          <ValeurDifference champ={champ} etiquette="tickets.certfr.avant" valeur={avant} />
          <ValeurDifference champ={champ} etiquette="tickets.certfr.apres" valeur={apres} />
        </ul>
      )}
    </li>
  );
}

// Carte « Avis importe » d'un ticket : copie gardee, et relecture dont les differences ne sont appliquees qu'apres accord.
export default function AvisImporte({ ticketId, fiche, clos, onApplique }) {
  const [relecture, setRelecture] = useState(null);
  const [message, setMessage] = useState(null);
  const [erreur, setErreur] = useState(null);
  const [envoi, setEnvoi] = useState(false);

  const actualiser = async (appliquer) => {
    setEnvoi(true);
    setErreur(null);
    setMessage(null);
    try {
      const r = await api.post(`/tickets/${ticketId}/correctif/actualisation`,
                               { appliquer, empreinte: appliquer ? relecture.empreinte : null });
      setRelecture(r.differences.length > 0 && !r.applique ? r : null);
      if (r.erreur) setErreur(t(`tickets.certfr.echec_relecture.${r.erreur}`));
      else if (r.applique) await onApplique(t("tickets.certfr.applique"));
      else if (r.differences.length === 0) setMessage(t("tickets.certfr.sans_changement"));
    } catch (ex) {
      setRelecture(null);
      setErreur(errorText(ex));
    } finally {
      setEnvoi(false);
    }
  };

  return (
    <section className="card k-pile" aria-labelledby="titre-avis-importe">
      <div className="k-entete-liste">
        <h2 id="titre-avis-importe">{t("tickets.certfr.carte_titre")}</h2>
        {!clos && fiche.import_certfr_actif && (
          <Bouton petit onClick={() => actualiser(false)} disabled={envoi}>
            {fiche.avis ? t("tickets.certfr.actualiser") : t("tickets.certfr.importer")}
          </Bouton>
        )}
      </div>
      {erreur && <p className="k-msg-erreur" role="alert">{`! ${erreur}`}</p>}
      {message && <p role="status">{message}</p>}
      {relecture && (
        <section className="k-encadre attention" aria-labelledby="titre-differences-avis">
          <div className="k-pile k-serre">
            <h3 id="titre-differences-avis">
              {t(estMajTotauxSeule(relecture.differences) ? "tickets.certfr.differences_totaux_titre" : "tickets.certfr.differences_titre")}
            </h3>
            <ul className="k-liste-puces">
              {differencesAvis(relecture.differences).map((d) => <Difference key={d.champ} {...d} />)}
            </ul>
            <p>{t("tickets.certfr.saisies_inchangees")}</p>
            <div className="k-rangee">
              <Bouton variante="principal" onClick={() => actualiser(true)} disabled={envoi}>{t("tickets.certfr.appliquer")}</Bouton>
              <Bouton onClick={() => setRelecture(null)}>{t("tickets.certfr.ignorer")}</Bouton>
            </div>
          </div>
        </section>
      )}
      {fiche.avis ? (
        <>
          <AvisCertFr avis={fiche.avis} reference={fiche.reference_certfr} />
          <p className="k-aide">{t("tickets.certfr.copie_du", { date: formaterDate(fiche.avis_copie_le) })}</p>
        </>
      ) : (
        <p>{t("tickets.certfr.non_importe", { reference: fiche.reference_certfr })}</p>
      )}
      {!fiche.import_certfr_actif && <p className="k-aide">{t("tickets.certfr.import_desactive_carte")}</p>}
    </section>
  );
}
