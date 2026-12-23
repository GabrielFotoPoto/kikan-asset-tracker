/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

import { useEffect, useRef, useState } from "react";
import { api, errorText } from "../api.js";
import { formaterDateHeure } from "../format.js";
import { t } from "../i18n.js";
import { champsProposes, etatProposition, raisonSansPoint, securiteProposee, titreRetablissable, valeursVues } from "../propositionIa.js";
import Bouton from "./charte/Bouton.jsx";

// Proposition de l'IA locale sur un ticket : rien ne change sans un geste ici. Apres chaque decision, le focus va au titre
// de ce qui remplace la carte, puisque le bouton actionne a disparu.
export default function PropositionIa({ ticket, onDecide, onVersSecurite }) {
  // Cases decochees, liees a la version montree : une proposition remplacee repart toutes cases cochees.
  const [choix, setChoix] = useState({ version: null, ecartes: [] });
  const [envoi, setEnvoi] = useState(false);
  const [refus, setRefus] = useState(null);
  const [annonce, setAnnonce] = useState("");
  const [aCibler, setACibler] = useState(false);
  const titre = useRef(null);
  const etat = etatProposition(ticket);
  const p = ticket.proposition_ia;

  useEffect(() => {
    if (!aCibler || envoi) return;
    titre.current?.focus();
    setACibler(false);
  }, [aCibler, envoi]);

  const decider = async (action, corps, message) => {
    setEnvoi(true); setRefus(null); setAnnonce("");
    try {
      await api.post(`/tickets/${ticket.id}/proposition/${action}`, { version: p.version, ...corps });
      await onDecide();
      setAnnonce(message);
      setACibler(true);
    } catch (e) {
      setRefus(t("tickets.proposition.refus", { raison: raisonSansPoint(errorText(e)) }));
      await onDecide();
    } finally {
      setEnvoi(false);
    }
  };

  const ecartes = choix.version === p?.version ? choix.ecartes : [];
  const cocher = (champ, coche) => setChoix({ version: p.version, ecartes: coche ? ecartes.filter((c) => c !== champ) : [...ecartes, champ] });
  const champs = etat === "a_verifier" ? champsProposes(ticket) : [];
  const coches = champs.map((c) => c.champ).filter((c) => !ecartes.includes(c));
  const qui = () => ({ nom: p.traitee_par || t("tickets.proposition.compte_supprime"), date: formaterDateHeure(p.traitee_le) });

  return (
    <div className="k-proposition-zone">
      {refus && <p className="k-encadre danger k-encadre-ticket" role="alert">{refus}</p>}

      {etat === "a_verifier" && (
        <section className="k-proposition" aria-labelledby="titre-proposition">
          <h2 id="titre-proposition" ref={titre} tabIndex={-1} className="k-titre-encadre">{t("tickets.proposition.titre")}</h2>
          <p className="k-aide">{t("tickets.proposition.aide")}</p>
          {securiteProposee(ticket) && (
            <div className="k-encadre attention">
              <p className="k-texte-encadre"><strong>{t("tickets.proposition.securite", { nature: securiteProposee(ticket) })}</strong> {t("tickets.proposition.securite_aide")}</p>
              <Bouton petit onClick={onVersSecurite}>{t("tickets.proposition.vers_securite")}</Bouton>
            </div>
          )}
          {champs.length > 0 && (
            <ul className="k-proposition-champs">
              {champs.map(({ champ, actuel, propose }) => (
                <li key={champ}>
                  <label>
                    <input type="checkbox" checked={coches.includes(champ)}
                           onChange={(e) => cocher(champ, e.target.checked)} />
                    <span className="k-aide">{t(`tickets.proposition.champ_${champ}`)}</span>
                    <span className="k-proposition-valeurs">
                      {actuel || t("tickets.proposition.sans_titre")}
                      <span aria-hidden="true"> → </span><span className="visually-hidden">{t("tickets.proposition.devient")}</span>
                      <strong>{propose}</strong>
                      {actuel === propose && <span className="k-aide"> {t("tickets.proposition.fixe_echeance")}</span>}
                    </span>
                  </label>
                </li>
              ))}
            </ul>
          )}
          <div className="k-rangee">
            {champs.length > 0 && (
              <Bouton variante="principal" disabled={envoi || coches.length === 0}
                      onClick={() => decider("appliquer", { champs: valeursVues(ticket, coches) }, t("tickets.proposition.msg_appliquee"))}>
                {t("tickets.proposition.appliquer")}
              </Bouton>
            )}
            <Bouton disabled={envoi} onClick={() => decider("ecarter", {}, "")}>{t("tickets.proposition.ecarter")}</Bouton>
          </div>
        </section>
      )}

      {etat === "appliquee" && (
        <section className="card k-pile k-encadre-ticket" aria-labelledby="titre-proposition">
          <h2 id="titre-proposition" ref={titre} tabIndex={-1} className="k-titre-encadre">{t("tickets.proposition.titre_appliquee")}</h2>
          <p>
            {t("tickets.proposition.appliquee_par", qui())}
            {p.champs_appliques.length > 0 && t("tickets.proposition.champs_appliques", {
              champs: p.champs_appliques.map((c) => t(`tickets.proposition.champ_${c}`).toLowerCase()).join(", "),
            })}
          </p>
          {p.champs_appliques.includes("titre") && (
            <p className="k-aide">{t("tickets.proposition.ancien_titre", { titre: p.titre_precedent || t("tickets.proposition.sans_titre") })}</p>
          )}
          {titreRetablissable(ticket) && (
            <div className="k-rangee">
              <Bouton disabled={envoi} onClick={() => decider("retablir-titre", {}, t("tickets.proposition.msg_retabli"))}>
                {t("tickets.proposition.retablir")}
              </Bouton>
            </div>
          )}
        </section>
      )}

      {etat === "ecartee" && (
        <p ref={titre} tabIndex={-1} className="k-encadre neutre k-encadre-ticket">{t("tickets.proposition.ecartee_par", qui())}</p>
      )}
      {etat === "indisponible" && <p className="k-encadre neutre k-encadre-ticket">{t("tickets.proposition.indisponible")}</p>}

      <p className="visually-hidden" role="status">{annonce}</p>
    </div>
  );
}
