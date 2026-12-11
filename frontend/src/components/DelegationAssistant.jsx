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

import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorText } from "../api.js";
import { heure, secondesRestantes } from "../confirmations.js";
import {
  AVERTISSEMENT_ECRAN, DUREE_DELEGATION_MIN, MESSAGE_AUCUN_ASSISTANT, MESSAGE_INDISPONIBLE, PROCHE_SECONDES,
  RELECTURE_DELEGATIONS_MS, choixApresRelecture, creerGardeLectures, finsAuRechargement, limiteeParLaSession, messageFin, partRestante, phraseSeuil, rapprocher, seuilFranchi, tempsRestant,
} from "../delegation.js";
import Bouton from "./charte/Bouton.jsx";

// Bloc "Votre assistant" de la page "A valider" (issue #486, option A) : confier la conversation a un assistant, voir le code
// UNE SEULE FOIS, suivre le temps restant, mettre fin.
//
// Le code de delegation (secret) ne vit que dans l'etat `code` de ce composant : jamais dans l'adresse de la page, le stockage
// du navigateur, un journal ou une notification. Il disparait au masquage, au changement de page, au rechargement et quand la
// page est mise en cache d'historique (pagehide). Le serveur ne le renvoie jamais : les lectures ne donnent que l'assistant et
// l'heure de fin.

const heureMinute = (valeur) => heure(valeur).slice(0, 5);

function Message({ ton = "", titre, children, ...reste }) {
  return (
    <div className={`k-encadre k-deleg-msg ${ton}`.trim()} {...reste}>
      <div><strong className="k-deleg-msg-titre">{titre}</strong>{children}</div>
    </div>
  );
}

export default function DelegationAssistant({ enAttente = 0, surChangement }) {
  const [assistants, setAssistants] = useState(null);
  const [delegations, setDelegations] = useState(null);
  const [erreurLecture, setErreurLecture] = useState(null);
  const [erreurAssistants, setErreurAssistants] = useState(null);
  const [etape, setEtape] = useState("repos");       // repos | choix
  const [choix, setChoix] = useState(null);
  const [envoi, setEnvoi] = useState(false);
  const [refus, setRefus] = useState(false);
  const [erreurOuverture, setErreurOuverture] = useState(null);
  const [code, setCode] = useState(null);            // { valeur, nom, expireLe, delegationId, session }
  const [codeMasque, setCodeMasque] = useState(false);
  const [statutCopie, setStatutCopie] = useState("");
  const [fins, setFins] = useState([]);
  const [finEnAttente, setFinEnAttente] = useState(null);
  const [erreurFin, setErreurFin] = useState(null);
  const [annonce, setAnnonce] = useState("");
  const [maintenant, setMaintenant] = useState(Date.now());

  const vues = useRef([]);                           // dernieres delegations lues, pour reperer celles qui ont pris fin
  const finsDemandees = useRef(new Set());
  const secondesPrecedentes = useRef(new Map());
  const echeancesLues = useRef(new Set());
  const champCode = useRef(null);
  const titreMasque = useRef(null);
  const premierChoix = useRef(null);
  const boutonsFin = useRef(new Map());
  const boutonConfirmerFin = useRef(null);
  const titresFin = useRef(new Map());
  const [cleAFocaliser, setCleAFocaliser] = useState(null);
  const [boutonFinAFocaliser, setBoutonFinAFocaliser] = useState(null);
  const vivant = useRef(true);
  const garde = useRef(creerGardeLectures());
  const assistantsLus = useRef(false);
  const finsRechargeesLues = useRef(false);
  const generations = useRef(0);                     // une nouvelle delegation efface les fins : une lecture plus ancienne ne les remet pas

  useEffect(() => { vivant.current = true; return () => { vivant.current = false; }; }, []);

  const lireAssistants = useCallback(() => api.get("/delegations/assistants")
    .then((l) => {
      if (!vivant.current) return;
      assistantsLus.current = true;
      setAssistants(l);
      setChoix((actuel) => choixApresRelecture(actuel, l));
      setErreurAssistants(null);
    })
    .catch((e) => {
      if (!vivant.current) return;
      assistantsLus.current = false;   // relue a la relecture suivante, jusqu'a ce qu'elle aboutisse
      setErreurAssistants(errorText(e));
    }), []);

  const lireDelegations = useCallback(() => {
    const numero = garde.current.debut();
    return api.get("/delegations").then((lues) => {
      if (!vivant.current || !garde.current.accepter(numero)) return;
      const terminees = rapprocher(vues.current, lues, finsDemandees.current, Date.now());
      vues.current = lues;
      setDelegations(lues);
      setErreurLecture(null);
      if (!finsRechargeesLues.current) {
        // Premiere lecture de la page (ouverture ou rechargement) : les fins des dernieres minutes, avec le motif du serveur.
        finsRechargeesLues.current = true;
        const generation = generations.current;
        api.get("/delegations/terminees").then((t) => {
          if (!vivant.current || generation !== generations.current) return;
          const apresRechargement = finsAuRechargement(t, vues.current);
          setFins((anciennes) => (anciennes.length ? anciennes : apresRechargement));
        }).catch(() => { finsRechargeesLues.current = false; });   // relue a la relecture suivante
      }
      if (terminees.length) {
        terminees.forEach((f) => finsDemandees.current.delete(f.cle));
        // Un code dont la delegation a pris fin ne sert plus a rien : il quitte l'ecran.
        setCode((c) => (c && terminees.some((f) => f.cle === c.delegationId) ? null : c));
        setCodeMasque(false);
        setFins((anciennes) => [...terminees, ...anciennes.filter((a) => !terminees.some((t) => t.cle === a.cle))]);
        surChangement?.();
      }
    }).catch((e) => { if (vivant.current && !garde.current.perimee(numero)) setErreurLecture(errorText(e)); });
  }, [surChangement]);

  // Lecture a l'ouverture, puis relecture reguliere et au retour sur l'onglet (une delegation coupee par Kikan se voit ainsi).
  // La liste des assistants est relue tant qu'elle n'a pas pu etre lue une premiere fois.
  useEffect(() => {
    const relire = () => {
      lireDelegations();
      if (!assistantsLus.current) lireAssistants();
    };
    relire();
    const relecture = setInterval(relire, RELECTURE_DELEGATIONS_MS);
    const auRetour = () => { if (document.visibilityState === "visible") relire(); };
    document.addEventListener("visibilitychange", auRetour);
    return () => { clearInterval(relecture); document.removeEventListener("visibilitychange", auRetour); };
  }, [lireAssistants, lireDelegations]);

  // Le code ne survit pas a la mise en cache de la page par le navigateur (retour arriere apres un rechargement).
  useEffect(() => {
    const effacer = () => {
      if (champCode.current) champCode.current.value = "";   // tout de suite : le rendu React peut arriver apres le gel de la page
      setCode(null);
    };
    window.addEventListener("pagehide", effacer);
    return () => window.removeEventListener("pagehide", effacer);
  }, []);

  // Horloge : une fois par seconde tant qu'il y a quelque chose a compter.
  const acompter = Boolean(code) || (delegations || []).length > 0;
  useEffect(() => {
    if (!acompter) return undefined;
    const horloge = setInterval(() => setMaintenant(Date.now()), 1000);
    return () => clearInterval(horloge);
  }, [acompter]);

  // Annonces aux seuils 10, 5 et 1 minute (une phrase, zone polie) et relecture des l'heure de fin atteinte.
  useEffect(() => {
    (delegations || []).forEach((d) => {
      const restantes = secondesRestantes(d.expire_le, maintenant);
      const minutes = seuilFranchi(secondesPrecedentes.current.get(d.id) ?? null, restantes);
      secondesPrecedentes.current.set(d.id, restantes);
      if (minutes) setAnnonce(phraseSeuil(minutes, d.assistant.nom));
      if (restantes === 0 && !echeancesLues.current.has(d.id)) {
        echeancesLues.current.add(d.id);
        lireDelegations();
      }
    });
  }, [maintenant, delegations, lireDelegations]);

  // Focus : champ du code a son apparition, message "Code masque", puis element utile apres une fin demandee.
  useEffect(() => {
    if (!code || !champCode.current) return;
    champCode.current.focus();
    champCode.current.select();
  }, [code?.delegationId]);
  useEffect(() => { if (codeMasque) titreMasque.current?.focus(); }, [codeMasque]);
  useEffect(() => { if (etape === "choix") premierChoix.current?.focus(); }, [etape]);
  useEffect(() => { if (refus) premierChoix.current?.focus(); }, [refus, assistants]);   // apres un refus, sur la liste relue
  useEffect(() => { if (finEnAttente !== null) boutonConfirmerFin.current?.focus(); }, [finEnAttente]);
  useEffect(() => {
    if (boutonFinAFocaliser === null) return;
    boutonsFin.current.get(boutonFinAFocaliser)?.focus();
    setBoutonFinAFocaliser(null);
  }, [boutonFinAFocaliser, finEnAttente]);
  useEffect(() => {
    if (cleAFocaliser === null) return;
    titresFin.current.get(cleAFocaliser)?.focus();
    setCleAFocaliser(null);
  }, [cleAFocaliser, fins]);

  const ouvrirChoix = () => {
    setCodeMasque(false);
    setRefus(false);
    setErreurOuverture(null);
    setChoix((actuel) => (assistants || []).find((a) => a.id === actuel)?.id ?? (assistants || [])[0]?.id ?? null);
    setEtape("choix");
  };

  const generer = async (evenement) => {
    evenement.preventDefault();
    if (choix === null || envoi) return;
    setEnvoi(true);
    setRefus(false);
    setErreurOuverture(null);
    generations.current += 1;
    try {
      const assistantChoisi = (assistants || []).find((a) => a.id === choix);
      const r = await garde.current.pendant(async () => {
        const reponse = await api.post("/delegations", { token_id: choix });
        // Une nouvelle delegation du meme assistant termine l'ancienne : ce n'est pas une coupure a signaler.
        // La delegation du code est connue des sa creation : sa fin se repere meme si la lecture suivante echoue.
        const nouvelle = { id: reponse.id, assistant: { id: choix, nom: assistantChoisi?.nom || "" }, expire_le: reponse.expire_le };
        vues.current = [...vues.current.filter((d) => d.assistant.id !== choix), nouvelle];
        return reponse;
      });
      if (!vivant.current) return;
      setFins([]);
      setCodeMasque(false);
      setStatutCopie("");
      setCode({ valeur: r.delegation, nom: assistantChoisi?.nom || "", expireLe: r.expire_le, delegationId: r.id,
        session: limiteeParLaSession(r.expire_le, Date.now()) });
      setEtape("repos");
      await lireDelegations();
      surChangement?.();
    } catch (ex) {
      if (ex.status === 404) {
        setRefus(true);
        lireAssistants();
      } else {
        setErreurOuverture(errorText(ex));
      }
    } finally {
      if (vivant.current) setEnvoi(false);
    }
  };

  const copier = async () => {
    try {
      await navigator.clipboard.writeText(code.valeur);
      setStatutCopie("Code copié. Collez-le dans votre assistant.");
    } catch {
      champCode.current?.focus();
      champCode.current?.select();
      setStatutCopie("La copie automatique n'a pas abouti : le code est sélectionné, faites Ctrl+C.");
    }
  };

  const masquer = () => {
    setCode(null);
    setStatutCopie("");
    setCodeMasque(true);
  };

  const confirmerFin = async (d) => {
    setErreurFin(null);
    finsDemandees.current.add(d.id);
    try {
      await garde.current.pendant(() => api.post(`/delegations/${d.id}/terminer`));
    } catch (ex) {
      if (ex.status !== 404) {
        finsDemandees.current.delete(d.id);
        setErreurFin(errorText(ex));
        return;
      }
    }
    setFinEnAttente(null);
    await lireDelegations();
    setCleAFocaliser(d.id);
  };

  const garder = (id) => {
    setFinEnAttente(null);
    setBoutonFinAFocaliser(id);   // le bouton est recree apres la fermeture de la confirmation : le focus suit le rendu
  };

  const actives = (delegations || [])
    .filter((d) => d.id !== code?.delegationId && secondesRestantes(d.expire_le, maintenant) > 0);
  const aucunAssistant = assistants !== null && assistants.length === 0;

  return (
    <section className="card k-deleg" aria-labelledby="deleg-titre">
      <h2 id="deleg-titre">Votre assistant</h2>
      {erreurLecture && <p className="k-encadre danger" role="alert">{erreurLecture}</p>}
      {erreurAssistants && <p className="k-encadre danger" role="alert">{erreurAssistants}</p>}
      <p className="visually-hidden" role="status" id="deleg-annonce">{annonce}</p>

      {code && (
        <div className="k-pile k-deleg-code" role="group" aria-labelledby="deleg-code-titre">
          <h3 id="deleg-code-titre">Votre code de délégation pour « {code.nom} »</h3>
          <Message ton="attention" titre={AVERTISSEMENT_ECRAN} role="note">
            Ce code donne la main à l'assistant pendant {DUREE_DELEGATION_MIN} minutes au plus. Il n'est affiché <strong>qu'une seule fois</strong> :
            si vous fermez ou rechargez la page, il disparaît et vous devrez en générer un autre.
          </Message>
          <label htmlFor="deleg-code" className="visually-hidden">Code de délégation (à coller dans votre assistant)</label>
          <textarea id="deleg-code" ref={champCode} className="k-deleg-champ" rows={2} readOnly spellCheck={false}
            autoComplete="off" value={code.valeur} />
          <ol className="k-liste-puces">
            <li>Copiez le code.</li>
            <li>Collez-le dans le champ « Code de délégation » de votre assistant.</li>
            <li>Revenez ici : les demandes de l'assistant arrivent plus bas, vous les validez d'un clic.</li>
          </ol>
          <div className="k-rangee">
            <Bouton variante="principal" onClick={copier}>Copier le code</Bouton>
            <Bouton onClick={masquer}>Masquer le code</Bouton>
          </div>
          <p className="visually-hidden" role="status">{statutCopie}</p>
          {statutCopie && <p className="k-aide" aria-hidden="true">{statutCopie}</p>}
          <p className="k-aide">
            Le code expire avec la délégation, à <strong>{heureMinute(code.expireLe)}</strong>
            {code.session ? " (fin de votre session)" : ` (dans ${DUREE_DELEGATION_MIN} minutes)`}. Ni l'adresse de la page, ni le
            stockage du navigateur, ni un journal ne le contiennent : Kikan n'en garde que l'empreinte.
          </p>
        </div>
      )}

      <div role="status">
        {codeMasque && !code && (
          <>
            <h3 ref={titreMasque} tabIndex={-1}>Code masqué</h3>
            <Message ton="ok" titre="Le code n'est plus affiché.">
              Il a été effacé de la page. Pour en obtenir un autre, confiez de nouveau la conversation : l'ancien code cessera de fonctionner.
            </Message>
          </>
        )}
      </div>

      {actives.map((d) => {
        const restantes = secondesRestantes(d.expire_le, maintenant);
        const proche = restantes <= PROCHE_SECONDES;
        const titreId = `deleg-${d.id}`;
        return (
          <article key={d.id} className="k-pile k-deleg-active" aria-labelledby={titreId}>
            <h3 id={titreId}>{d.assistant.nom} <span className="k-badge ok">Délégation active</span></h3>
            <dl className="k-deleg-faits">
              <dt>Agit pour vous jusqu'à</dt><dd><strong>{heureMinute(d.expire_le)}</strong></dd>
              <dt>Temps restant</dt>
              <dd>
                <span className={proche ? "k-deleg-reste proche" : "k-deleg-reste"} role="timer"
                  aria-label={`Temps restant avant la fin de la délégation de ${d.assistant.nom}`}>{tempsRestant(restantes)}</span>
              </dd>
            </dl>
            <progress className={proche ? "k-deleg-barre proche" : "k-deleg-barre"} max={100} value={partRestante(restantes)}
              aria-hidden="true" />
            {proche && (
              <Message ton="attention" titre="Moins de 5 minutes.">
                La délégation se termine bientôt ; les demandes non validées seront annulées. Pour continuer, confiez de nouveau la
                conversation (nouveau code).
              </Message>
            )}
            {enAttente > 0 && (
              <p className="k-aide">
                {enAttente === 1 ? "1 demande en attente de votre clic" : `${enAttente} demandes en attente de votre clic`} dans la liste ci-dessous.
              </p>
            )}
            {finEnAttente === d.id ? (
              <div role="alertdialog" aria-labelledby={`${titreId}-fin-t`} aria-describedby={`${titreId}-fin-d`}>
                <Message ton="danger" titre="Mettre fin à la délégation ?" id={`${titreId}-fin`}>
                  <span id={`${titreId}-fin-d`}>
                    L'assistant ne pourra plus rien lire pour vous et les demandes qu'il a préparées, en attente de votre clic, seront annulées.
                  </span>
                </Message>
                <span id={`${titreId}-fin-t`} className="visually-hidden">Mettre fin à la délégation ?</span>
                <div className="k-rangee">
                  <Bouton variante="danger" ref={boutonConfirmerFin} onClick={() => confirmerFin(d)}>Oui, mettre fin</Bouton>
                  <Bouton onClick={() => garder(d.id)}>Garder la délégation</Bouton>
                </div>
                {erreurFin && <p className="k-encadre danger" role="alert">{erreurFin}</p>}
              </div>
            ) : (
              <div className="k-rangee">
                <Bouton variante="danger-discret" ref={(el) => { if (el) boutonsFin.current.set(d.id, el); }}
                  onClick={() => { setErreurFin(null); setFinEnAttente(d.id); }}>Mettre fin</Bouton>
              </div>
            )}
          </article>
        );
      })}

      <div role="status" className="k-pile">
        {fins.map((f) => {
          const m = messageFin(f);
          return (
            <div key={f.cle}>
              <h3 ref={(el) => { if (el) titresFin.current.set(f.cle, el); }} tabIndex={-1}>
                {f.genre === "coupee" ? "La délégation a été coupée" : "La délégation a pris fin"}
              </h3>
              <Message ton={m.attention ? "attention" : ""} titre={m.titre}>{m.texte}</Message>
            </div>
          );
        })}
      </div>

      {etape === "choix" && (
        <form className="k-pile" onSubmit={generer} aria-labelledby="deleg-choix-titre">
          <h3 id="deleg-choix-titre">Confier la conversation</h3>
          {(assistants || []).length > 0 && (
            <fieldset className="k-deleg-groupe">
              <legend>Choisissez l'assistant</legend>
              {(assistants || []).map((a, i) => (
                <div className="k-deleg-choix" key={a.id}>
                  <input type="radio" name="assistant" id={`deleg-a${a.id}`} checked={choix === a.id}
                    ref={i === 0 ? premierChoix : undefined} onChange={() => setChoix(a.id)} aria-describedby="deleg-droits" />
                  <label htmlFor={`deleg-a${a.id}`}>{a.nom}</label>
                </div>
              ))}
              <p className="k-aide" id="deleg-droits">L'assistant agit avec vos droits, jamais plus.</p>
            </fieldset>
          )}
          {aucunAssistant && <Message titre={MESSAGE_AUCUN_ASSISTANT.titre}>{MESSAGE_AUCUN_ASSISTANT.texte}</Message>}
          {refus && !aucunAssistant && (
            <p className="k-encadre danger k-deleg-msg" role="alert">
              <span><strong className="k-deleg-msg-titre">{MESSAGE_INDISPONIBLE.titre}</strong>{MESSAGE_INDISPONIBLE.texte}</span>
            </p>
          )}
          {erreurOuverture && <p className="k-encadre danger" role="alert">{erreurOuverture}</p>}
          <Message titre="Avant de continuer">
            Durée : <strong>{DUREE_DELEGATION_MIN} minutes au plus</strong>, et jamais au-delà de votre session. La délégation s'arrête à votre
            déconnexion. Si cet assistant avait déjà une délégation ouverte, elle prend fin et son ancien code ne marche plus.
          </Message>
          <div className="k-rangee">
            {!aucunAssistant && <Bouton type="submit" variante="principal" disabled={envoi || choix === null}>Générer le code</Bouton>}
            <Bouton onClick={() => setEtape("repos")}>Annuler</Bouton>
          </div>
        </form>
      )}

      {etape === "repos" && !code && actives.length === 0 && fins.length === 0 && !codeMasque && delegations !== null && !aucunAssistant && (
        <p>Aucun assistant n'agit pour vous en ce moment.</p>
      )}
      {etape === "repos" && aucunAssistant && actives.length === 0 && !code && (
        <Message titre={MESSAGE_AUCUN_ASSISTANT.titre}>{MESSAGE_AUCUN_ASSISTANT.texte}</Message>
      )}
      {etape === "repos" && !code && !aucunAssistant && assistants !== null && (
        <>
          <p className="k-aide">
            Vous confiez votre conversation à un assistant pour {DUREE_DELEGATION_MIN} minutes au plus. Il lit et prépare avec vos droits,
            jamais plus ; chaque écriture attend votre clic ici.
          </p>
          <div className="k-rangee">
            <Bouton variante="principal" onClick={ouvrirChoix}>{fins.length > 0 ? "Confier de nouveau" : "Confier à un assistant"}</Bouton>
          </div>
        </>
      )}
    </section>
  );
}
