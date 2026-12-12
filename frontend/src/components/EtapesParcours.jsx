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

// Composants visuels partages entre le parcours d'arrivee (/arrivee/:id) et le parcours de depart (/depart/:id) : en-tete
// (surtitre, nom, avancement), frise verticale des etapes, journal et prochaine action. Maquette Clarte, ecran « parcours ».
import { avancementParcours, texteAvancement } from "../cycle.js";
import { t } from "../i18n.js";
import { QUI_LIBELLES, declencherAction, etapeEnRetard, formaterQuand, libelleEtatEtape, peutAgir, resumeParcours } from "../parcours.js";
import BadgeStatut from "./charte/BadgeStatut.jsx";
import Bouton from "./charte/Bouton.jsx";

export { QUI_LIBELLES, declencherAction, formaterQuand, libelleEtatEtape, peutAgir, resumeParcours };

export function PastilleParcours({ etapes, etapeCourante, reserves, action = null }) {
  const r = resumeParcours(etapes, etapeCourante, reserves, action);
  return <BadgeStatut ton={r.ton}>{r.texte}</BadgeStatut>;
}

// En-tete d'un parcours : surtitre (morceaux joints par « - »), titre, phrase d'avancement et barre de progression.
// La barre est dessinee en SVG (attributs de presentation, aucun style en ligne) et masquee aux lecteurs d'ecran : la
// phrase porte deja l'information.
export function EnteteParcours({ surtitre = [], titre, etapes, badges }) {
  const avancement = avancementParcours(etapes);
  const morceaux = surtitre.filter(Boolean);
  return (
    <div className="k-entete-parcours">
      <div className="k-pile k-serre">
        {morceaux.length > 0 && (
          <p className="k-surtitre">{morceaux.map((m, i) => <span key={i}>{i > 0 && " - "}{m}</span>)}</p>
        )}
        <div className="k-entete-page">
          <h1>{titre}</h1>
          <div className="k-badges">{badges}</div>
        </div>
        <p className="k-recit">{texteAvancement(avancement)}</p>
        <svg className="k-progres" viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true" focusable="false">
          <rect className="k-progres-fond" width="100" height="6" />
          <rect className="k-progres-plein" width={Math.round(avancement.part * 1000) / 10} height="6" />
        </svg>
      </div>
    </div>
  );
}

// Frise verticale des etapes : jalon (coche, rang ou tiret), titre, detail et qui agit. L'etape courante porte le repere
// orange (graphique seulement) et aria-current ; son etat est ecrit pour les lecteurs d'ecran.
export function EtapesParcours({ etapes = [], etapeCourante = null }) {
  return (
    <ol className="k-frise" aria-label={t("parcours.etapes.aria_frise")}>
      {etapes.map((e, i) => {
        const courante = e.cle === etapeCourante;
        const jalon = e.etat === "fait" ? "✓" : e.etat === "sans_objet" ? "-" : i + 1;
        const classes = [e.etat === "fait" && "faite", e.etat === "sans_objet" && "sans-objet", courante && "courante"].filter(Boolean).join(" ");
        return (
          <li key={e.cle} className={classes || undefined} aria-current={courante ? "step" : undefined}>
            <span className="k-jalon" aria-hidden="true">{jalon}</span>
            <div className="k-etape">
              <span className="k-etape-quoi">
                <span className="visually-hidden">{t("parcours.etapes.sr_etape", { index: i + 1, etat: libelleEtatEtape(e.etat, courante) })}</span>
                {e.titre}
              </span>
              {e.detail && <span className={etapeEnRetard(e) ? "k-etape-detail retard" : "k-etape-detail"}>{e.detail}</span>}
              <span className="k-etape-qui"><BadgeStatut ton={e.qui === "informatique" ? "info" : "neutre"}>{QUI_LIBELLES[e.qui] || e.qui}</BadgeStatut></span>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

export function JournalParcours({ journal = [] }) {
  return (
    <section className="card" aria-labelledby="titre-journal-parcours">
      <h2 id="titre-journal-parcours">{t("parcours.journal.titre")}</h2>
      {journal.length === 0 ? <p className="muted">{t("parcours.journal.vide")}</p> : (
        <ol className="k-journal">
          {journal.map((j, i) => (
            <li key={i}>
              <span className="k-journal-quand chiffres">{formaterQuand(j.quand)}</span>
              <span>{j.texte}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

// Prochaine action : encadre sous l'en-tete, avec le bouton principal de la page quand le role peut agir.
export function EncartProchaineAction({
  action,
  role,
  libellesBouton = {},
  onNaviguer,
  onAction,
  texteTermine,
  reserves = [],
}) {
  const texteFin = texteTermine ?? t("parcours.prochaine_action.termine_defaut");
  const libQui = action ? (QUI_LIBELLES[action.qui] || action.qui) : "";
  const autorise = action ? peutAgir(action, role) : false;
  const ton = action ? "info" : reserves && reserves.length > 0 ? "attention" : "ok";
  return (
    <div className={`k-encadre k-prochaine ${ton}`} role="region" aria-label={t("parcours.prochaine_action.aria")}>
      {action ? (
        <>
          <span><strong>{t("parcours.prochaine_action.prefixe", { qui: libQui })}</strong> {action.texte}</span>
          {autorise ? (
            <Bouton variante="principal" onClick={() => declencherAction(action, { onAction, onNaviguer })}>
              {libellesBouton[action.etape] || (action.action_id === "cloturer_depart" ? t("parcours.prochaine_action.cloturer_depart") : t("parcours.prochaine_action.ouvrir"))}
            </Bouton>
          ) : (
            <span>{t("parcours.prochaine_action.en_attente", { qui: libQui })}</span>
          )}
        </>
      ) : reserves && reserves.length > 0 ? (
        <span><strong>{t("parcours.prochaine_action.termine_reserve_prefixe")}</strong> {reserves.join(" - ")}.</span>
      ) : (
        <span><strong>{t("parcours.prochaine_action.termine_prefixe")}</strong> {texteFin}</span>
      )}
    </div>
  );
}
