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

import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorText } from "../api.js";
import { useAuth } from "../auth.jsx";
import { useCompteurs } from "../compteurs.jsx";
import {
  AIDE_SIGNALER, ALERTE_SECONDES, NON_RENSEIGNE, compteARebours, empreinteLisible, estModification, etatCarte, heure,
  libelleBouton, lienReference, motifIgnoree, secondesRestantes, separerChamps, statutAffiche, texteRecu, titreIgnorees, valeurAffichee,
} from "../confirmations.js";
import { formaterDateHeure } from "../format.js";
import { useConfirm } from "./ConfirmDialog.jsx";
import { useNotify } from "./Notifications.jsx";

// Carte de confirmation rendue par Kikan (lot 0c-2) : le recapitulatif STOCKE par Kikan (GET /confirmations/{id}), jamais un
// texte de l'assistant. Composant reutilisable : page seule /confirmations/{id} aujourd'hui, fil de conversation plus tard.
// Le clic envoie l'empreinte affichee ; le serveur relit tout (compte, session, delai, droits, perimetre) et ecrit lui-meme.

// Chaque valeur est isolee (<bdi>, sens d'ecriture propre) et ses caracteres invisibles sont rendus visibles : elle ne peut
// deborder ni sur les autres colonnes ni sur les autres lignes du recapitulatif.
function Valeur({ v }) {
  return v === null || v === undefined
    ? <span className="non-renseigne">{NON_RENSEIGNE}</span>
    : <bdi dir="auto" className="valeur-recap">{valeurAffichee(v)}</bdi>;
}

function TableauChamps({ lignes, modification, surligner }) {
  return (
    <table>
      <thead><tr><th>Champ</th>{modification && <th>Avant</th>}<th>{modification ? "Après" : "Valeur"}</th></tr></thead>
      <tbody>{lignes.map((l) => (
        <tr key={l.champ} className={surligner ? "champ-change" : undefined}>
          <td>{l.libelle}</td>{modification && <td><Valeur v={l.avant} /></td>}<td><Valeur v={l.valeur} /></td>
        </tr>
      ))}</tbody>
    </table>
  );
}

// Valeurs proposees par l'assistant que Kikan n'ecrira pas (champ deja renseigne, ou materiel lie tel quel) : toujours
// visibles, la personne sait ce qui ne sera pas pris en compte.
function TableauIgnorees({ lignes, operation }) {
  const avecMotif = lignes.some((l) => l.motif);
  return (
    <>
      <p className="muted" style={{ margin: "12px 0 4px" }}>{titreIgnorees(operation, lignes)}</p>
      <table>
        <thead><tr><th>Champ</th><th>Valeur conservée</th><th>Proposée, non écrite</th>{avecMotif && <th>Motif</th>}</tr></thead>
        <tbody>{lignes.map((l) => (
          <tr key={l.champ}>
            <td>{l.libelle}</td><td><Valeur v={l.valeur} /></td><td><Valeur v={l.propose} /></td>
            {avecMotif && <td>{motifIgnoree(l)}</td>}
          </tr>
        ))}</tbody>
      </table>
    </>
  );
}

function Recapitulatif({ recapitulatif, operation }) {
  if (!estModification(recapitulatif)) return <TableauChamps lignes={recapitulatif || []} modification={false} />;
  const { changes, ignorees, inchanges } = separerChamps(recapitulatif);
  return (
    <>
      {changes.length ? <TableauChamps lignes={changes} modification surligner /> : <p className="muted">Aucun champ ne change.</p>}
      {ignorees.length > 0 && <TableauIgnorees lignes={ignorees} operation={operation} />}
      {inchanges.length > 0 && (
        <details style={{ marginTop: 8 }}>
          <summary>Champs inchangés ({inchanges.length})</summary>
          <TableauChamps lignes={inchanges} modification />
        </details>
      )}
    </>
  );
}

function Pied({ carte }) {
  return (
    <>
      <div className="carte-kikan-pied">
        <span>Demande {carte.numero} - usage unique</span>
        <span>Empreinte <code>{carte.empreinte_courte}</code></span>
      </div>
      <details style={{ marginTop: 6, fontSize: 12 }}>
        <summary>Détails techniques</summary>
        <p className="muted" style={{ margin: "6px 0" }}>
          Empreinte complète (SHA-256 du contenu préparé, envoyée avec votre clic) : <code style={{ wordBreak: "break-all" }}>{empreinteLisible(carte.empreinte)}</code>
        </p>
      </details>
    </>
  );
}

function Recu({ carte, recu, moi }) {
  const reference = recu?.reference || carte.reference;
  const lien = lienReference(carte.operation, reference);
  return (
    <>
      <p><strong>{texteRecu(carte.operation, recu?.resultat || carte.resultat, reference)}</strong>{lien && <> <Link to={lien.to}>{lien.texte}</Link></>}</p>
      <dl className="carte-kikan-dl" style={{ display: "grid", gridTemplateColumns: "minmax(120px, 160px) 1fr", gap: "4px 12px", fontSize: 13, margin: 0 }}>
        <dt className="muted">Validé par</dt><dd style={{ margin: 0 }}>vous ({recu?.valide_par || moi}), le {formaterDateHeure(recu?.valide_le || carte.termine_le)}</dd>
        <dt className="muted">Proposé par</dt><dd style={{ margin: 0 }}>{carte.propose_par || "-"}</dd>
      </dl>
      <p className="muted" style={{ fontSize: 12 }}>Écrit par Kikan au moment du clic. L'assistant reçoit seulement le statut et la référence, pas votre identité.</p>
    </>
  );
}

export default function CarteConfirmation({ carte: initiale, onIntrouvable }) {
  const { user } = useAuth();
  const notify = useNotify();
  const confirm = useConfirm();
  const { recharger: rechargerCompteurs } = useCompteurs();
  const [carte, setCarte] = useState(initiale);
  const [recu, setRecu] = useState(null);
  const [maintenant, setMaintenant] = useState(Date.now());
  const [enCours, setEnCours] = useState(false);
  const [message, setMessage] = useState(null);
  const verrou = useRef(false);   // double clic : le second clic est ignore avant meme le rendu suivant

  useEffect(() => { setCarte(initiale); setRecu(null); setMessage(null); }, [initiale]);
  const statut = statutAffiche(carte.statut, carte.expire_le, maintenant);
  useEffect(() => {
    if (statut !== "en_attente") return undefined;
    const minuteur = setInterval(() => setMaintenant(Date.now()), 1000);
    return () => clearInterval(minuteur);
  }, [statut]);

  const relire = async () => {
    try { setCarte(await api.get(`/confirmations/${carte.id}`)); } catch (e) { if (e.status === 404) onIntrouvable?.(); }
  };
  const apresRefusServeur = async (e) => {
    if (e.status === 404) { onIntrouvable?.(); return; }
    setMessage(errorText(e));
    await relire();
  };

  const valider = async () => {
    if (verrou.current) return;
    verrou.current = true;
    setEnCours(true); setMessage(null);
    try {
      const r = await api.post(`/confirmations/${carte.id}/valider`, { empreinte: carte.empreinte });
      setRecu(r);
      setCarte((c) => ({ ...c, statut: "validee", reference: r.reference, resultat: r.resultat, termine_le: r.valide_le, recapitulatif: null }));
      notify.ok(texteRecu(r.operation, r.resultat, r.reference));
    } catch (e) {
      await apresRefusServeur(e);
    } finally {
      setEnCours(false);
      verrou.current = false;
      rechargerCompteurs(true);
    }
  };

  const refuser = async () => {
    const choix = { signaler: false };
    const ok = await confirm({
      title: "Refuser cette demande ?",
      message: "Rien ne sera écrit. Vous n'avez pas à donner de motif.",
      details: (
        <label style={{ display: "flex", flexDirection: "row", alignItems: "flex-start", gap: 6, marginTop: 8 }}>
          <input type="checkbox" style={{ width: "auto" }} onChange={(e) => { choix.signaler = e.target.checked; }} />
          <span>Je n'ai pas demandé cette action<br /><span className="muted" style={{ fontSize: 12 }}>{AIDE_SIGNALER}</span></span>
        </label>
      ),
      confirmLabel: "Refuser la demande",
      danger: true,
    });
    if (!ok || verrou.current) return;
    verrou.current = true;
    setMessage(null);
    try {
      setCarte(await api.post(`/confirmations/${carte.id}/refuser`, { signaler: choix.signaler }));
      notify.ok(choix.signaler ? "Demande refusée : l'informatique est alertée." : "Demande refusée : rien n'a été écrit.");
    } catch (e) {
      await apresRefusServeur(e);
    } finally {
      verrou.current = false;
      rechargerCompteurs(true);
    }
  };

  const etat = etatCarte(statut, carte.motif);
  const restantes = secondesRestantes(carte.expire_le, maintenant);
  const classe = statut === "en_attente" ? "carte-kikan" : statut === "validee" ? "carte-kikan validee" : "carte-kikan terminee";
  return (
    <section className={classe} aria-labelledby={`carte-${carte.id}`} data-statut={statut}>
      <div className="carte-kikan-bandeau">
        <span id={`carte-${carte.id}`}>Récapitulatif Kikan - {carte.libelle}</span>
        <span className={etat.classe}>{etat.titre}</span>
      </div>
      <div className="carte-kikan-corps">
        {message && <p className="note-err" role="alert">{message}</p>}
        <p className="muted" style={{ marginTop: 0 }}>
          Proposé par <strong><bdi>{carte.propose_par || "un assistant"}</bdi></strong>, qui agit pour vous ({user.username})
          {carte.entite ? <>, entité <strong><bdi>{carte.entite}</bdi></strong></> : null}, préparé à {heure(carte.cree_le)}.
        </p>
        {statut === "en_attente" && (
          <>
            <Recapitulatif recapitulatif={carte.recapitulatif} operation={carte.operation} />
            <div className="row" style={{ marginTop: 12, alignItems: "center" }}>
              <button type="button" onClick={valider} disabled={enCours}>{enCours ? "Validation en cours" : libelleBouton(carte.operation)}</button>
              <button type="button" className="ghost" onClick={refuser} disabled={enCours}>Refuser</button>
              <span className={restantes <= ALERTE_SECONDES ? "compte-rebours alerte" : "compte-rebours"} aria-live="off">
                Expire dans {compteARebours(restantes)}
              </span>
            </div>
            <p className="muted" style={{ fontSize: 12 }}>Kikan écrit exactement ce récapitulatif au moment de votre clic, et rien d'autre.</p>
          </>
        )}
        {statut === "validee" && <Recu carte={carte} recu={recu} moi={user.username} />}
        {statut !== "en_attente" && statut !== "validee" && <p role="status">{etat.texte}</p>}
        <Pied carte={carte} />
      </div>
    </section>
  );
}
