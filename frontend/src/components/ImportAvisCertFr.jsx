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
import { t } from "../i18n.js";
import { codeErreur, lienHttps } from "../support.js";
import AvisCertFr from "./AvisCertFr.jsx";
import LienExterne from "./LienExterne.jsx";
import Bouton from "./charte/Bouton.jsx";
import Champ from "./charte/Champ.jsx";

// Creation d'un ticket de correctif depuis un avis : saisie, apercu (rien n'est ecrit), puis creation.
export default function ImportAvisCertFr({ onCree, onFermer }) {
  const [saisie, setSaisie] = useState("");
  const [apercu, setApercu] = useState(null);
  const [erreur, setErreur] = useState(null);
  const [envoi, setEnvoi] = useState(false);

  const appeler = async (appel) => {
    if (envoi) return;
    setEnvoi(true);
    setErreur(null);
    try {
      await appel();
    } catch (ex) {
      const suite = codeErreur(ex) === "certfr_reference_invalide" ? ` ${t("tickets.certfr.aucun_appel")}` : "";
      setErreur(`${errorText(ex)}${suite}`);
    } finally {
      setEnvoi(false);
    }
  };

  const voir = (e) => {
    e.preventDefault();
    setApercu(null);
    appeler(async () => setApercu(await api.post("/correctifs/apercu", { reference: saisie })));
  };
  const creer = () => appeler(async () => onCree(await api.post("/correctifs", { reference: apercu.reference })));
  const saisir = (e) => {
    setSaisie(e.target.value);
    setApercu(null);
    setErreur(null);
  };

  return (
    <form className="k-formulaire k-pile" onSubmit={voir}>
      <Champ libelle={t("tickets.certfr.champ_reference")} aide={t("tickets.certfr.champ_reference_aide")} erreur={erreur}
             value={saisie} onChange={saisir} readOnly={envoi} maxLength={512} spellCheck={false} autoComplete="off" required />
      <div className="k-rangee">
        <Bouton variante={apercu ? "secondaire" : "principal"} type="submit" disabled={envoi}>{t("tickets.certfr.voir_apercu")}</Bouton>
      </div>

      <div role="status">
        {apercu && (
          <section className="card k-pile" aria-labelledby="titre-apercu-certfr">
            <h3 id="titre-apercu-certfr">{t("tickets.certfr.apercu_titre")}</h3>
            {!apercu.import_actif && <p className="k-encadre">{t("tickets.certfr.import_desactive")}</p>}
            {apercu.erreur && <p className="k-encadre attention">{t(`tickets.certfr.echec.${apercu.erreur}`)}</p>}
            {apercu.avis ? (
              <>
                <AvisCertFr avis={apercu.avis} reference={apercu.reference} />
                <p className="k-encadre attention">
                  <span><strong>{t("tickets.certfr.a_votre_main_titre")}</strong> {t("tickets.certfr.a_votre_main_texte")}</span>
                </p>
              </>
            ) : lienHttps(apercu.lien) && <p><LienExterne href={lienHttps(apercu.lien)}>{apercu.reference}</LienExterne></p>}
          </section>
        )}
      </div>

      <div className="k-rangee fin">
        <Bouton onClick={onFermer}>{t("commun.annuler")}</Bouton>
        {apercu && <Bouton variante="principal" onClick={creer} disabled={envoi}>{t("tickets.liste.creer_bouton")}</Bouton>}
      </div>
    </form>
  );
}
