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

import { Fragment, useEffect, useId, useState } from "react";
import { formaterDate, formaterNombre } from "../format.js";
import { t } from "../i18n.js";
import { avisIncomplet, lienCve, lienHttps, SEUIL_CVES_VISIBLES } from "../support.js";
import LienExterne from "./LienExterne.jsx";
import ResumeAvis from "./ResumeAvis.jsx";
import Bouton from "./charte/Bouton.jsx";

// Le contenu de l'avis est distant : rendu en texte, et cliquable seulement pour un lien https que le serveur a admis.
function Lien({ url, cliquable = true, children }) {
  const sur = cliquable ? lienHttps(url) : null;
  return sur ? <LienExterne href={sur}>{children}</LienExterne> : <span>{children}{url ? ` (${url})` : ""}</span>;
}

const absent = () => <span className="muted">{t("tickets.certfr.non_fourni")}</span>;

function MentionIncompletude({ info, cleTronque }) {
  if (!info) return null;
  const texte = info.etat === "tronque"
    ? t(cleTronque, { gardes: formaterNombre(info.gardes), total: formaterNombre(info.total) })
    : t("tickets.certfr.liste_peut_etre_incomplete");
  return <p className="k-encadre attention">{texte}</p>;
}

function ListeLiens({ titre, liens }) {
  if (liens.length === 0) return null;
  return (
    <details className="k-details">
      <summary>{`${titre} (${liens.length})`}</summary>
      <ul className="k-liste-puces">
        {liens.map((l, i) => <li key={i}><Lien url={l.url} cliquable={l.cliquable}>{l.titre || l.url}</Lien></li>)}
      </ul>
    </details>
  );
}

// Avis du CERT-FR (apercu avant creation et copie gardee sur le ticket). Un champ que l'avis ne donne pas est signale.
export default function AvisCertFr({ avis, reference }) {
  const [cvesDepliees, setCvesDepliees] = useState(false);
  const idListeCves = useId();
  useEffect(() => { setCvesDepliees(false); }, [avis, reference]);

  const revision = avis.date_revision ? formaterDate(avis.date_revision.slice(0, 10)) : null;
  const nbCves = avis.cves.length;
  const cvesRepliables = nbCves > SEUIL_CVES_VISIBLES;
  const cvesVisibles = cvesRepliables && !cvesDepliees ? avis.cves.slice(0, SEUIL_CVES_VISIBLES) : avis.cves;
  const incompletCves = avisIncomplet(nbCves, avis.cves_total);
  const incompletProduits = avisIncomplet(avis.produits.length, avis.produits_total);

  return (
    <div>
      <dl className="k-liste-def">
        <dt>{t("tickets.certfr.champ.titre")}</dt><dd>{avis.titre || absent()}</dd>
        <dt>{t("tickets.certfr.champ.resume")}</dt><dd>{avis.resume ? <ResumeAvis texte={avis.resume} /> : absent()}</dd>
        {["date_publication", "date_cloture"].filter((c) => avis[c]).map((champ) => (
          <Fragment key={champ}><dt>{t(`tickets.certfr.champ.${champ}`)}</dt><dd>{formaterDate(avis[champ].slice(0, 10))}</dd></Fragment>
        ))}
        <dt>{`${t("tickets.certfr.champ.cves")} (${formaterNombre(nbCves)})`}</dt>
        <dd className="k-pile k-serre">
          <div id={idListeCves}>
            {nbCves === 0 ? absent() : cvesVisibles.map((cve, i) => (
              <span key={cve}>{i > 0 && ", "}{lienCve(cve) ? <LienExterne href={lienCve(cve)}>{cve}</LienExterne> : cve}</span>
            ))}
          </div>
          {cvesRepliables && (
            <div>
              <Bouton petit type="button" aria-expanded={cvesDepliees} aria-controls={idListeCves}
                      onClick={() => setCvesDepliees((v) => !v)}>
                {cvesDepliees
                  ? t("tickets.certfr.cves_reduire", { seuil: SEUIL_CVES_VISIBLES })
                  : t("tickets.certfr.cves_afficher_tout", { total: formaterNombre(nbCves) })}
              </Bouton>
            </div>
          )}
          <MentionIncompletude info={incompletCves} cleTronque="tickets.certfr.cves_incomplet" />
        </dd>
        <dt>{t("tickets.certfr.champ.produits")}</dt>
        <dd className="k-pile k-serre">
          {avis.produits.length === 0 ? absent() : <ul className="k-liste-puces">{avis.produits.map((p, i) => <li key={i}>{p}</li>)}</ul>}
          <MentionIncompletude info={incompletProduits} cleTronque="tickets.certfr.produits_incomplet" />
        </dd>
        <dt>{t("tickets.certfr.champ.risques")}</dt><dd>{avis.risques.join(", ") || absent()}</dd>
      </dl>
      {avis.avis_editeurs.length === 0 && <p className="muted">{t("tickets.certfr.sans_bulletin")}</p>}
      <ListeLiens titre={t("tickets.certfr.champ.avis_editeurs")} liens={avis.avis_editeurs} />
      <ListeLiens titre={t("tickets.certfr.champ.liens")} liens={avis.liens} />
      <p className="k-aide">
        {t("tickets.certfr.source")}{" "}<Lien url={avis.url_source}>{`CERT-FR, ${reference}`}</Lien>
        {revision ? t("tickets.certfr.source_revision", { date: revision }) : ""}{t("tickets.certfr.source_licence")}
      </p>
    </div>
  );
}
