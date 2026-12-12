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
import { api, champErreur, errorText } from "../api.js";
import { GroupeReglages } from "../components/Reglages.jsx";
import { useFocusErreur } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { formaterDate } from "../format.js";
import { t } from "../i18n.js";
import { tonDemande } from "../parametrage.js";
import {
  MAX_CODE, MAX_LIBELLE, MAX_MOTIF, STATUTS_DEMANDE, avertissementMotif, codeValide, compteurMotif, lireAlias, proposerCode,
} from "../postes.js";

const Statut = ({ code }) => <BadgeStatut ton={tonDemande(code)}>{STATUTS_DEMANDE[code]}</BadgeStatut>;

// Parametrage > Postes : demandes d'ajout (lot 0b-2). Accepter cree le poste (libelle corrigeable, code propose, alias) ;
// refuser accepte un commentaire visible du demandeur. Sa propre demande ne se traite pas (regle appliquee par le serveur).
// Le traitement se fait dans une feuille (charte Clarte).
export default function DemandesPostes({ setErr, setMsg, onPosteCree }) {
  const [demandes, setDemandes] = useState(null);
  const [action, setAction] = useState(null);   // { demande, type: "accepter" | "refuser", libelle, code, codeSaisi, alias, commentaire }
  const [errFeuille, setErrFeuille] = useState(null);
  const [champErr, setChampErr] = useState(null);
  useFocusErreur(errFeuille, champErr);

  const charger = () => api.get("/parametres/postes/demandes").then(setDemandes).catch((e) => setErr(errorText(e)));
  useEffect(() => { charger(); }, []);

  const ouvrir = (d, type) => {
    setErrFeuille(null);
    setAction({ demande: d, type, libelle: d.libelle_propose, code: "", codeSaisi: false, alias: "", commentaire: "" });
  };
  const code = action && (action.codeSaisi ? action.code : proposerCode(action.libelle));

  const valider = async (e) => {
    e.preventDefault();
    const d = action.demande;
    setErr(null); setMsg(null); setErrFeuille(null);
    try {
      if (action.type === "accepter") {
        if (!codeValide(code)) { setErrFeuille(t("parcours.demandes_postes.erreur_code")); setChampErr(null); return; }
        const r = await api.post(`/parametres/postes/demandes/${d.id}/accepter`, {
          libelle: action.libelle, code, alias: lireAlias(action.alias), commentaire: action.commentaire || null,
        });
        setMsg(t("parcours.demandes_postes.msg_acceptee", { code: r.code_poste }));
        onPosteCree();
      } else {
        await api.post(`/parametres/postes/demandes/${d.id}/refuser`, { commentaire: action.commentaire || null });
        setMsg(t("parcours.demandes_postes.msg_refusee", { libelle: d.libelle_propose }));
      }
      setAction(null);
      charger();
    } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); }
  };

  if (!demandes) return null;
  const { en_attente: attente, traitees } = demandes;
  const miennes = attente.filter((d) => d.la_mienne).length;

  const colonnesAttente = [
    { cle: "cree_le", titre: t("parcours.demandes_postes.colonne.recue_le"), rendu: (d) => formaterDate(d.cree_le) },
    { cle: "libelle_propose", titre: t("parcours.demandes_postes.colonne.libelle_propose") },
    { cle: "motif", titre: t("parcours.demandes_postes.colonne.motif"), rendu: (d) => d.motif || "-" },
    { cle: "demande_par", titre: t("parcours.demandes_postes.colonne.demandee_par"), rendu: (d) => (d.la_mienne ? t("parcours.demandes_postes.vous", { nom: d.demande_par }) : d.demande_par) },
    { cle: "statut", titre: t("parcours.demandes_postes.colonne.statut"), rendu: (d) => <Statut code={d.statut} /> },
    { cle: "actions", titre: t("parcours.demandes_postes.colonne.actions"), classe: "k-actions", rendu: (d) => (d.la_mienne
      ? <span className="k-aide">{t("parcours.demandes_postes.votre_demande")}</span>
      : (
        <div className="k-rangee">
          <Bouton petit aria-label={t("parcours.demandes_postes.aria_accepter", { libelle: d.libelle_propose })} onClick={() => ouvrir(d, "accepter")}>{t("parcours.demandes_postes.accepter")}</Bouton>
          <Bouton petit aria-label={t("parcours.demandes_postes.aria_refuser", { libelle: d.libelle_propose })} onClick={() => ouvrir(d, "refuser")}>{t("parcours.demandes_postes.refuser")}</Bouton>
        </div>
      )) },
  ];
  const colonnesTraitees = [
    { cle: "cree_le", titre: t("parcours.demandes_postes.colonne.recue_le"), rendu: (d) => formaterDate(d.cree_le) },
    { cle: "libelle_propose", titre: t("parcours.demandes_postes.colonne.libelle_propose") },
    { cle: "demande_par", titre: t("parcours.demandes_postes.colonne.demandee_par") },
    { cle: "statut", titre: t("parcours.demandes_postes.colonne.statut"), rendu: (d) => <Statut code={d.statut} /> },
    { cle: "traite_par", titre: t("parcours.demandes_postes.colonne.traitee_par"), rendu: (d) => d.traite_par || "-" },
    { cle: "traite_le", titre: t("parcours.demandes_postes.colonne.le"), rendu: (d) => formaterDate(d.traite_le) },
    { cle: "commentaire", titre: t("parcours.demandes_postes.colonne.commentaire"), rendu: (d) => [d.code_poste && t("parcours.demandes_postes.cree_code", { code: d.code_poste }), d.commentaire].filter(Boolean).join(" - ") || "-" },
  ];

  return (
    <GroupeReglages titre={t("parcours.demandes_postes.groupe_titre", { n: attente.length })}>
      {miennes > 0 && <p className="muted">{t("parcours.demandes_postes.dont_miennes", { n: miennes })}</p>}
      <p className="k-intro">
        {t("parcours.demandes_postes.intro")}
      </p>
      <Tableau legende={t("parcours.demandes_postes.legende_attente")} legendeMasquee colonnes={colonnesAttente} lignes={attente} empilable vide={t("parcours.demandes_postes.vide_attente")} />
      <h4>{t("parcours.demandes_postes.traitees_titre")}</h4>
      <Tableau legende={t("parcours.demandes_postes.legende_traitees")} legendeMasquee colonnes={colonnesTraitees} lignes={traitees} empilable vide={t("parcours.demandes_postes.vide_traitees")} />

      <Feuille ouverte={!!action} onFermer={() => setAction(null)}
               titre={action ? t(action.type === "accepter" ? "parcours.demandes_postes.feuille_accepter" : "parcours.demandes_postes.feuille_refuser", { libelle: action.demande.libelle_propose }) : ""}>
        {action && (
          <form className="k-formulaire" onSubmit={valider}>
            {action.type === "accepter" && (
              <>
                <Champ libelle={t("parcours.demandes_postes.champ_libelle")} value={action.libelle} maxLength={MAX_LIBELLE} onChange={(e) => setAction({ ...action, libelle: e.target.value })} />
                <Champ libelle={t("parcours.demandes_postes.champ_code")} value={code} maxLength={MAX_CODE} onChange={(e) => setAction({ ...action, code: e.target.value.toUpperCase(), codeSaisi: true })} />
                <Champ libelle={t("parcours.demandes_postes.champ_alias")} value={action.alias} onChange={(e) => setAction({ ...action, alias: e.target.value })} />
              </>
            )}
            <Champ libelle={t("parcours.demandes_postes.champ_commentaire")} element="textarea" rows={2} maxLength={MAX_MOTIF} value={action.commentaire}
                   aide={t("parcours.demandes_postes.aide_commentaire", { compteur: compteurMotif(action.commentaire), avertissement: avertissementMotif() })}
                   onChange={(e) => setAction({ ...action, commentaire: e.target.value })} />
            {errFeuille && <p className="k-msg-erreur" role="alert">{`! ${errFeuille}`}</p>}
            <div className="k-rangee fin">
              <Bouton onClick={() => setAction(null)}>{t("commun.annuler")}</Bouton>
              <Bouton type="submit" variante="principal">
                {action.type === "accepter" ? t("parcours.demandes_postes.creer_poste") : t("parcours.demandes_postes.refuser_demande")}
              </Bouton>
            </div>
          </form>
        )}
      </Feuille>
    </GroupeReglages>
  );
}
