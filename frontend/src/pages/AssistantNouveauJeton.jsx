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
import { t, tn } from "../i18n.js";
import { MOTIF_SOURCE_JETON } from "../motifs.js";
import {
  DUREE_MAX_JOURS, adressesDepuisTexte, aideAdresses, aideAssistant, aideDuree, aideModification,
  aideSensUnique, appliquerProfilJeton, cartesPermissions, cleMode, domainesDroits, droitLibelle,
  droitsAttribuables, droitsUtilisables, dureesProposees, erreurEtapeJeton, formulaireInitialJeton,
  formulairePourUsage, hebergementJeton, libelleCaseDroit, libelleRoles, modeJeton, nbDroitsAttribuables,
  profilJeton, rolesDelegants, simulerActionJeton, usageJeton, verifierPreparationJeton,
} from "../jetons.js";
import CartesPermissionsJeton from "./CartesPermissionsJeton.jsx";

const NB_QUESTIONS = 5;
const ORDRE_PROFILS = ["parc", "rh", "audit", "mesure"];

function ScorePreparation({ verif }) {
  return (
    <div className="k-score-prep">
      <span>{t("jetons.assistant.score_titre")}</span>
      <svg className="k-jauge" viewBox="0 0 100 8" preserveAspectRatio="none"
           role="img" aria-label={t("jetons.assistant.score_aria", { score: verif.score })}>
        <rect className="k-jauge-fond" x="0" y="0" width="100" height="8" />
        <rect className="k-jauge-plein" x="0" y="0" width={verif.score} height="8" />
      </svg>
      <strong>{verif.score} %</strong>
      <span className="k-score-mot">{verif.mot}</span>
    </div>
  );
}

export default function AssistantNouveauJeton({ ouverte, entites, durees = null, onFermer, onCree }) {
  const maxJours = durees?.jeton_duree_max_jours ?? DUREE_MAX_JOURS;
  const [form, setForm] = useState(() => formulaireInitialJeton(durees));
  const [persoOuvert, setPersoOuvert] = useState(false);
  const [simulation, setSimulation] = useState(null);
  const [erreur, setErreur] = useState(null);
  const [enCours, setEnCours] = useState(false);
  const [secret, setSecret] = useState(null);
  const [copie, setCopie] = useState(false);
  const titreEtapeRef = useRef(null);

  const reinitialiser = () => {
    setForm(formulaireInitialJeton(durees));
    setPersoOuvert(false);
    setSimulation(null);
    setErreur(null);
    setEnCours(false);
    setSecret(null);
    setCopie(false);
  };

  useEffect(() => {
    reinitialiser();
  }, [ouverte, durees?.jeton_duree_defaut_jours, durees?.jeton_duree_max_jours]);

  const fermer = () => {
    reinitialiser();
    onFermer();
  };

  const rolesActifs = form.usage === "assistant" ? form.roles : null;
  const verif = verifierPreparationJeton(form, durees);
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
    const msg = erreurEtapeJeton(form, form.etape, durees);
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
      setErreur(t("jetons.assistant.copie_indisponible"));
    }
  };

  const libellePerimetre = form.globale
    ? t("jetons.liste.toute_organisation")
    : (form.entites.map((id) => entites.find((e) => e.id === id)?.nom || `#${id}`).join(", ") || t("jetons.assistant.aucun_perimetre"));
  const cartes = cartesPermissions(droitsSelectionnes, form.usage, rolesActifs);
  const resSim = simulation ? simulerActionJeton(form, simulation, durees) : null;

  return (
    <Feuille ouverte={ouverte} titre={secret ? t("jetons.assistant.titre_cree") : t("jetons.assistant.titre_nouveau")} onFermer={fermer} echapFerme={!secret}>
      <div className="k-assistant-jeton" data-ctrl-entree="non">
        {secret ? (
          <div className="k-pile">
            {secret.usage === "assistant" && (
              <p className="k-bandeau-etat">
                <PastilleEtat genre="confirm">{t("jetons.liste.bandeau_confirm")}</PastilleEtat>
                <span>{t("jetons.assistant.bandeau_cree")}</span>
              </p>
            )}
            <div className="k-encadre" role="alert">
              <p>
                <strong>{t("jetons.assistant.copiez_cle_1")}</strong>{t("jetons.assistant.copiez_cle_2")}<strong>{t("jetons.assistant.copiez_cle_3")}</strong>{t("jetons.assistant.copiez_cle_4")}
              </p>
            </div>
            <p className="k-aide">{t("jetons.assistant.cle_de", { nom: secret.nom })}</p>
            <p><code className="k-id k-coupe k-jeton k-secret-affiche">{secret.jeton}</code></p>
            {erreur && <p className="k-encadre danger" role="alert">{erreur}</p>}
            <div className="k-rangee k-assist-pied">
              <Bouton onClick={copierSecret}>{copie ? t("jetons.assistant.copie") : t("jetons.assistant.copier")}</Bouton>
              <Bouton variante="principal" onClick={fermer}>{t("jetons.assistant.note_fermer")}</Bouton>
            </div>
          </div>
        ) : (
          <>
            <div className="k-assist-tete">
              <div className="k-assist-ligne">
                <p className="k-assist-sous">
                  {form.etape <= NB_QUESTIONS ? t("jetons.assistant.question_sur", { etape: form.etape, total: NB_QUESTIONS }) : t("jetons.assistant.verification")}
                </p>
                <Bouton petit variante="discret" onClick={fermer}>{t("jetons.assistant.fermer_sans_creer")}</Bouton>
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
                  <h3 ref={titreEtapeRef} tabIndex={-1} className="k-q-titre">{t("jetons.assistant.q1_titre")}</h3>
                  <p className="k-aide">{t("jetons.assistant.q1_aide")}</p>
                </div>
                <div className="k-grille-form">
                  <Champ
                    libelle={t("jetons.assistant.nom_libelle")}
                    value={form.nom}
                    minLength={3}
                    maxLength={60}
                    placeholder={t("jetons.assistant.nom_placeholder")}
                    aide={t("jetons.assistant.nom_aide")}
                    onChange={(e) => { setErreur(null); setForm({ ...form, nom: e.target.value }); }}
                  />
                  <Champ
                    libelle={t("jetons.assistant.source_libelle")}
                    value={form.source}
                    pattern={MOTIF_SOURCE_JETON}
                    aide={t("jetons.assistant.source_aide")}
                    onChange={(e) => { setErreur(null); setForm({ ...form, source: e.target.value }); }}
                  />
                </div>
                <fieldset className="k-groupe-cases">
                  <legend>{t("jetons.assistant.profil_legend")}</legend>
                  <div className="k-choix-cartes">
                    {ORDRE_PROFILS.map((cle) => {
                      const p = profilJeton(cle);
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
                            <span className="k-carte-radio-meta">{cle === "mesure" ? t("jetons.assistant.a_definir") : tn("jetons.commun.droits", nb)}</span>
                          </span>
                        </label>
                      );
                    })}
                  </div>
                </fieldset>
                <fieldset className="k-groupe-cases">
                  <legend>{t("jetons.assistant.usage_legend")}</legend>
                  <div className="k-choix-cartes">
                    {["assistant", "outil"].map((u) => {
                      const info = usageJeton(u);
                      return (
                        <label key={u} className="k-carte-radio">
                          <input
                            type="radio"
                            name="jt-usage"
                            value={u}
                            checked={form.usage === u}
                            onChange={() => { setErreur(null); setForm(formulairePourUsage(form, u)); }}
                          />
                          <span className="k-carte-radio-corps">
                            <strong>{info.titre}</strong>
                            <span className="k-carte-radio-aide">{info.aide}</span>
                          </span>
                        </label>
                      );
                    })}
                  </div>
                  {form.usage === "assistant" && (
                    <div className="k-pile k-serre k-espace-haut">
                      <p className="k-aide">{t("jetons.assistant.roles_label")}</p>
                      {rolesDelegants().map(([r, l]) => (
                        <label key={r} className="k-case">
                          <input type="checkbox" checked={form.roles.includes(r)} onChange={() => basculerRole(r)} /> {l}
                        </label>
                      ))}
                    </div>
                  )}
                  <p className="k-aide">{form.usage === "assistant" ? aideAssistant(durees) : aideSensUnique()}</p>
                </fieldset>
              </div>
            )}

            {form.etape === 2 && (
              <div className="k-pile">
                <div>
                  <h3 ref={titreEtapeRef} tabIndex={-1} className="k-q-titre">{t("jetons.assistant.q2_titre")}</h3>
                  <p className="k-aide">
                    {t("jetons.assistant.q2_aide")}
                  </p>
                </div>
                <fieldset className="k-groupe-cases">
                  <legend>{t("jetons.liste.col_perimetre")}</legend>
                  <label className="k-case">
                    <input
                      type="checkbox"
                      checked={form.globale}
                      onChange={(e) => {
                        setErreur(null);
                        setForm({ ...form, globale: e.target.checked, entites: e.target.checked ? [] : form.entites });
                      }}
                    />
                    {t("jetons.liste.toute_organisation")}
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
                  <h3 ref={titreEtapeRef} tabIndex={-1} className="k-q-titre">{t("jetons.assistant.q3_titre")}</h3>
                  <p className="k-aide">
                    {t("jetons.assistant.q3_aide")}
                  </p>
                </div>
                <CartesPermissionsJeton droits={droitsSelectionnes} usage={form.usage} roles={rolesActifs} />

                <details className="k-acc-droits" open={persoOuvert}
                         onToggle={(e) => setPersoOuvert(e.currentTarget.open)}>
                  <summary>
                    {t("jetons.assistant.personnaliser", { nb: droitsSelectionnes.length, total: totalAttribuables })}
                  </summary>
                  <div className="k-acc-corps">
                    <p className="k-aide">
                      {t("jetons.assistant.personnaliser_aide")}
                    </p>
                    {domainesDroits().map((dom) => {
                      const duDomaine = attribuables.filter((d) => d.domaine === dom.id);
                      if (duDomaine.length === 0) return null;
                      const nbCoches = duDomaine.filter((d) => droitsSelectionnes.includes(d.cle)).length;
                      return (
                        <details key={dom.id} className="k-droits-dom">
                          <summary>
                            <span>{dom.nom}</span>
                            <span className="k-droits-dom-n">{t("jetons.liste.droits_sur", { nb: nbCoches, max: duDomaine.length })}</span>
                          </summary>
                          <div className="k-liste-droits">
                            {duDomaine.map((d) => {
                              const court = libelleCaseDroit(d, form.usage);
                              const libelle = droitLibelle(d.cle);
                              return (
                                <label key={d.cle} className="k-case" title={libelle}>
                                  <input
                                    type="checkbox"
                                    checked={droitsSelectionnes.includes(d.cle)}
                                    onChange={() => basculerDroit(d.cle)}
                                  />
                                  <span className="k-pile k-serre">
                                    <span>{court}</span>
                                    {court !== libelle && <span className="k-aide">{libelle}</span>}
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
                    <legend>{t("jetons.assistant.hors_ref_legend")}</legend>
                    <div className="k-choix-cartes">
                      {["strict", "souple"].map((m) => {
                        const info = modeJeton(m);
                        return (
                          <label key={m} className="k-carte-radio">
                            <input
                              type="radio"
                              name="jt-mode"
                              value={m}
                              checked={(form.strict ? "strict" : "souple") === m}
                              onChange={() => setForm({ ...form, strict: m === "strict" })}
                            />
                            <span className="k-carte-radio-corps">
                              <strong>{info.titre}</strong>
                              <span className="k-carte-radio-aide">{info.aide}</span>
                            </span>
                          </label>
                        );
                      })}
                    </div>
                    <p className="k-aide">{aideModification()}</p>
                  </fieldset>
                ) : (
                  <p className="k-aide">
                    <strong>{t("jetons.assistant.hors_ref_assistant_1")}</strong>{t("jetons.assistant.hors_ref_assistant_2")}
                  </p>
                )}
              </div>
            )}

            {form.etape === 4 && (
              <div className="k-pile">
                <div>
                  <h3 ref={titreEtapeRef} tabIndex={-1} className="k-q-titre">{t("jetons.assistant.q4_titre")}</h3>
                  <p className="k-aide">
                    {t("jetons.assistant.q4_aide")}
                  </p>
                </div>
                <fieldset className="k-groupe-cases">
                  <legend>{t("jetons.liste.hebergement_legend")}</legend>
                  <div className="k-choix-cartes">
                    {["local", "externe"].map((h) => {
                      const info = hebergementJeton(h);
                      return (
                        <label key={h} className="k-carte-radio">
                          <input
                            type="radio"
                            name="jt-hebergement"
                            value={h}
                            checked={form.hebergement === h}
                            onChange={() => { setErreur(null); setForm({ ...form, hebergement: h }); }}
                          />
                          <span className="k-carte-radio-corps">
                            <strong>{info.titre}</strong>
                            <span className="k-carte-radio-aide">{info.aide}</span>
                          </span>
                        </label>
                      );
                    })}
                  </div>
                </fieldset>
                {form.hebergement === "externe" && (
                  <div className="k-encadre attention" role="note">
                    <p>
                      <strong>{t("jetons.assistant.dpo_1")}</strong>{t("jetons.assistant.dpo_2")}
                    </p>
                  </div>
                )}
                <Champ
                  libelle={form.hebergement === "local" ? t("jetons.assistant.ips_obligatoire") : t("jetons.assistant.ips_facultatif")}
                  value={form.ips}
                  maxLength={1000}
                  placeholder={t("jetons.assistant.ips_placeholder")}
                  aide={aideAdresses()}
                  onChange={(e) => { setErreur(null); setForm({ ...form, ips: e.target.value }); }}
                />
              </div>
            )}

            {form.etape === 5 && (
              <div className="k-pile">
                <div>
                  <h3 ref={titreEtapeRef} tabIndex={-1} className="k-q-titre">{t("jetons.assistant.q5_titre")}</h3>
                  <p className="k-aide">{t("jetons.assistant.q5_aide")}</p>
                </div>
                <fieldset className="k-groupe-cases">
                  <legend>{t("jetons.assistant.duree_legend")}</legend>
                  <div className="k-choix-cartes">
                    {dureesProposees(durees).map((d) => (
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
                    libelle={t("jetons.assistant.nb_jours", { max: maxJours })}
                    type="number"
                    min={1}
                    max={maxJours}
                    value={form.jours}
                    aide={aideDuree()}
                    onChange={(e) => { setErreur(null); setForm({ ...form, jours: e.target.value }); }}
                  />
                )}
                {form.dureeChoix !== "autre" && <p className="k-aide">{aideDuree()}</p>}
              </div>
            )}

            {form.etape === 6 && (
              <div className="k-pile">
                <p className="k-bandeau-etat">
                  <PastilleEtat genre="apercu">{t("jetons.sim.pastille_apercu")}</PastilleEtat>
                  <span>{t("jetons.assistant.bandeau_apercu_texte")}</span>
                </p>
                <div>
                  <h3 ref={titreEtapeRef} tabIndex={-1} className="k-q-titre">{t("jetons.assistant.verif_titre")}</h3>
                  <p className="k-aide">{t("jetons.assistant.verif_resume", { nb: verif.nbValides, total: verif.items.length })}</p>
                </div>
                <ul className="k-verif-liste">
                  {verif.items.map((item) => (
                    <li key={item.id} data-ok={item.ok ? "1" : "0"}>
                      <IconeEtat nom={item.ok ? "ok" : "info"} />
                      <span>{item.libelle}</span>
                      <span className="k-verif-mot">
                        {item.ok ? t("jetons.assistant.verif_valide") : item.requis ? t("jetons.assistant.verif_obligatoire") : t("jetons.assistant.verif_a_revoir")}
                      </span>
                    </li>
                  ))}
                </ul>

                <dl className="k-liste-def">
                  <div><dt>{t("jetons.assistant.recap_nom")}</dt><dd>{form.nom.trim()} ({form.source.trim()})</dd></div>
                  <div><dt>{t("jetons.assistant.profil_legend")}</dt><dd>{profilJeton(form.profil).titre}</dd></div>
                  <div>
                    <dt>{t("jetons.assistant.recap_usage")}</dt>
                    <dd>
                      {form.usage === "assistant"
                        ? t("jetons.assistant.recap_usage_assistant", { roles: libelleRoles(form.roles) })
                        : t("jetons.assistant.recap_usage_outil", { mode: cleMode(form.strict) })}
                    </dd>
                  </div>
                  <div><dt>{t("jetons.liste.col_perimetre")}</dt><dd>{libellePerimetre}</dd></div>
                  <div>
                    <dt>{t("jetons.liste.col_droits")}</dt>
                    <dd>
                      {t("jetons.assistant.recap_droits_lecture", {
                        lecture: tn("jetons.commun.droits", cartes.lecture.total),
                        action: tn("jetons.commun.droits", cartes.action.total),
                      })}{form.usage === "assistant" ? t("jetons.assistant.recap_droits_confirm") : t("jetons.assistant.recap_droits_ecriture")}
                    </dd>
                  </div>
                  <div>
                    <dt>{t("jetons.liste.hebergement_legend")}</dt>
                    <dd>
                      {form.hebergement === "local"
                        ? t("jetons.assistant.recap_heberg_local", { ips: adressesDepuisTexte(form.ips).join(", ") })
                        : (adressesDepuisTexte(form.ips).length
                          ? t("jetons.assistant.recap_heberg_externe_ips", { ips: adressesDepuisTexte(form.ips).join(", ") })
                          : t("jetons.assistant.recap_heberg_externe"))}
                    </dd>
                  </div>
                  <div><dt>{t("jetons.assistant.recap_duree")}</dt><dd>{tn("jetons.commun.jours", Number(form.jours))}</dd></div>
                </dl>

                <div className="k-pile k-serre">
                  <h4 className="k-q-sous-titre">{t("jetons.assistant.sim_titre")}</h4>
                  <div className="k-rangee">
                    <Bouton onClick={() => setSimulation("permis")}>
                      <IconeEtat nom="fiole" />{t("jetons.assistant.sim_permis")}
                    </Bouton>
                    <Bouton onClick={() => setSimulation("interdit")}>
                      {t("jetons.assistant.sim_interdit")}
                    </Bouton>
                  </div>
                  {resSim && (
                    <div className="k-sim-resultat" role="region" aria-label={t("jetons.assistant.sim_aria")}>
                      <div className="k-sim-chips">
                        {resSim.pastilles.map((p) => (
                          <PastilleEtat key={p.texte} genre={p.genre}>{p.texte}</PastilleEtat>
                        ))}
                      </div>
                      {resSim.action && (
                        <p>
                          {t("jetons.assistant.sim_demande_1")}<strong>{resSim.action}</strong>{t("jetons.assistant.sim_demande_2", { domaine: resSim.domaine })}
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
                <Bouton onClick={() => allerEtape(form.etape - 1)}>{t("jetons.assistant.precedent")}</Bouton>
              )}
              {form.etape <= NB_QUESTIONS ? (
                <Bouton variante="principal" onClick={suivant}>
                  {form.etape === NB_QUESTIONS ? t("jetons.assistant.verifier") : t("jetons.assistant.suivant")}
                </Bouton>
              ) : (
                <Bouton variante="principal" disabled={!verif.requisOk || enCours} onClick={creer}>
                  {t("jetons.assistant.creer")}
                </Bouton>
              )}
            </div>
          </>
        )}
      </div>
    </Feuille>
  );
}
