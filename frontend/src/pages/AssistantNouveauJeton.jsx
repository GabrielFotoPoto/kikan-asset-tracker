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
import { api, errorText } from "../api.js";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import PastilleEtat, { IconeEtat } from "../components/charte/PastilleEtat.jsx";
import { compter } from "../format.js";
import { MOTIF_SOURCE_JETON } from "../motifs.js";
import {
  AIDE_ADRESSES, AIDE_ASSISTANT, AIDE_DUREE, AIDE_MODIFICATION, AIDE_SENS_UNIQUE,
  DOMAINES_DROITS, DUREES_PROPOSEES, DUREE_MAX_JOURS, HEBERGEMENTS, MODES, PROFILS_JETON,
  ROLES_DELEGANTS, USAGES, adressesDepuisTexte, appliquerProfilJeton, cartesPermissions,
  cleMode, droitsAttribuables, droitsUtilisables, erreurEtapeJeton, formulaireInitialJeton,
  formulairePourUsage, libelleCaseDroit, libelleRoles, nbDroitsAttribuables,
  simulerActionJeton, verifierPreparationJeton,
} from "../jetons.js";
import CartesPermissionsJeton from "./CartesPermissionsJeton.jsx";

const NB_QUESTIONS = 5;
const ORDRE_PROFILS = ["parc", "rh", "audit", "mesure"];

function ScorePreparation({ verif }) {
  return (
    <div className="k-score-prep">
      <span>Score de préparation</span>
      <svg className="k-jauge" viewBox="0 0 100 8" preserveAspectRatio="none"
           role="img" aria-label={`${verif.score} pour cent`}>
        <rect className="k-jauge-fond" x="0" y="0" width="100" height="8" />
        <rect className="k-jauge-plein" x="0" y="0" width={verif.score} height="8" />
      </svg>
      <strong>{verif.score} %</strong>
      <span className="k-score-mot">{verif.mot}</span>
    </div>
  );
}

export default function AssistantNouveauJeton({ ouverte, entites, onFermer, onCree }) {
  const [form, setForm] = useState(formulaireInitialJeton);
  const [persoOuvert, setPersoOuvert] = useState(false);
  const [simulation, setSimulation] = useState(null);
  const [erreur, setErreur] = useState(null);
  const [enCours, setEnCours] = useState(false);
  const [secret, setSecret] = useState(null);
  const [copie, setCopie] = useState(false);
  const titreEtapeRef = useRef(null);

  const reinitialiser = () => {
    setForm(formulaireInitialJeton());
    setPersoOuvert(false);
    setSimulation(null);
    setErreur(null);
    setEnCours(false);
    setSecret(null);
    setCopie(false);
  };

  useEffect(() => {
    reinitialiser();
  }, [ouverte]);

  const fermer = () => {
    reinitialiser();
    onFermer();
  };

  const rolesActifs = form.usage === "assistant" ? form.roles : null;
  const verif = verifierPreparationJeton(form);
  const attribuables = droitsAttribuables(form.usage, rolesActifs);
  const droitsSelectionnes = droitsUtilisables(form.droits, form.usage, rolesActifs);
  const totalAttribuables = nbDroitsAttribuables(form.usage, rolesActifs);

  const allerEtape = (prochaine) => {
    setErreur(null);
    setSimulation(null);
    setForm((f) => ({ ...f, etape: prochaine }));
    requestAnimationFrame(() => titreEtapeRef.current?.focus());
  };

  const suivant = () => {
    const msg = erreurEtapeJeton(form, form.etape);
    if (msg) {
      setErreur(msg);
      return;
    }
    allerEtape(form.etape + 1);
  };

  const basculerRole = (role) => {
    setErreur(null);
    setForm((f) => {
      const prochainsRoles = f.roles.includes(role)
        ? f.roles.filter((r) => r !== role)
        : [...f.roles, role];
      const prochainsDroits = prochainsRoles.length > 0
        ? droitsUtilisables(f.droits, "assistant", prochainsRoles)
        : f.droits;
      return { ...f, profil: "mesure", roles: prochainsRoles, droits: prochainsDroits };
    });
  };

  const basculerEntite = (id) => {
    setErreur(null);
    setForm((f) => ({
      ...f,
      entites: f.entites.includes(id) ? f.entites.filter((x) => x !== id) : [...f.entites, id],
    }));
  };

  const basculerDroit = (cle) => {
    setErreur(null);
    setPersoOuvert(true);
    setForm((f) => ({
      ...f,
      profil: "mesure",
      droits: f.droits.includes(cle) ? f.droits.filter((x) => x !== cle) : [...f.droits, cle],
    }));
  };

  const creer = async () => {
    if (!verif.requisOk || enCours) return;
    setErreur(null);
    setEnCours(true);
    try {
      const estAssistant = form.usage === "assistant";
      const r = await api.post("/integrations/tokens", {
        nom: form.nom.trim(),
        source: form.source.trim(),
        droits: droitsSelectionnes,
        portee_globale: form.globale,
        mode_strict: estAssistant || Boolean(form.strict),
        entites: form.globale ? [] : form.entites,
        jours: Number(form.jours),
        usage: form.usage,
        roles_delegants: estAssistant ? form.roles : [],
        hebergement: form.hebergement,
        ips_autorisees: adressesDepuisTexte(form.ips),
      });
      setSecret({ nom: r.nom, jeton: r.jeton, usage: r.usage });
      setCopie(false);
      await onCree(r.nom);
    } catch (ex) {
      setErreur(errorText(ex));
    } finally {
      setEnCours(false);
    }
  };

  const copierSecret = async () => {
    if (!secret) return;
    try {
      await navigator.clipboard.writeText(secret.jeton);
      setCopie(true);
    } catch {
      setErreur("Copie automatique indisponible : sélectionnez la clé à la main.");
    }
  };

  const libellePerimetre = form.globale
    ? "Toute l'organisation"
    : (form.entites.map((id) => entites.find((e) => e.id === id)?.nom || `#${id}`).join(", ") || "Aucun");
  const cartes = cartesPermissions(droitsSelectionnes, form.usage, rolesActifs);
  const resSim = simulation ? simulerActionJeton(form, simulation) : null;

  return (
    <Feuille ouverte={ouverte} titre={secret ? "Jeton créé" : "Nouveau jeton"} onFermer={fermer} echapFerme={!secret}>
      <div className="k-assistant-jeton" data-ctrl-entree="non">
        {secret ? (
          <div className="k-pile">
            {secret.usage === "assistant" && (
              <p className="k-bandeau-etat">
                <PastilleEtat genre="confirm">Nécessite votre confirmation</PastilleEtat>
                <span>Toute écriture de cet assistant passera par une carte de confirmation que vous validez.</span>
              </p>
            )}
            <div className="k-encadre" role="alert">
              <p>
                <strong>Copiez la clé maintenant :</strong> elle ne sera <strong>plus jamais affichée</strong> (Kikan n'en
                conserve que l'empreinte SHA-256).
              </p>
            </div>
            <p className="k-aide">Clé du jeton « {secret.nom} »</p>
            <p><code className="k-id k-coupe k-jeton k-secret-affiche">{secret.jeton}</code></p>
            {erreur && <p className="k-encadre danger" role="alert">{erreur}</p>}
            <div className="k-rangee k-assist-pied">
              <Bouton onClick={copierSecret}>{copie ? "Copié" : "Copier la clé"}</Bouton>
              <Bouton variante="principal" onClick={fermer}>J'ai noté le jeton, fermer</Bouton>
            </div>
          </div>
        ) : (
          <>
            <div className="k-assist-tete">
              <div className="k-assist-ligne">
                <p className="k-assist-sous">
                  {form.etape <= NB_QUESTIONS ? `Question ${form.etape} sur ${NB_QUESTIONS}` : "Vérification"}
                </p>
                <Bouton petit variante="discret" onClick={fermer}>Fermer sans créer</Bouton>
              </div>
              <ol className="k-assist-pas" aria-hidden="true">
                {[1, 2, 3, 4, 5, 6].map((i) => (
                  <li key={i} data-fait={i < form.etape ? "1" : "0"} data-courant={i === form.etape ? "1" : "0"} />
                ))}
              </ol>
              <ScorePreparation verif={verif} />
            </div>

            {erreur && <p className="k-encadre danger" role="alert">{erreur}</p>}

            {form.etape === 1 && (
              <div className="k-pile">
                <div>
                  <h3 ref={titreEtapeRef} tabIndex={-1} className="k-q-titre">1. Quel rôle voulez-vous lui donner ?</h3>
                  <p className="k-aide">Choisissez un profil prédéfini. Vous pourrez ajuster chaque droit à la question 3.</p>
                </div>
                <div className="k-grille-form">
                  <Champ
                    libelle="Nom du jeton"
                    value={form.nom}
                    minLength={3}
                    maxLength={60}
                    placeholder="ex. Assistant parc - atelier"
                    aide="Visible dans le journal d'audit et sur les cartes de confirmation."
                    onChange={(e) => { setErreur(null); setForm({ ...form, nom: e.target.value }); }}
                  />
                  <Champ
                    libelle="Système d'origine (identifiant court)"
                    value={form.source}
                    pattern={MOTIF_SOURCE_JETON}
                    aide="Minuscules, chiffres ou tirets (ex. api, glpi, ia-locale)."
                    onChange={(e) => { setErreur(null); setForm({ ...form, source: e.target.value }); }}
                  />
                </div>
                <fieldset className="k-groupe-cases">
                  <legend>Profil</legend>
                  <div className="k-choix-cartes">
                    {ORDRE_PROFILS.map((cle) => {
                      const p = PROFILS_JETON[cle];
                      const nb = p.droits.length;
                      return (
                        <label key={cle} className="k-carte-radio">
                          <input
                            type="radio"
                            name="jt-profil"
                            value={cle}
                            checked={form.profil === cle}
                            onChange={() => { setErreur(null); setForm(appliquerProfilJeton(form, cle)); }}
                          />
                          <span className="k-carte-radio-corps">
                            <strong>{p.titre}</strong>
                            <span className="k-carte-radio-aide">{p.description}</span>
                            <span className="k-carte-radio-meta">{cle === "mesure" ? "À définir" : compter(nb, "droit")}</span>
                          </span>
                        </label>
                      );
                    })}
                  </div>
                </fieldset>
                <fieldset className="k-groupe-cases">
                  <legend>Usage du jeton</legend>
                  <div className="k-choix-cartes">
                    {["assistant", "outil"].map((u) => (
                      <label key={u} className="k-carte-radio">
                        <input
                          type="radio"
                          name="jt-usage"
                          value={u}
                          checked={form.usage === u}
                          onChange={() => { setErreur(null); setForm(formulairePourUsage(form, u)); }}
                        />
                        <span className="k-carte-radio-corps">
                          <strong>{USAGES[u].titre}</strong>
                          <span className="k-carte-radio-aide">{USAGES[u].aide}</span>
                        </span>
                      </label>
                    ))}
                  </div>
                  {form.usage === "assistant" && (
                    <div className="k-pile k-serre k-espace-haut">
                      <p className="k-aide">Personnes qui peuvent confier une conversation à cet assistant :</p>
                      {ROLES_DELEGANTS.map(([r, l]) => (
                        <label key={r} className="k-case">
                          <input type="checkbox" checked={form.roles.includes(r)} onChange={() => basculerRole(r)} /> {l}
                        </label>
                      ))}
                    </div>
                  )}
                  <p className="k-aide">{form.usage === "assistant" ? AIDE_ASSISTANT : AIDE_SENS_UNIQUE}</p>
                </fieldset>
              </div>
            )}

            {form.etape === 2 && (
              <div className="k-pile">
                <div>
                  <h3 ref={titreEtapeRef} tabIndex={-1} className="k-q-titre">2. Sur quel périmètre peut-il agir ?</h3>
                  <p className="k-aide">
                    Pour un assistant, seule l'intersection entre ce périmètre et celui de la personne connectée s'applique.
                  </p>
                </div>
                <fieldset className="k-groupe-cases">
                  <legend>Périmètre</legend>
                  <label className="k-case">
                    <input
                      type="checkbox"
                      checked={form.globale}
                      onChange={(e) => {
                        setErreur(null);
                        setForm({ ...form, globale: e.target.checked, entites: e.target.checked ? [] : form.entites });
                      }}
                    />
                    Toute l'organisation
                  </label>
                  {!form.globale && (
                    <ul className="k-liste-cases k-colonnes-cases k-retrait">
                      {entites.map((e) => (
                        <li key={e.id}>
                          <label className="k-case">
                            <input
                              type="checkbox"
                              checked={form.entites.includes(e.id)}
                              onChange={() => basculerEntite(e.id)}
                            />
                            {e.nom}
                          </label>
                        </li>
                      ))}
                    </ul>
                  )}
                </fieldset>
              </div>
            )}

            {form.etape === 3 && (
              <div className="k-pile">
                <div>
                  <h3 ref={titreEtapeRef} tabIndex={-1} className="k-q-titre">3. Que peut-il faire ?</h3>
                  <p className="k-aide">
                    Trois cartes résument ses permissions : ce qu'il lit, ce qu'il peut modifier, et ce qui lui est toujours interdit.
                  </p>
                </div>
                <CartesPermissionsJeton droits={droitsSelectionnes} usage={form.usage} roles={rolesActifs} />

                <details className="k-acc-droits" open={persoOuvert}
                         onToggle={(e) => setPersoOuvert(e.currentTarget.open)}>
                  <summary>
                    Personnaliser ({droitsSelectionnes.length} sur {totalAttribuables} droits attribuables)
                  </summary>
                  <div className="k-acc-corps">
                    <p className="k-aide">
                      L'interface ne propose ici que les droits utilisables sur /api/v1 pour cet usage et ces rôles
                      (les droits que /api/v1 refuse en 403 ne sont pas proposés).
                    </p>
                    {DOMAINES_DROITS.map((dom) => {
                      const duDomaine = attribuables.filter((d) => d.domaine === dom.id);
                      if (duDomaine.length === 0) return null;
                      const nbCoches = duDomaine.filter((d) => droitsSelectionnes.includes(d.cle)).length;
                      return (
                        <details key={dom.id} className="k-droits-dom">
                          <summary>
                            <span>{dom.nom}</span>
                            <span className="k-droits-dom-n">{nbCoches} sur {duDomaine.length}</span>
                          </summary>
                          <div className="k-liste-droits">
                            {duDomaine.map((d) => {
                              const court = libelleCaseDroit(d, form.usage);
                              return (
                                <label key={d.cle} className="k-case" title={d.libelle}>
                                  <input
                                    type="checkbox"
                                    checked={droitsSelectionnes.includes(d.cle)}
                                    onChange={() => basculerDroit(d.cle)}
                                  />
                                  <span className="k-pile k-serre">
                                    <span>{court}</span>
                                    {court !== d.libelle && <span className="k-aide">{d.libelle}</span>}
                                  </span>
                                </label>
                              );
                            })}
                          </div>
                        </details>
                      );
                    })}
                  </div>
                </details>

                {form.usage === "outil" ? (
                  <fieldset className="k-groupe-cases">
                    <legend>Valeurs hors référentiel</legend>
                    <div className="k-choix-cartes">
                      {["strict", "souple"].map((m) => (
                        <label key={m} className="k-carte-radio">
                          <input
                            type="radio"
                            name="jt-mode"
                            value={m}
                            checked={cleMode(form.strict) === m}
                            onChange={() => setForm({ ...form, strict: m === "strict" })}
                          />
                          <span className="k-carte-radio-corps">
                            <strong>{MODES[m].titre}</strong>
                            <span className="k-carte-radio-aide">{MODES[m].aide}</span>
                          </span>
                        </label>
                      ))}
                    </div>
                    <p className="k-aide">{AIDE_MODIFICATION}</p>
                  </fieldset>
                ) : (
                  <p className="k-aide">
                    <strong>Valeurs hors référentiel :</strong> le mode strict est imposé à tout assistant (aucune valeur
                    inconnue n'est ajoutée aux listes).
                  </p>
                )}
              </div>
            )}

            {form.etape === 4 && (
              <div className="k-pile">
                <div>
                  <h3 ref={titreEtapeRef} tabIndex={-1} className="k-q-titre">4. Où est-il hébergé ?</h3>
                  <p className="k-aide">
                    Un assistant ou outil hébergé hors de votre réseau peut recevoir des données de salariés : le DPO doit alors donner son avis.
                  </p>
                </div>
                <fieldset className="k-groupe-cases">
                  <legend>Hébergement</legend>
                  <div className="k-choix-cartes">
                    {["local", "externe"].map((h) => (
                      <label key={h} className="k-carte-radio">
                        <input
                          type="radio"
                          name="jt-hebergement"
                          value={h}
                          checked={form.hebergement === h}
                          onChange={() => { setErreur(null); setForm({ ...form, hebergement: h }); }}
                        />
                        <span className="k-carte-radio-corps">
                          <strong>{HEBERGEMENTS[h].titre}</strong>
                          <span className="k-carte-radio-aide">{HEBERGEMENTS[h].aide}</span>
                        </span>
                      </label>
                    ))}
                  </div>
                </fieldset>
                {form.hebergement === "externe" && (
                  <div className="k-encadre attention" role="note">
                    <p>
                      <strong>Avis du DPO nécessaire.</strong> Les données de salariés pourraient quitter votre réseau.
                      Conservez la décision dans le registre des traitements avant d'activer ce jeton.
                    </p>
                  </div>
                )}
                <Champ
                  libelle={form.hebergement === "local" ? "Adresses autorisées (CIDR, obligatoire)" : "Adresses autorisées (CIDR, facultatif)"}
                  value={form.ips}
                  maxLength={1000}
                  placeholder="ex. 192.0.2.10, 192.0.2.0/28"
                  aide={AIDE_ADRESSES}
                  onChange={(e) => { setErreur(null); setForm({ ...form, ips: e.target.value }); }}
                />
              </div>
            )}

            {form.etape === 5 && (
              <div className="k-pile">
                <div>
                  <h3 ref={titreEtapeRef} tabIndex={-1} className="k-q-titre">5. Combien de temps doit-il fonctionner ?</h3>
                  <p className="k-aide">Une durée courte limite les conséquences d'une clé perdue.</p>
                </div>
                <fieldset className="k-groupe-cases">
                  <legend>Durée de validité</legend>
                  <div className="k-choix-cartes">
                    {DUREES_PROPOSEES.map((d) => (
                      <label key={d.cle} className="k-carte-radio">
                        <input
                          type="radio"
                          name="jt-duree"
                          value={d.cle}
                          checked={form.dureeChoix === d.cle}
                          onChange={() => {
                            setErreur(null);
                            setForm({ ...form, dureeChoix: d.cle, jours: d.jours ?? form.jours });
                          }}
                        />
                        <span className="k-carte-radio-corps">
                          <strong>{d.titre}</strong>
                          <span className="k-carte-radio-aide">{d.aide}</span>
                        </span>
                      </label>
                    ))}
                  </div>
                </fieldset>
                {form.dureeChoix === "autre" && (
                  <Champ
                    libelle={`Nombre de jours (1 à ${DUREE_MAX_JOURS})`}
                    type="number"
                    min={1}
                    max={DUREE_MAX_JOURS}
                    value={form.jours}
                    aide={AIDE_DUREE}
                    onChange={(e) => { setErreur(null); setForm({ ...form, jours: e.target.value }); }}
                  />
                )}
                {form.dureeChoix !== "autre" && <p className="k-aide">{AIDE_DUREE}</p>}
              </div>
            )}

            {form.etape === 6 && (
              <div className="k-pile">
                <p className="k-bandeau-etat">
                  <PastilleEtat genre="apercu">Aperçu seulement</PastilleEtat>
                  <span>Rien n'est créé tant que vous n'avez pas validé.</span>
                </p>
                <div>
                  <h3 ref={titreEtapeRef} tabIndex={-1} className="k-q-titre">Vérification avant création</h3>
                  <p className="k-aide">{verif.nbValides} points sur {verif.items.length} sont validés.</p>
                </div>
                <ul className="k-verif-liste">
                  {verif.items.map((item) => (
                    <li key={item.id} data-ok={item.ok ? "1" : "0"}>
                      <IconeEtat nom={item.ok ? "ok" : "info"} />
                      <span>{item.libelle}</span>
                      <span className="k-verif-mot">
                        {item.ok ? "Validé" : item.requis ? "Obligatoire" : "À revoir"}
                      </span>
                    </li>
                  ))}
                </ul>

                <dl className="k-liste-def">
                  <div><dt>Nom et origine</dt><dd>{form.nom.trim()} ({form.source.trim()})</dd></div>
                  <div><dt>Profil</dt><dd>{PROFILS_JETON[form.profil]?.titre || "Sur mesure"}</dd></div>
                  <div>
                    <dt>Usage</dt>
                    <dd>
                      {form.usage === "assistant"
                        ? `Assistant (délégué par : ${libelleRoles(form.roles)})`
                        : `Outil automatique (mode ${cleMode(form.strict)})`}
                    </dd>
                  </div>
                  <div><dt>Périmètre</dt><dd>{libellePerimetre}</dd></div>
                  <div>
                    <dt>Droits</dt>
                    <dd>
                      {compter(cartes.lecture.total, "droit")} en lecture, {compter(cartes.action.total, "droit")} {form.usage === "assistant" ? "avec confirmation" : "en écriture"}
                    </dd>
                  </div>
                  <div>
                    <dt>Hébergement</dt>
                    <dd>
                      {form.hebergement === "local"
                        ? `En local (${adressesDepuisTexte(form.ips).join(", ")})`
                        : (adressesDepuisTexte(form.ips).length
                          ? `Externe, limité à ${adressesDepuisTexte(form.ips).join(", ")}`
                          : "Externe (avis du DPO requis)")}
                    </dd>
                  </div>
                  <div><dt>Durée</dt><dd>{compter(Number(form.jours), "jour")}</dd></div>
                </dl>

                <div className="k-pile k-serre">
                  <h4 className="k-q-sous-titre">Essayer avant de créer</h4>
                  <div className="k-rangee">
                    <Bouton onClick={() => setSimulation("permis")}>
                      <IconeEtat nom="fiole" /> Simuler une action permise
                    </Bouton>
                    <Bouton onClick={() => setSimulation("interdit")}>
                      Simuler une action interdite
                    </Bouton>
                  </div>
                  {resSim && (
                    <div className="k-sim-resultat" role="region" aria-label="Résultat de la simulation">
                      <div className="k-sim-chips">
                        {resSim.pastilles.map((p) => (
                          <PastilleEtat key={p.texte} genre={p.genre}>{p.texte}</PastilleEtat>
                        ))}
                      </div>
                      {resSim.action && (
                        <p>
                          Demande testée : <strong>{resSim.action}</strong> ({resSim.domaine}).
                        </p>
                      )}
                      <p>{resSim.message}</p>
                    </div>
                  )}
                </div>
              </div>
            )}

            <div className="k-rangee k-assist-pied">
              {form.etape > 1 && (
                <Bouton onClick={() => allerEtape(form.etape - 1)}>Précédent</Bouton>
              )}
              {form.etape <= NB_QUESTIONS ? (
                <Bouton variante="principal" onClick={suivant}>
                  {form.etape === NB_QUESTIONS ? "Vérifier" : "Suivant"}
                </Bouton>
              ) : (
                <Bouton variante="principal" disabled={!verif.requisOk || enCours} onClick={creer}>
                  Créer le jeton
                </Bouton>
              )}
            </div>
          </>
        )}
      </div>
    </Feuille>
  );
}
