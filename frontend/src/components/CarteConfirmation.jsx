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

import { Fragment, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorText } from "../api.js";
import { useAuth } from "../auth.jsx";
import { useCompteurs } from "../compteurs.jsx";
import {
  ALERTE_SECONDES, aideSignaler, compteARebours, empreinteLisible, estModification, etatCarte, heure,
  libelleBouton, lienReference, lignesRapport, motifIgnoree, nonRenseigne, secondesRestantes, separerChamps, statutAffiche, texteRecu, titreIgnorees, valeurAffichee, valeurRecap,
} from "../confirmations.js";
import { formaterDateHeure } from "../format.js";
import { t } from "../i18n.js";
import { useConfirm } from "./ConfirmDialog.jsx";
import { useNotify } from "./Notifications.jsx";

// Carte de confirmation rendue par Kikan (lot 0c-2) : le recapitulatif STOCKE par Kikan (GET /confirmations/{id}), jamais un
// texte de l'assistant. Composant reutilisable : page seule /confirmations/{id} aujourd'hui, fil de conversation plus tard.
// Le clic envoie l'empreinte affichee ; le serveur relit tout (compte, session, delai, droits, perimetre) et ecrit lui-meme.

const CHAMPS_MULTILIGNES = new Set(["contenu", "action", "motif"]);

// Chaque valeur est isolee (<bdi>, sens d'ecriture propre) et ses caracteres invisibles sont rendus visibles : elle ne peut
// deborder ni sur les autres colonnes ni sur les autres lignes du recapitulatif.
function Valeur({ v, sauts = false }) {
  return v === null || v === undefined
    ? <span className="non-renseigne">{nonRenseigne()}</span>
    : <bdi dir="auto" className={sauts ? "valeur-recap valeur-texte" : "valeur-recap"}>{valeurAffichee(v, { sauts })}</bdi>;
}

function TableauChamps({ lignes, modification, surligner, operation }) {
  const legende = modification
    ? (surligner ? t("exploitation.carte.champs_modifies") : t("exploitation.carte.champs_inchanges"))
    : t("exploitation.carte.recap_champs");
  return (
    <div className="k-defile" tabIndex={0} role="region" aria-label={legende}>
      <table>
        <caption className="visually-hidden">{t("exploitation.carte.tableau_legende", { legende: legende.toLowerCase() })}</caption>
        <thead><tr><th scope="col">{t("exploitation.carte.col_champ")}</th>{modification && <th scope="col">{t("exploitation.carte.col_avant")}</th>}<th scope="col">{modification ? t("exploitation.carte.col_apres") : t("exploitation.carte.col_valeur")}</th></tr></thead>
        <tbody>{lignes.map((l) => (
          <tr key={l.champ} className={surligner ? "champ-change" : undefined}>
            <td>{l.libelle}</td>{modification && <td><Valeur v={l.avant} /></td>}<td><Valeur v={valeurRecap(operation, l.champ, l.valeur)} sauts={CHAMPS_MULTILIGNES.has(l.champ)} /></td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}

// Valeurs proposees par l'assistant que Kikan n'ecrira pas (champ deja renseigne, ou materiel lie tel quel) : toujours
// visibles, la personne sait ce qui ne sera pas pris en compte.
function TableauIgnorees({ lignes, operation }) {
  const avecMotif = lignes.some((l) => l.motif);
  return (
    <>
      <p className="muted carte-kikan-titre-ignorees">{titreIgnorees(operation, lignes)}</p>
      <div className="k-defile" tabIndex={0} role="region" aria-label={t("exploitation.carte.valeurs_ignorees_aria")}>
        <table>
          <caption className="visually-hidden">{t("exploitation.carte.valeurs_ignorees_caption")}</caption>
          <thead><tr><th scope="col">{t("exploitation.carte.col_champ")}</th><th scope="col">{t("exploitation.carte.col_valeur_conservee")}</th><th scope="col">{t("exploitation.carte.col_proposee")}</th>{avecMotif && <th scope="col">{t("exploitation.carte.col_motif")}</th>}</tr></thead>
          <tbody>{lignes.map((l) => (
            <tr key={l.champ}>
              <td>{l.libelle}</td><td><Valeur v={l.valeur} /></td><td><Valeur v={l.propose} /></td>
              {avecMotif && <td>{motifIgnoree(l)}</td>}
            </tr>
          ))}</tbody>
        </table>
      </div>
    </>
  );
}

function Recapitulatif({ recapitulatif, operation }) {
  if (!estModification(recapitulatif)) return <TableauChamps lignes={recapitulatif || []} modification={false} operation={operation} />;
  const { contexte, changes, ignorees, inchanges } = separerChamps(recapitulatif);
  return (
    <>
      {contexte.length > 0 && (
        <dl className="carte-kikan-dl carte-kikan-contexte">
          {contexte.map((l) => (
            <Fragment key={l.champ}>
              <dt className="muted">{l.libelle}</dt>
              <dd><Valeur v={l.valeur} /></dd>
            </Fragment>
          ))}
        </dl>
      )}
      {changes.length ? <TableauChamps lignes={changes} modification surligner /> : <p className="muted">{t("exploitation.carte.aucun_changement")}</p>}
      {ignorees.length > 0 && <TableauIgnorees lignes={ignorees} operation={operation} />}
      {inchanges.length > 0 && (
        <details className="carte-kikan-details">
          <summary>{t("exploitation.carte.champs_inchanges_n", { n: inchanges.length })}</summary>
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
        <span>{t("exploitation.carte.demande_usage_unique", { numero: carte.numero })}</span>
        <span>{t("exploitation.carte.empreinte")}{" "}<code>{carte.empreinte_courte}</code></span>
      </div>
      <details className="carte-kikan-technique">
        <summary>{t("exploitation.carte.details_techniques")}</summary>
        <p className="muted carte-kikan-technique-texte">
          {t("exploitation.carte.empreinte_complete")}{" "}<code className="code-coupe">{empreinteLisible(carte.empreinte)}</code>
        </p>
      </details>
    </>
  );
}

function Recu({ carte, recu, moi }) {
  const reference = recu?.reference || carte.reference;
  const lien = lienReference(carte.operation, reference);
  const rapport = recu ? lignesRapport(recu.retires, recu.refuses) : lignesRapport(carte.retires, carte.refuses);
  return (
    <>
      <p><strong>{texteRecu(carte.operation, recu?.resultat || carte.resultat, reference)}</strong>{lien && <> <Link to={lien.to}>{lien.texte}</Link></>}</p>
      {rapport.length > 0 && <ul>{rapport.map((ligne) => <li key={ligne}>{ligne}</li>)}</ul>}
      <dl className="carte-kikan-dl">
        <dt className="muted">{t("exploitation.carte.valide_par")}</dt><dd>{t("exploitation.carte.valide_par_detail", { compte: recu?.valide_par || moi, date: formaterDateHeure(recu?.valide_le || carte.termine_le) })}</dd>
        <dt className="muted">{t("exploitation.carte.propose_par")}</dt><dd>{carte.propose_par || "-"}</dd>
      </dl>
      <p className="muted note-petite">{t("exploitation.carte.note_recu")}</p>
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
      title: t("exploitation.carte.refuser_titre"),
      message: t("exploitation.carte.refuser_msg"),
      details: (
        <label className="carte-kikan-case">
          <input type="checkbox" onChange={(e) => { choix.signaler = e.target.checked; }} />
          <span>{t("exploitation.carte.non_demande")}<br /><span className="muted note-petite">{aideSignaler()}</span></span>
        </label>
      ),
      confirmLabel: t("exploitation.carte.refuser_confirmer"),
      danger: true,
    });
    if (!ok || verrou.current) return;
    verrou.current = true;
    setMessage(null);
    try {
      setCarte(await api.post(`/confirmations/${carte.id}/refuser`, { signaler: choix.signaler }));
      notify.ok(choix.signaler ? t("exploitation.carte.notif_refusee_signalee") : t("exploitation.carte.notif_refusee"));
    } catch (e) {
      await apresRefusServeur(e);
    } finally {
      verrou.current = false;
      rechargerCompteurs(true);
    }
  };

  const etat = etatCarte(statut, carte.motif);
  const restantes = secondesRestantes(carte.expire_le, maintenant);
  const imminent = restantes <= ALERTE_SECONDES;
  const classe = statut === "en_attente" ? "carte-kikan" : statut === "validee" ? "carte-kikan validee" : "carte-kikan terminee";
  return (
    <section className={classe} aria-labelledby={`carte-${carte.id}`} data-statut={statut}>
      <div className="carte-kikan-bandeau">
        <span id={`carte-${carte.id}`}>{t("exploitation.carte.bandeau_titre", { libelle: carte.libelle })}</span>
        <span className={etat.classe}>{etat.titre}</span>
      </div>
      <div className="carte-kikan-corps">
        {message && <p className="note-err" role="alert">{message}</p>}
        <p className="muted sans-marge-haut">
          {t("exploitation.carte.propose_par")}{" "}<strong><bdi>{carte.propose_par || t("exploitation.carte.un_assistant")}</bdi></strong>{t("exploitation.carte.agit_pour_vous", { compte: user.username })}
          {carte.entite ? <>{t("exploitation.carte.entite_prefixe")}{" "}<strong><bdi>{carte.entite}</bdi></strong></> : null}{t("exploitation.carte.prepare_a", { heure: heure(carte.cree_le) })}
        </p>
        {statut === "en_attente" && (
          <>
            <Recapitulatif recapitulatif={carte.recapitulatif} operation={carte.operation} />
            <div className="row carte-kikan-actions">
              <button type="button" onClick={valider} disabled={enCours}>{enCours ? t("exploitation.carte.validation_en_cours") : libelleBouton(carte.operation)}</button>
              <button type="button" className="ghost" onClick={refuser} disabled={enCours}>{t("exploitation.carte.refuser")}</button>
              <span className={imminent ? "compte-rebours alerte" : "compte-rebours"} aria-live="off">
                {t("exploitation.carte.expire_dans", { temps: compteARebours(restantes) })}{imminent ? ` ${t("exploitation.carte.imminent")}` : ""}
              </span>
            </div>
            <p className="muted note-petite">{t("exploitation.carte.note_exactitude")}</p>
          </>
        )}
        {statut === "validee" && <Recu carte={carte} recu={recu} moi={user.username} />}
        {statut !== "en_attente" && statut !== "validee" && <p role="status">{etat.texte}</p>}
        <Pied carte={carte} />
      </div>
    </section>
  );
}
