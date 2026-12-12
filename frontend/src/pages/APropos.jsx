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

import LienExterne from "../components/LienExterne.jsx";
import { useEffect, useState } from "react";
import { api, errorText } from "../api.js";
import { useAuth } from "../auth.jsx";
import { MessageErreur } from "../components/State.jsx";
import { t } from "../i18n.js";

export default function APropos() {
  const { user } = useAuth();
  const it = user?.role === "informatique";
  const [d, setD] = useState(null);
  const [maj, setMaj] = useState(null);
  const [verif, setVerif] = useState(false);
  const [err, setErr] = useState(null);

  useEffect(() => {
    api.get("/apropos").then(setD).catch((e) => setErr(errorText(e)));
    if (it) api.get("/apropos/mise-a-jour").then(setMaj).catch(() => {});
  }, [it]);

  const verifierMaintenant = () => {
    setVerif(true);
    api.get("/apropos/mise-a-jour?forcer=true")
      .then(setMaj)
      .catch(() => {})
      .finally(() => setVerif(false));
  };

  if (err) return <div><h1>{t("exploitation.apropos.titre_court")}</h1><MessageErreur>{err}</MessageErreur></div>;
  if (!d) return <div><h1>{t("exploitation.apropos.titre_court")}</h1><p className="muted" role="status">{t("commun.chargement")}</p></div>;

  const composantsTitre = t("exploitation.apropos.composants_titre");

  return (
    <div>
      <h1 className="apropos-titre">
        <img className="apropos-icone" src="/icon-192.png" alt="" width={40} height={40} />{t("exploitation.apropos.titre_app", { application: d.application })}
      </h1>

      <div className="card">
        <h2>{t("exploitation.apropos.version_titre")}</h2>
        {d.developpement ? (
          <p><strong>{t("exploitation.apropos.version_dev")}</strong>{" "}
            <span className="muted">{t("exploitation.apropos.version_dev_detail")}</span></p>
        ) : (
          <p><strong>{d.version}</strong>{d.date_publication && <span className="muted">{" - "}{t("exploitation.apropos.publiee_le", { date: d.date_publication })}</span>}</p>
        )}
        <p>
          {d.liens.version && <><LienExterne href={d.liens.version}>{t("exploitation.apropos.notes_version")}</LienExterne> - </>}
          <LienExterne href={d.liens.journal}>{t("exploitation.apropos.historique")}</LienExterne>
        </p>
        {it && maj && maj.verification_active && (
          <div className="apropos-maj">
            {maj.disponible ? (
              <div>
                <p>
                  <span className="badge bad">{t("exploitation.apropos.maj_disponible")}</span>{" "}
                  <strong>v{maj.derniere_version}</strong>
                  {maj.date_publication && <span className="muted">{" "}{t("exploitation.apropos.maj_publiee_le", { date: maj.date_publication })}</span>}
                  {" - "}
                  <LienExterne href={maj.url_release}>{t("exploitation.apropos.voir_notes")}</LienExterne>
                </p>
                <p className="muted apropos-maj-aide">
                  {t("exploitation.apropos.maj_aide")}
                </p>
                <pre className="k-exemple" tabIndex={0} role="region" aria-label={t("exploitation.apropos.maj_commande_aria")}>
                  <code>{`./scripts/update.sh ${maj.derniere_version}`}</code>
                </pre>
              </div>
            ) : maj.erreur ? (
              <p className="muted" role="status">
                {t("exploitation.apropos.maj_verif_erreur", { erreur: maj.erreur })}{" "}
                <button type="button" className="ghost apropos-action" disabled={verif} onClick={verifierMaintenant}>
                  {verif ? t("exploitation.apropos.verification_en_cours") : t("exploitation.apropos.reessayer")}
                </button>
              </p>
            ) : (
              <p>
                <span className="badge ok">{t("exploitation.apropos.a_jour")}</span>{" "}
                {maj.derniere_version && <span className="muted">{t("exploitation.apropos.derniere_version", { version: maj.derniere_version })}</span>}
                <button type="button" className="ghost apropos-action" disabled={verif} onClick={verifierMaintenant}>
                  {verif ? t("exploitation.apropos.verification_en_cours") : t("exploitation.apropos.verifier_maintenant")}
                </button>
              </p>
            )}
          </div>
        )}
        <p className="muted apropos-python">Python {d.python}</p>
      </div>

      <div className="card">
        <h2>{t("exploitation.apropos.licence_titre")}</h2>
        <p>{d.copyright}.</p>
        <p>
          {t("exploitation.apropos.logiciel_libre")}{" "}<strong>{d.licence.nom}</strong>.{" "}
          <LienExterne href={d.licence.texte}>{t("exploitation.apropos.texte_licence")}</LienExterne>
        </p>
        <p className="muted">{t("exploitation.apropos.sans_garantie")} {d.ia}</p>
        <p>
          <LienExterne href={d.liens.depot}>{t("exploitation.apropos.code_source")}</LienExterne> -{" "}
          <LienExterne href={d.liens.problemes}>{t("exploitation.apropos.signaler_probleme")}</LienExterne>
        </p>
      </div>

      <div className="card">
        <h2>{composantsTitre}</h2>
        <div className="k-defile" tabIndex={0} role="region" aria-label={composantsTitre}>
          <table>
            <caption className="visually-hidden">{composantsTitre}</caption>
            <thead><tr><th scope="col">{t("exploitation.apropos.col_composant")}</th><th scope="col">{t("exploitation.apropos.col_role")}</th><th scope="col">{t("exploitation.apropos.col_version")}</th><th scope="col">{t("exploitation.apropos.col_licence")}</th></tr></thead>
            <tbody>
              {d.composants.map((c) => (
                <tr key={c.nom}><td>{c.nom}</td><td>{c.role}</td><td>{c.version || "-"}</td><td>{c.licence}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
