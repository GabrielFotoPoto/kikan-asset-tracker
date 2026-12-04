/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

import { useCallback, useEffect, useRef, useState } from "react";
import { api, setSession } from "../api.js";
import { decompte, delaiAvantProchaineLectureMs, delaiReessaiMs, heureFin, marquerSessionExpiree, phaseSession } from "../sessionChrono.js";
import Bouton from "./charte/Bouton.jsx";
import { useCompteurs } from "../compteurs.jsx";
import { useNotify } from "./Notifications.jsx";
import { MessageErreur } from "./State.jsx";

// Avertissement de fin de session (lot P5-e, RGAA 13.1) : une boite modale `alertdialog` environ 2 minutes avant la fin.
// La session ne se prolonge QUE sur le clic de « Prolonger la session » : ni l'activite, ni un minuteur, ni la lecture du
// temps restant (GET /auth/session) n'y changent rien. Le temps restant vient du serveur (le cookie est HttpOnly) ; la
// page ne recharge jamais, donc les saisies en cours sont conservees. La prolongation est plafonnee a 12 h par le serveur.
const CLE_PROLONGEE = "kikan_session_prolongee";   // horodatage non secret : previent les autres onglets
const prevenirAutresOnglets = (valeur) => { try { localStorage.setItem(CLE_PROLONGEE, valeur); } catch { /* ignore */ } };

export default function AvertissementSession({ onDeconnexion, deconnexion = false }) {
  const notify = useNotify();
  const { valeurs, recharger } = useCompteurs() || {};  // absent du portail salarie : pas de confirmation d'assistant
  const dialogRef = useRef(null);
  const [etat, setEtat] = useState(null);            // derniere lecture du serveur
  const [lueA, setLueA] = useState(0);               // instant monotone (performance.now) de cette lecture
  const [maintenant, setMaintenant] = useState(0);
  const [fermee, setFermee] = useState(false);       // fermee par Echap : pas rouverte pour cette echeance
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState(null);
  const [echecs, setEchecs] = useState(0);          // lectures consecutives en echec : arme le reessai

  const appliquer = useCallback((lecture) => {
    const instant = performance.now();
    setEchecs(0);
    setEtat(lecture);
    setLueA(instant);
    setMaintenant(instant);
    if (phaseSession(lecture) === "attente") setFermee(false);
    if (phaseSession(lecture) === "terminee") {
      marquerSessionExpiree();
      setSession(false);
      window.dispatchEvent(new Event("kikan-unauth"));
    }
  }, []);

  // Une lecture refusee (401) est deja traitee par api.js (retour a la connexion). Toute autre erreur (reseau, 5xx) est
  // comptee : le minuteur ci-dessous reessaie avec une attente bornee, la boite ne reste pas figee sur un temps depasse.
  const relire = useCallback(() => api.get("/auth/session").then(appliquer).catch((ex) => {
    if (ex?.status !== 401) setEchecs((n) => n + 1);
  }), [appliquer]);

  useEffect(() => { relire(); }, [relire]);

  useEffect(() => {
    if (!echecs) return undefined;
    const minuteur = setTimeout(relire, delaiReessaiMs(echecs));
    return () => clearTimeout(minuteur);
  }, [echecs, relire]);

  // Prochaine lecture : au moment de l'avertissement, puis a l'echeance ; au plus 5 minutes d'ecart.
  useEffect(() => {
    if (!etat) return undefined;
    const reste = delaiAvantProchaineLectureMs(etat) - (performance.now() - lueA);
    const minuteur = setTimeout(relire, Math.max(reste, 0) + 50);
    return () => clearTimeout(minuteur);
  }, [etat, lueA, relire]);

  // Retour sur l'onglet (veille de l'ordinateur, autre onglet) et prolongation faite ailleurs : on relit avant d'afficher.
  useEffect(() => {
    const auRetour = () => { if (document.visibilityState === "visible") relire(); };
    const autreOnglet = (e) => { if (e.key === CLE_PROLONGEE) relire(); };
    document.addEventListener("visibilitychange", auRetour);
    window.addEventListener("storage", autreOnglet);
    return () => {
      document.removeEventListener("visibilitychange", auRetour);
      window.removeEventListener("storage", autreOnglet);
    };
  }, [relire]);

  const ouverte = !!etat && phaseSession(etat) === "avertir" && !fermee;

  useEffect(() => {
    const d = dialogRef.current;
    if (!d) return;
    if (ouverte && !d.open) {
      setErreur(null);
      recharger?.(true);  // compte frais des confirmations d'assistant en attente (annulees si la session se ferme)
      d.showModal();
      d.querySelector("[data-initial]")?.focus();
    }
    if (!ouverte && d.open) d.close();
  }, [ouverte]);

  useEffect(() => {
    if (!ouverte) return undefined;
    const tic = setInterval(() => setMaintenant(performance.now()), 1000);
    return () => clearInterval(tic);
  }, [ouverte]);

  const prolonger = async () => {
    setOccupe(true);
    setErreur(null);
    try {
      const lecture = await api.post("/auth/session/prolonger");
      appliquer(lecture);
      prevenirAutresOnglets(String(Date.now()));
      notify.ok(`Session prolongée jusqu'à ${heureFin(new Date(), lecture.restant_s)}.`);
    } catch (ex) {
      if (ex.status === 409) { setErreur("La session ne peut plus être prolongée."); relire(); }
      else if (ex.status === 429) setErreur("Trop de demandes, réessayez dans un instant.");
      else if (ex.sessionOuverte) relire();   // prolongee dans un autre onglet : on relit, on ne deconnecte pas
      else if (ex.status !== 401) setErreur("La prolongation a échoué, réessayez.");
    } finally {
      setOccupe(false);
    }
  };

  const restant = etat ? Math.max(0, Math.ceil(etat.restant_s - (maintenant - lueA) / 1000)) : 0;
  const fin = heureFin(new Date(), restant);
  const confirmationsEnAttente = (valeurs?.confirmations?.en_attente || 0) > 0;

  return (
    <dialog
      ref={dialogRef}
      className="confirm k-session-fin"
      role="alertdialog"
      aria-labelledby="session-fin-titre"
      aria-describedby="session-fin-detail"
      onCancel={(e) => { e.preventDefault(); setFermee(true); }}
    >
      {ouverte && (
        <div className="k-session-corps">
          <h2 id="session-fin-titre">{etat.peut_prolonger ? "Votre session va se terminer" : "Votre session se termine bientôt"}</h2>
          <p id="session-fin-detail" className="confirm-detail">
            {etat.peut_prolonger
              ? `Sans action de votre part, vous serez déconnecté à ${fin}. Prolonger la session ne recharge pas la page : vos saisies en cours sont conservées.`
              : `Votre session se termine à ${fin}, enregistrez votre travail. Elle ne peut plus être prolongée : la durée maximale de session est atteinte.`}
          </p>
          {confirmationsEnAttente && (
            <p className="confirm-detail">Une demande de l'assistant attend votre confirmation : elle sera annulée à la fin de la session, et aussi si vous la prolongez. Traitez-la avant.</p>
          )}
          <p className="k-session-restant" role="timer">Temps restant : <strong>{decompte(restant)}</strong></p>
          <MessageErreur>{erreur}</MessageErreur>
          <div className="row confirm-actions">
            {etat.peut_prolonger ? (
              <>
                <Bouton variante="secondaire" onClick={onDeconnexion} disabled={deconnexion}>Se déconnecter</Bouton>
                <Bouton variante="principal" data-initial onClick={prolonger} disabled={occupe} aria-busy={occupe || undefined}>Prolonger la session</Bouton>
              </>
            ) : (
              <>
                <Bouton variante="secondaire" onClick={onDeconnexion} disabled={deconnexion}>Se déconnecter</Bouton>
                <Bouton variante="principal" data-initial onClick={() => setFermee(true)}>Fermer</Bouton>
              </>
            )}
          </div>
        </div>
      )}
    </dialog>
  );
}
