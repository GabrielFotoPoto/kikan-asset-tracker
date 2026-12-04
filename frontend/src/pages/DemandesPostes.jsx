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
import { tonDemande } from "../parametrage.js";
import {
  AVERTISSEMENT_MOTIF, MAX_CODE, MAX_LIBELLE, MAX_MOTIF, STATUTS_DEMANDE, codeValide, compteurMotif, lireAlias, proposerCode,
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
        if (!codeValide(code)) { setErrFeuille("Code invalide : majuscules, chiffres et - seulement, 30 caractères au plus."); setChampErr(null); return; }
        const r = await api.post(`/parametres/postes/demandes/${d.id}/accepter`, {
          libelle: action.libelle, code, alias: lireAlias(action.alias), commentaire: action.commentaire || null,
        });
        setMsg(`Demande acceptée : poste ${r.code_poste} créé. Le demandeur est prévenu.`);
        onPosteCree();
      } else {
        await api.post(`/parametres/postes/demandes/${d.id}/refuser`, { commentaire: action.commentaire || null });
        setMsg(`Demande refusée : ${d.libelle_propose}. Le demandeur est prévenu.`);
      }
      setAction(null);
      charger();
    } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); }
  };

  if (!demandes) return null;
  const { en_attente: attente, traitees } = demandes;
  const miennes = attente.filter((d) => d.la_mienne).length;

  const colonnesAttente = [
    { cle: "cree_le", titre: "Reçue le", rendu: (d) => formaterDate(d.cree_le) },
    { cle: "libelle_propose", titre: "Libellé proposé" },
    { cle: "motif", titre: "Motif", rendu: (d) => d.motif || "-" },
    { cle: "demande_par", titre: "Demandée par", rendu: (d) => (d.la_mienne ? `vous (${d.demande_par})` : d.demande_par) },
    { cle: "statut", titre: "Statut", rendu: (d) => <Statut code={d.statut} /> },
    { cle: "actions", titre: "Actions", classe: "k-actions", rendu: (d) => (d.la_mienne
      ? <span className="k-aide">Votre demande : un autre compte informatique doit la traiter.</span>
      : (
        <div className="k-rangee">
          <Bouton petit aria-label={`Accepter la demande ${d.libelle_propose}`} onClick={() => ouvrir(d, "accepter")}>Accepter…</Bouton>
          <Bouton petit aria-label={`Refuser la demande ${d.libelle_propose}`} onClick={() => ouvrir(d, "refuser")}>Refuser…</Bouton>
        </div>
      )) },
  ];
  const colonnesTraitees = [
    { cle: "cree_le", titre: "Reçue le", rendu: (d) => formaterDate(d.cree_le) },
    { cle: "libelle_propose", titre: "Libellé proposé" },
    { cle: "demande_par", titre: "Demandée par" },
    { cle: "statut", titre: "Statut", rendu: (d) => <Statut code={d.statut} /> },
    { cle: "traite_par", titre: "Traitée par", rendu: (d) => d.traite_par || "-" },
    { cle: "traite_le", titre: "Le", rendu: (d) => formaterDate(d.traite_le) },
    { cle: "commentaire", titre: "Commentaire", rendu: (d) => [d.code_poste && `Créé : ${d.code_poste}`, d.commentaire].filter(Boolean).join(" - ") || "-" },
  ];

  return (
    <GroupeReglages titre={`Demandes d'ajout (${attente.length} en attente)`}>
      {miennes > 0 && <p className="muted">dont {miennes} de vous (un autre compte informatique doit la traiter)</p>}
      <p className="k-intro">
        Une demande n'ajoute rien tant qu'elle n'est pas acceptée. Accepter crée le poste (actif). On ne traite pas sa propre demande.
        Les demandes traitées sont effacées 12 mois après leur traitement.
      </p>
      <Tableau legende="Demandes d'ajout en attente" legendeMasquee colonnes={colonnesAttente} lignes={attente} empilable vide="Aucune demande en attente." />
      <h4>Traitées (12 derniers mois)</h4>
      <Tableau legende="Demandes d'ajout traitées" legendeMasquee colonnes={colonnesTraitees} lignes={traitees} empilable vide="Aucune demande traitée." />

      <Feuille ouverte={!!action} onFermer={() => setAction(null)}
               titre={action ? `${action.type === "accepter" ? "Accepter" : "Refuser"} la demande « ${action.demande.libelle_propose} »` : ""}>
        {action && (
          <form className="k-formulaire" onSubmit={valider}>
            {action.type === "accepter" && (
              <>
                <Champ libelle="Libellé" value={action.libelle} maxLength={MAX_LIBELLE} onChange={(e) => setAction({ ...action, libelle: e.target.value })} />
                <Champ libelle="Code" value={code} maxLength={MAX_CODE} onChange={(e) => setAction({ ...action, code: e.target.value.toUpperCase(), codeSaisi: true })} />
                <Champ libelle="Alias (séparés par des virgules)" value={action.alias} onChange={(e) => setAction({ ...action, alias: e.target.value })} />
              </>
            )}
            <Champ libelle="Commentaire (facultatif, visible du demandeur)" element="textarea" rows={2} maxLength={MAX_MOTIF} value={action.commentaire}
                   aide={`${compteurMotif(action.commentaire)} caractères. ${AVERTISSEMENT_MOTIF}`}
                   onChange={(e) => setAction({ ...action, commentaire: e.target.value })} />
            {errFeuille && <p className="k-msg-erreur" role="alert">{`! ${errFeuille}`}</p>}
            <div className="k-rangee fin">
              <Bouton onClick={() => setAction(null)}>Annuler</Bouton>
              <Bouton type="submit" variante="principal">
                {action.type === "accepter" ? "Créer le poste" : "Refuser la demande"}
              </Bouton>
            </div>
          </form>
        )}
      </Feuille>
    </GroupeReglages>
  );
}
