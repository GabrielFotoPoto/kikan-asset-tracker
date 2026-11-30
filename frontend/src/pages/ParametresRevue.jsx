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
import { formaterDate, formaterDateHeure } from "../format.js";
import { tonDeClasse } from "../personnes.js";
import { avertissementChangement, badgeEtat, libellePeriode, texteEcheance } from "../revuePeriode.js";

function Badge({ etat }) {
  const b = badgeEtat(etat.etat, etat.jours_restants);
  return <BadgeStatut ton={tonDeClasse(b.classe)}>{b.texte}</BadgeStatut>;
}

const COLONNES_HISTORIQUE = [
  { cle: "le", titre: "Date", rendu: (h) => formaterDateHeure(h.le) },
  { cle: "compte", titre: "Compte", rendu: (h) => <span className="k-id">{h.compte}</span> },
  { cle: "ancienne", titre: "Ancienne valeur", rendu: (h) => (h.ancienne ? libellePeriode(h.ancienne) : "-") },
  { cle: "nouvelle", titre: "Nouvelle valeur", rendu: (h) => (h.nouvelle ? libellePeriode(h.nouvelle) : "-") },
  { cle: "reference", titre: "Référence SMSI", rendu: (h) => h.reference || "-" },
];

// Parametrage > Revue des acces (#238) : periode de la revue periodique des droits d'acces, avec confirmation avant / apres et historique.
export default function ParametresRevue({ setErr, setMsg }) {
  const confirm = useConfirm();
  const [data, setData] = useState(null);
  const [choix, setChoix] = useState(null);
  const charger = () => api.get("/parametres/revue-acces")
    .then((d) => { setData(d); setChoix(d.situation.periode_mois); })
    .catch((e) => setErr(errorText(e)));
  useEffect(() => { charger(); }, []);
  if (!data) return <Loading label="Chargement de la période de revue" />;

  const s = data.situation;
  const actuelle = s.periode_mois;
  const apercu = data.apercu[String(choix)];
  const derniere = s.derniere_complete ? `Dernière revue complète clôturée le ${formaterDate(String(s.derniere_complete.cloture_le).slice(0, 10))}` : "Aucune revue complète clôturée";

  const enregistrer = async () => {
    const saisie = { reference: "" };
    const avant = data.apercu[String(actuelle)];
    const apres = data.apercu[String(choix)];
    const alerte = avertissementChangement(actuelle, choix, avant, apres);
    const comparaison = [
      { id: "periode", libelle: "Période", avant: libellePeriode(actuelle), apres: libellePeriode(choix) },
      { id: "echeance", libelle: "Prochaine échéance", avant: texteEcheance(avant.echeance), apres: texteEcheance(apres.echeance) },
      { id: "etat", libelle: "État", avant: <Badge etat={avant} />, apres: <Badge etat={apres} /> },
    ];
    const ok = await confirm({
      title: `${choix < actuelle ? "Raccourcir" : "Allonger"} la période de revue : ${libellePeriode(actuelle)} -> ${libellePeriode(choix)} ?`,
      message: (
        <ul className="k-liste-puces">
          <li>L'échéance est recalculée tout de suite à partir de la dernière revue complète{s.derniere_complete ? ` (${formaterDate(String(s.derniere_complete.cloture_le).slice(0, 10))})` : ""}.</li>
          <li>Une revue en cours n'est pas modifiée : sa date limite reste la même.</li>
          <li>Les rappels prennent la nouvelle période dès le prochain envoi.</li>
        </ul>
      ),
      details: (
        <div className="k-pile k-comparatif">
          <Tableau legende="Avant et après le changement" legendeMasquee lignes={comparaison} colonnes={[
            { cle: "libelle", titre: "Élément" },
            { cle: "avant", titre: "Avant" },
            { cle: "apres", titre: "Après" },
          ]} />
          {alerte && <p className={`k-encadre ${alerte.niveau === "err" ? "danger" : "attention"}`}>{alerte.texte}</p>}
          <Champ libelle={`Référence de la décision SMSI (facultatif, ${data.reference_max} caractères au plus)`} maxLength={data.reference_max}
                 placeholder="ex. PSSI v4, section 5.18" autoComplete="off" onChange={(e) => { saisie.reference = e.target.value; }}
                 aide="N'indiquez pas de nom de personne. Cette référence est conservée dans le journal d'audit." />
        </div>
      ),
      confirmLabel: "Confirmer le changement",
      danger: alerte?.niveau === "err",
    });
    if (!ok) return;
    setErr(null); setMsg(null);
    try {
      const d = await api.put("/parametres/revue-acces", { periode_mois: choix, periode_actuelle: actuelle, reference: saisie.reference.trim() || null });
      setData(d); setChoix(d.situation.periode_mois);
      setMsg(`Période de revue enregistrée : ${libellePeriode(d.situation.periode_mois)}. Prochaine échéance : ${texteEcheance(d.situation.echeance)}.`);
    } catch (e) {
      // 409 : un autre compte a change la valeur entre-temps ; on recharge la valeur a jour.
      setErr(errorText(e));
      charger();
    }
  };

  return (
    <>
      <GroupeReglages titre="Période de revue des droits d'accès"
        aide={<>
          Intervalle maximal entre deux revues complètes des droits d'accès (ISO 27001, A.5.18), à fixer selon votre SMSI.
          L'échéance se calcule à partir de la clôture de la dernière revue complète (toutes entités, toutes les applications à période globale), en mois calendaires.
          Une revue partielle ne la repousse pas. Une application peut avoir sa propre période, plus courte ou plus longue (catalogue des applications,
          page Accès applicatifs) : elle sort alors du cycle global. Réservé au rôle informatique ; chaque modification est tracée dans le journal d'audit.
        </>}>
        <fieldset className="k-groupe-cases">
          <legend>Période de revue</legend>
          <div className="k-choix-periodes">
            {data.periodes.map((p) => (
              <label key={p} className="k-choix">
                <input type="radio" name="periode-revue" checked={p === choix} onChange={() => setChoix(p)} />
                {libellePeriode(p)}{p === s.periode_defaut ? " - par défaut" : ""}
              </label>
            ))}
          </div>
        </fieldset>
        <p className="muted">
          {derniere} : avec {libellePeriode(choix)}, prochaine échéance {apercu.echeance ? `le ${formaterDate(apercu.echeance)}` : "dès maintenant"} <Badge etat={apercu} />
        </p>
        <div className="k-rangee">
          <Bouton variante="principal" disabled={choix === actuelle} onClick={enregistrer}>Enregistrer…</Bouton>
          <span className="muted">Valeur actuelle : <strong>{libellePeriode(actuelle)}</strong>.</span>
        </div>
      </GroupeReglages>
      <GroupeReglages titre="Historique des modifications"
        aide="Extrait du journal d'audit (5 dernières modifications de ce réglage). Le journal complet est dans Administration, Journal d'audit.">
        <Tableau legende="Historique des modifications de la période" legendeMasquee colonnes={COLONNES_HISTORIQUE} lignes={data.historique}
                 cleLigne={(h) => `${h.le}-${h.compte}-${h.nouvelle}`} empilable vide="Aucune modification : la période par défaut s'applique." />
      </GroupeReglages>
    </>
  );
}
