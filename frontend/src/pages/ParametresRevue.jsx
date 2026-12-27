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

import { useEffect, useState } from "react";
import { api, errorText } from "../api.js";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { GroupeReglages } from "../components/Reglages.jsx";
import { Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { Donnee } from "../donnee.js";
import { formaterDate, formaterDateHeure, formaterJour } from "../format.js";
import { t } from "../i18n.js";
import { tonDeClasse } from "../personnes.js";
import {
  avertissementChangement, badgeEtat, BORNES_DELAIS_REVUE, libellePeriode, preavisApplique, texteEcheance, validerDelaisRevue,
} from "../revuePeriode.js";
import {
  enregistrerAvecReprise, rechargerApresEchec,
} from "../saisieErreur.js";

function Badge({ etat }) {
  const b = badgeEtat(etat.etat, etat.jours_restants);
  return <BadgeStatut ton={tonDeClasse(b.classe)}>{b.texte}</BadgeStatut>;
}

// Parametrage > Revue des acces (#238) : periode de la revue periodique des droits d'acces, avec confirmation avant / apres et historique.
export default function ParametresRevue({ setErr, setMsg }) {
  const confirm = useConfirm();
  const [data, setData] = useState(null);
  const [choix, setChoix] = useState(null);
  const [delais, setDelais] = useState(null);
  const [occupeDelais, setOccupeDelais] = useState(false);
  const extraireDelais = (d) => ({
    preavis_jours: String(d.preavis_jours ?? BORNES_DELAIS_REVUE.preavis_jours.defaut),
    retrait_delai_jours: String(d.retrait_delai_jours ?? BORNES_DELAIS_REVUE.retrait_delai_jours.defaut),
    delai_date_limite_jours: String(d.delai_date_limite_jours ?? BORNES_DELAIS_REVUE.delai_date_limite_jours.defaut),
    allongement_signale_jours: String(d.allongement_signale_jours ?? BORNES_DELAIS_REVUE.allongement_signale_jours.defaut),
    rapport_alerte_heures: String(d.rapport_alerte_heures ?? BORNES_DELAIS_REVUE.rapport_alerte_heures.defaut),
  });
  const charger = () => api.get("/parametres/revue-acces")
    .then((d) => { setData(d); setChoix(d.situation.periode_mois); setDelais(extraireDelais(d)); })
    .catch((e) => setErr(errorText(e)));
  useEffect(() => { charger(); }, []);
  if (!data || !delais) return <Loading label={t("parametrage.revue.chargement")} />;

  const s = data.situation;
  const actuelle = s.periode_mois;
  const apercu = data.apercu[String(choix)];
  const derniere = s.derniere_complete
    ? t("parametrage.revue.derniere_cloturee", { date: formaterJour(s.derniere_complete.cloture_le) })
    : t("parametrage.revue.aucune_cloturee");

  const colonnesHistorique = [
    { cle: "le", titre: t("parametrage.revue.col_date"), rendu: (h) => formaterDateHeure(h.le) },
    { cle: "compte", titre: t("parametrage.revue.col_compte"), rendu: (h) => <span className="k-id">{h.compte}</span> },
    { cle: "ancienne", titre: t("parametrage.revue.col_ancienne"), rendu: (h) => (h.ancienne ? libellePeriode(h.ancienne) : "-") },
    { cle: "nouvelle", titre: t("parametrage.revue.col_nouvelle"), rendu: (h) => (h.nouvelle ? libellePeriode(h.nouvelle) : "-") },
    { cle: "reference", titre: t("parametrage.revue.col_reference"), rendu: (h) => (h.reference ? <Donnee>{h.reference}</Donnee> : "-") },
  ];

  const enregistrer = async () => {
    const saisie = { reference: "" };
    const avant = data.apercu[String(actuelle)];
    const apres = data.apercu[String(choix)];
    const alerte = avertissementChangement(actuelle, choix, avant, apres);
    const comparaison = [
      { id: "periode", libelle: t("parametrage.revue.comp_periode"), avant: libellePeriode(actuelle), apres: libellePeriode(choix) },
      { id: "echeance", libelle: t("parametrage.revue.comp_echeance"), avant: texteEcheance(avant.echeance), apres: texteEcheance(apres.echeance) },
      { id: "etat", libelle: t("parametrage.revue.comp_etat"), avant: <Badge etat={avant} />, apres: <Badge etat={apres} /> },
    ];
    let erreur = null;
    await enregistrerAvecReprise({
      confirmer: () => confirm({
        title: t(choix < actuelle ? "parametrage.revue.raccourcir_titre" : "parametrage.revue.allonger_titre", {
          avant: libellePeriode(actuelle),
          apres: libellePeriode(choix),
        }),
        message: (
          <ul className="k-liste-puces">
            <li>{t("parametrage.revue.puce_recalcul", {
              date: s.derniere_complete ? ` (${formaterJour(s.derniere_complete.cloture_le)})` : "",
            })}</li>
            <li>{t("parametrage.revue.puce_en_cours")}</li>
            <li>{t("parametrage.revue.puce_rappels")}</li>
          </ul>
        ),
        erreur,
        details: (
          <div className="k-pile k-comparatif">
            <Tableau legende={t("parametrage.revue.comp_legende")} legendeMasquee lignes={comparaison} colonnes={[
              { cle: "libelle", titre: t("parametrage.revue.col_element") },
              { cle: "avant", titre: t("parametrage.revue.col_avant") },
              { cle: "apres", titre: t("parametrage.revue.col_apres") },
            ]} />
            {alerte && <p className={`k-encadre ${alerte.niveau === "err" ? "danger" : "attention"}`}>{alerte.texte}</p>}
            <Champ libelle={t("parametrage.revue.champ_reference", { max: data.reference_max })} maxLength={data.reference_max}
                   placeholder={t("parametrage.revue.placeholder_reference")} autoComplete="off"
                   defaultValue={saisie.reference} onChange={(e) => { saisie.reference = e.target.value; }}
                   aide={t("parametrage.revue.aide_reference")} />
          </div>
        ),
        confirmLabel: t("parametrage.revue.confirmer_btn"),
        danger: alerte?.niveau === "err",
      }),
      enregistrer: () => {
        setErr(null); setMsg(null);
        return api.put("/parametres/revue-acces", {
          periode_mois: choix, periode_actuelle: actuelle, reference: saisie.reference.trim() || null,
        });
      },
      surSucces: (d) => {
        setData(d); setChoix(d.situation.periode_mois);
        setMsg(t("parametrage.revue.msg_enregistree", {
          periode: libellePeriode(d.situation.periode_mois),
          echeance: texteEcheance(d.situation.echeance),
        }));
      },
      surEchec: (e, reprise) => {
        const message = errorText(e);
        setErr(message);
        if (reprise) {
          erreur = message;
          return;
        }
        // 409 de valeur modifiée, 403, 404 : recharger comme avant ; 409 réessayable : garder la sélection.
        if (rechargerApresEchec(e)) charger();
      },
    });
  };

  const validationDelais = validerDelaisRevue(delais);
  const delaisActuels = extraireDelais(data);
  const delaisActuelsEntiers = Object.fromEntries(
    Object.keys(BORNES_DELAIS_REVUE).map((k) => [k, Number.parseInt(delaisActuels[k], 10)])
  );
  const delaisModifies = Object.keys(BORNES_DELAIS_REVUE).some((k) => delais[k] !== delaisActuels[k]);
  const preavisSaisi = validationDelais.valeurs.preavis_jours ?? delaisActuelsEntiers.preavis_jours;
  const preavisEff = preavisApplique(preavisSaisi, actuelle);
  const setDelai = (champ) => (e) => setDelais((prev) => ({ ...prev, [champ]: e.target.value }));
  const enregistrerDelais = async (e) => {
    if (e) e.preventDefault();
    if (!validationDelais.valide || !delaisModifies) return;
    setErr(null); setMsg(null); setOccupeDelais(true);
    try {
      const d = await api.put("/parametres/revue-acces", {
        ...validationDelais.valeurs,
        delais_actuels: delaisActuelsEntiers,
      });
      setData(d);
      setDelais(extraireDelais(d));
      setMsg(t("parametrage.revue.msg_delais_enregistres"));
    } catch (ex) {
      setErr(errorText(ex));
      if (rechargerApresEchec(ex)) charger();
    } finally {
      setOccupeDelais(false);
    }
  };

  return (
    <>
      <GroupeReglages titre={t("parametrage.revue.titre")} aide={t("parametrage.revue.aide")}>
        <fieldset className="k-groupe-cases">
          <legend>{t("parametrage.revue.legende_periode")}</legend>
          <div className="k-choix-periodes">
            {data.periodes.map((p) => (
              <label key={p} className="k-choix">
                <input type="radio" name="periode-revue" checked={p === choix}
                       onChange={() => setChoix(p)} />
                {libellePeriode(p)}{p === s.periode_defaut ? t("parametrage.revue.par_defaut") : ""}
              </label>
            ))}
          </div>
        </fieldset>
        <p className="muted">
          {t("parametrage.revue.apercu_ligne", {
            derniere,
            periode: libellePeriode(choix),
            echeance: apercu.echeance ? t("parametrage.revue.echeance_le", { date: formaterDate(apercu.echeance) }) : t("parametrage.revue.echeance_maintenant"),
          })}
          <Badge etat={apercu} />
        </p>
        <div className="k-rangee">
          <Bouton variante="principal" disabled={choix === actuelle} onClick={enregistrer}>{t("parametrage.revue.enregistrer_btn")}</Bouton>
          <span className="muted">{t("parametrage.revue.valeur_actuelle_avant")}<strong>{libellePeriode(actuelle)}</strong>.</span>
        </div>
      </GroupeReglages>
      <GroupeReglages titre={t("parametrage.revue.delais_titre")} aide={t("parametrage.revue.delais_aide")}>
        <form onSubmit={enregistrerDelais} noValidate>
          <div className="k-grille-form">
            <Champ
              libelle={t("parametrage.revue.champ_preavis")}
              type="number"
              min={BORNES_DELAIS_REVUE.preavis_jours.min}
              max={BORNES_DELAIS_REVUE.preavis_jours.max}
              value={delais.preavis_jours}
              onChange={setDelai("preavis_jours")}
              aide={t("parametrage.revue.aide_preavis")}
              erreur={validationDelais.erreurs.preavis_jours}
            />
            <Champ
              libelle={t("parametrage.revue.champ_retrait_delai")}
              type="number"
              min={BORNES_DELAIS_REVUE.retrait_delai_jours.min}
              max={BORNES_DELAIS_REVUE.retrait_delai_jours.max}
              value={delais.retrait_delai_jours}
              onChange={setDelai("retrait_delai_jours")}
              aide={t("parametrage.revue.aide_retrait_delai")}
              erreur={validationDelais.erreurs.retrait_delai_jours}
            />
            <Champ
              libelle={t("parametrage.revue.champ_delai_limite")}
              type="number"
              min={BORNES_DELAIS_REVUE.delai_date_limite_jours.min}
              max={BORNES_DELAIS_REVUE.delai_date_limite_jours.max}
              value={delais.delai_date_limite_jours}
              onChange={setDelai("delai_date_limite_jours")}
              aide={t("parametrage.revue.aide_delai_limite")}
              erreur={validationDelais.erreurs.delai_date_limite_jours}
            />
            <Champ
              libelle={t("parametrage.revue.champ_allongement_signale")}
              type="number"
              min={BORNES_DELAIS_REVUE.allongement_signale_jours.min}
              max={BORNES_DELAIS_REVUE.allongement_signale_jours.max}
              value={delais.allongement_signale_jours}
              onChange={setDelai("allongement_signale_jours")}
              aide={t("parametrage.revue.aide_allongement_signale")}
              erreur={validationDelais.erreurs.allongement_signale_jours}
            />
            <Champ
              libelle={t("parametrage.revue.champ_rapport_alerte")}
              type="number"
              min={BORNES_DELAIS_REVUE.rapport_alerte_heures.min}
              max={BORNES_DELAIS_REVUE.rapport_alerte_heures.max}
              value={delais.rapport_alerte_heures}
              onChange={setDelai("rapport_alerte_heures")}
              aide={t("parametrage.revue.aide_rapport_alerte")}
              erreur={validationDelais.erreurs.rapport_alerte_heures}
            />
          </div>
          {preavisEff < preavisSaisi && (
            <p className="k-encadre attention k-espace-haut">
              {t("parametrage.revue.info_preavis_plafonne", {
                applique: preavisEff,
                regle: preavisSaisi,
                periode: libellePeriode(actuelle),
              })}
            </p>
          )}
          <div className="k-rangee k-espace-haut">
            <Bouton type="submit" variante="principal" disabled={!delaisModifies || !validationDelais.valide || occupeDelais}>
              {t("parametrage.revue.enregistrer_delais_btn")}
            </Bouton>
            {delaisModifies && (
              <Bouton type="button" onClick={() => setDelais(delaisActuels)}>
                {t("parametrage.carte.annuler")}
              </Bouton>
            )}
          </div>
        </form>
      </GroupeReglages>
      <GroupeReglages titre={t("parametrage.revue.historique_titre")} aide={t("parametrage.revue.historique_aide")}>
        <Tableau legende={t("parametrage.revue.historique_legende")} legendeMasquee colonnes={colonnesHistorique} lignes={data.historique}
                 cleLigne={(h) => `${h.le}-${h.compte}-${h.nouvelle}`} empilable vide={t("parametrage.revue.historique_vide")} />
      </GroupeReglages>
    </>
  );
}
