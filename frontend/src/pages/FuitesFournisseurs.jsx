/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini).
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
import { Link } from "react-router-dom";
import { api, errorText } from "../api.js";
import { useCompteurs } from "../compteurs.jsx";
import { formaterDate, formaterDateHeure } from "../format.js";
import {
  CODES_ACTIONS,
  corpsCreationTicket,
  etatBandeauxVeille,
  libelleActionTicket,
  libelleErreurVeille,
  messageCreationTicket,
  NIVEAUX_FUITE,
  nomTropCourt,
  parserAlias,
  propositionInitialeTicket,
  sansReglagesInchanges,
  suggestionsRestantes,
  tonNiveau,
} from "../fuitesFournisseurs.js";
import { t, tn } from "../i18n.js";
import { lienHttps } from "../support.js";
import { pagination } from "../tableau.js";
import LienExterne from "../components/LienExterne.jsx";
import { Feedback } from "../components/Notifications.jsx";
import Pagination from "../components/Pagination.jsx";
import { Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import { useDialogueSuppression } from "../components/charte/DialogueSuppression.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Onglets from "../components/charte/Onglets.jsx";

const PAR_PAGE = 50;

export default function FuitesFournisseurs() {
  const { recharger: rechargerCompteurs } = useCompteurs();
  const supprimerDialogue = useDialogueSuppression();

  const [onglet, setOnglet] = useState("propositions");
  const [statut, setStatut] = useState("a_valider");
  const [niveau, setNiveau] = useState("");
  const [tri, setTri] = useState("date_desc");
  const [page, setPage] = useState(1);

  const [donneesProps, setDonneesProps] = useState(null);
  const [fournisseurs, setFournisseurs] = useState(null);
  const [suggestions, setSuggestions] = useState(null);
  const [reglagesEnregistres, setReglagesEnregistres] = useState(null);
  const [saisieReglages, setSaisieReglages] = useState(null);

  const [nomAjout, setNomAjout] = useState("");
  const [aliasAjout, setAliasAjout] = useState("");
  const [editionId, setEditionId] = useState(null);
  const [nomEdition, setNomEdition] = useState("");
  const [aliasEdition, setAliasEdition] = useState("");

  const [err, setErr] = useState(null);
  const [errOnglet, setErrOnglet] = useState({ propositions: null, fournisseurs: null, reglages: null });
  const [msg, setMsg] = useState(null);
  const [ticketCreeInfo, setTicketCreeInfo] = useState(null);
  const [propTicket, setPropTicket] = useState(null);
  const [formTicket, setFormTicket] = useState({ titre: "", entiteId: "", criticite: "moyenne" });
  const [entites, setEntites] = useState([]);
  const [errEntites, setErrEntites] = useState(false);
  const [envoi, setEnvoi] = useState(false);
  const demande = useRef(0);

  const chargerPropositions = useCallback(async () => {
    const numero = ++demande.current;
    setErrOnglet((e) => ({ ...e, propositions: null }));
    try {
      const qs = new URLSearchParams({
        statut,
        tri,
        limit: String(PAR_PAGE),
        offset: String((page - 1) * PAR_PAGE),
      });
      if (niveau) qs.set("niveau", niveau);
      const r = await api.get(`/fuites-fournisseurs/propositions?${qs.toString()}`);
      if (numero !== demande.current) return;
      const derniere = pagination(r.total, Number.MAX_SAFE_INTEGER, PAR_PAGE).page;
      if (page > derniere) {
        setPage(derniere);
        return;
      }
      setDonneesProps(r);
    } catch (e) {
      if (numero === demande.current) {
        const txt = errorText(e);
        setErr(txt);
        setErrOnglet((prev) => ({ ...prev, propositions: txt }));
      }
    }
  }, [statut, niveau, tri, page]);

  const chargerFournisseurs = useCallback(async () => {
    setErrOnglet((e) => ({ ...e, fournisseurs: null }));
    try {
      const [liste, sugg] = await Promise.all([
        api.get("/fuites-fournisseurs/fournisseurs"),
        api.get("/fuites-fournisseurs/suggestions"),
      ]);
      setFournisseurs(liste);
      setSuggestions(sugg);
    } catch (e) {
      const txt = errorText(e);
      setErr(txt);
      setErrOnglet((prev) => ({ ...prev, fournisseurs: txt }));
    }
  }, []);

  const chargerReglages = useCallback(async () => {
    setErrOnglet((e) => ({ ...e, reglages: null }));
    try {
      const reg = await api.get("/fuites-fournisseurs/reglages");
      setReglagesEnregistres(reg);
      setSaisieReglages(reg);
    } catch (e) {
      const txt = errorText(e);
      setErr(txt);
      setErrOnglet((prev) => ({ ...prev, reglages: txt }));
    }
  }, []);

  useEffect(() => {
    chargerPropositions();
  }, [chargerPropositions]);

  useEffect(() => {
    if (onglet === "fournisseurs") chargerFournisseurs();
    if (onglet === "reglages") chargerReglages();
  }, [onglet, chargerFournisseurs, chargerReglages]);

  const executer = async (fn, apres) => {
    if (envoi) return;
    setEnvoi(true);
    setErr(null);
    setMsg(null);
    setTicketCreeInfo(null);
    try {
      await fn();
      if (apres) await apres();
      rechargerCompteurs(true);
    } catch (e) {
      setErr(errorText(e));
    }
    setEnvoi(false);
  };

  const chargerEntites = useCallback(async () => {
    setErrEntites(false);
    try {
      const liste = await api.get("/entites");
      if (Array.isArray(liste)) setEntites(liste);
    } catch {
      setErrEntites(true);
    }
  }, []);

  const ouvrirPanneauTicket = (prop) => {
    setPropTicket(prop);
    setFormTicket(propositionInitialeTicket(prop));
    if (entites.length === 0) chargerEntites();
  };

  const creerTicket = (e) => {
    e.preventDefault();
    if (!propTicket) return;
    const corps = corpsCreationTicket(formTicket);
    return executer(async () => {
      const r = await api.post(`/fuites-fournisseurs/propositions/${propTicket.id}/ticket`, corps);
      setPropTicket(null);
      setTicketCreeInfo(messageCreationTicket(r));
    }, chargerPropositions);
  };

  const ecarter = (prop) => executer(async () => {
    await api.post("/fuites-fournisseurs/propositions/ecarter", { ids: [prop.id] });
    setMsg(t("fuites.propositions.ecartee"));
  }, chargerPropositions);

  const retablir = (prop) => executer(async () => {
    await api.post("/fuites-fournisseurs/propositions/retablir", { ids: [prop.id] });
    setMsg(t("fuites.propositions.retablie"));
  }, chargerPropositions);

  const ajouterFournisseur = (e) => {
    e.preventDefault();
    const nom = nomAjout.trim();
    const alias = parserAlias(aliasAjout);
    return executer(async () => {
      await api.post("/fuites-fournisseurs/fournisseurs", { nom, alias });
      setNomAjout("");
      setAliasAjout("");
      setMsg(t("fuites.fournisseurs.ajoute", { nom }));
    }, chargerFournisseurs);
  };

  const suivreSuggestion = (nom) => executer(async () => {
    await api.post("/fuites-fournisseurs/fournisseurs", { nom, alias: [] });
    setMsg(t("fuites.fournisseurs.ajoute", { nom }));
  }, chargerFournisseurs);

  const enregistrerEdition = (id) => {
    const nom = nomEdition.trim();
    const alias = parserAlias(aliasEdition);
    return executer(async () => {
      await api.put(`/fuites-fournisseurs/fournisseurs/${id}`, { nom, alias });
      setEditionId(null);
      setMsg(t("fuites.fournisseurs.modifie", { nom }));
    }, chargerFournisseurs);
  };

  const supprimerFournisseur = async (f) => {
    const ok = await supprimerDialogue({
      quoi: t("fuites.fournisseurs.supprimer_quoi", { nom: f.nom }),
      elements: [{ cle: String(f.id), libelle: f.nom, detail: (f.alias || []).join(", ") }],
    });
    if (!ok) return;
    await executer(async () => {
      await api.delete(`/fuites-fournisseurs/fournisseurs/${f.id}`);
      setMsg(t("fuites.fournisseurs.supprime", { nom: f.nom }));
    }, chargerFournisseurs);
  };

  const enregistrerReglages = (e) => {
    e.preventDefault();
    const patch = sansReglagesInchanges(reglagesEnregistres, saisieReglages);
    if (Object.keys(patch).length === 0) {
      setMsg(t("fuites.reglages.enregistre"));
      return;
    }
    executer(async () => {
      const maj = await api.put("/fuites-fournisseurs/reglages", patch);
      setReglagesEnregistres(maj);
      setSaisieReglages(maj);
      setMsg(t("fuites.reglages.enregistre"));
      await chargerPropositions();
    });
  };

  const veille = donneesProps ? etatBandeauxVeille(donneesProps.veille) : null;
  const compteurs = donneesProps?.compteurs || { a_valider: 0, ecarte: 0, ticket_cree: 0 };
  const avertissementAjout = nomTropCourt(nomAjout, parserAlias(aliasAjout));
  const avertissementEdition = editionId !== null && nomTropCourt(nomEdition, parserAlias(aliasEdition));
  const restantes = suggestions ? suggestionsRestantes(suggestions.total, suggestions.suggestions.length) : 0;

  return (
    <>
      <div className="k-pile">
      <div className="k-entete-page">
        <div>
          <h1>{t("fuites.titre")}</h1>
          <p className="muted">{t("fuites.sous_titre")}</p>
        </div>
      </div>

      <Feedback err={err} msg={msg} />

      {ticketCreeInfo && (
        <div className="k-encadre ok" role="status">
          <span>{ticketCreeInfo.texte} </span>
          <Link to={`/tickets/${ticketCreeInfo.ticketId}`}>{t("fuites.propositions.ouvrir_ticket")}</Link>
        </div>
      )}

      {veille && (
        <div className="k-pile k-serre">
          {veille.desactivee && (
            <div className="k-encadre neutre k-avis-alerte" role="status">
              <p><strong>{t("fuites.bandeau.desactivee_titre")}</strong> {t("fuites.bandeau.desactivee_texte")}</p>
            </div>
          )}
          {veille.alertePanne && (
            <div className="k-encadre attention k-avis-alerte" role="status">
              <p>
                <strong>{t("fuites.bandeau.panne_titre")}</strong>{" "}
                {veille.erreur && t("fuites.bandeau.panne_erreur", { erreur: libelleErreurVeille(veille.erreur) })}{" "}
                {veille.derniereErreurLe && t("fuites.bandeau.panne_date", { date: formaterDateHeure(veille.derniereErreurLe) })}
              </p>
              <p>{t("fuites.bandeau.panne_suite")}</p>
            </div>
          )}
          {veille.entreesManquees && (
            <div className="k-encadre attention k-avis-alerte" role="status">
              <p>
                <strong>{t("fuites.bandeau.manquees_titre")}</strong> {t("fuites.bandeau.manquees_texte")}{" "}
                {veille.entreesManqueesDepuis && t("fuites.bandeau.manquees_depuis", { date: formaterDate(veille.entreesManqueesDepuis) })}
              </p>
            </div>
          )}
          <div className="k-encadre neutre k-avis-alerte">
            <p>
              {veille.derniereLecture
                ? t("fuites.bandeau.lecture", {
                    date: formaterDateHeure(veille.derniereLecture),
                    heures: veille.intervalleHeures,
                  })
                : t("fuites.bandeau.lecture_jamais", { heures: veille.intervalleHeures })}
            </p>
            {veille.entreesIllisibles > 0 && (
              <p className="muted">{tn("fuites.bandeau.illisibles", veille.entreesIllisibles)}</p>
            )}
            {lienHttps(veille.sourceUrl) && (
              <p className="muted">
                {t("fuites.bandeau.source")} <LienExterne href={lienHttps(veille.sourceUrl)}>{t("fuites.bandeau.source_lien")}</LienExterne>
              </p>
            )}
          </div>
        </div>
      )}

      <Onglets
        libelle={t("fuites.onglets.libelle")}
        idPrefix="fuites"
        valeur={onglet}
        onChange={setOnglet}
        options={[
          ["propositions", t("fuites.onglets.propositions")],
          ["fournisseurs", t("fuites.onglets.fournisseurs")],
          ["reglages", t("fuites.onglets.reglages")],
        ]}
      />

      <section role="tabpanel" id="fuites-panneau" aria-labelledby={`fuites-tab-${onglet}`} className="k-pile">
        {onglet === "propositions" && (
          !donneesProps ? (
            errOnglet.propositions ? (
              <div className="k-encadre danger k-avis-alerte" role="alert">
                <p>{errOnglet.propositions}</p>
                <div><Bouton onClick={chargerPropositions}>{t("fuites.reessayer")}</Bouton></div>
              </div>
            ) : <Loading label={t("fuites.chargement")} />
          ) : (
            <div className="k-pile">
              <div className="card k-rangee">
                <Champ element="select" id="fuites-statut" libelle={t("fuites.propositions.statut")} value={statut}
                       onChange={(e) => { setStatut(e.target.value); setPage(1); }}>
                  <option value="a_valider">{t("fuites.propositions.statut.a_valider", { n: compteurs.a_valider })}</option>
                  <option value="ecarte">{t("fuites.propositions.statut.ecarte", { n: compteurs.ecarte })}</option>
                  <option value="ticket_cree">{t("fuites.propositions.statut.ticket_cree", { n: compteurs.ticket_cree })}</option>
                </Champ>
                <Champ element="select" id="fuites-niveau" libelle={t("fuites.propositions.niveau")} value={niveau}
                       onChange={(e) => { setNiveau(e.target.value); setPage(1); }}>
                  <option value="">{t("fuites.propositions.niveau.tous")}</option>
                  {NIVEAUX_FUITE.map((n) => (
                    <option key={n} value={n}>{t(`fuites.propositions.niveau.${n}`)}</option>
                  ))}
                </Champ>
                <Champ element="select" id="fuites-tri" libelle={t("fuites.propositions.tri")} value={tri}
                       onChange={(e) => { setTri(e.target.value); setPage(1); }}>
                  <option value="date_desc">{t("fuites.propositions.tri.date_desc")}</option>
                  <option value="date_asc">{t("fuites.propositions.tri.date_asc")}</option>
                  <option value="niveau">{t("fuites.propositions.tri.niveau")}</option>
                </Champ>
              </div>

              {donneesProps.total === 0 ? (
                <p className="k-encadre neutre">{t("fuites.propositions.vide")}</p>
              ) : (
                <>
                  <ul className="k-liste-avis" aria-label={t("fuites.onglets.propositions")}>
                    {donneesProps.lignes.map((p) => (
                      <li key={p.id} className="k-avis sans-case">
                        <div className="k-avis-corps">
                          <p className="k-badges">
                            <BadgeStatut ton={tonNiveau(p.niveau)}>
                              {t(`fuites.propositions.niveau.${p.niveau}`)}
                            </BadgeStatut>
                          </p>
                          <h3>{p.titre}</h3>
                          <p className="muted">
                            {t("fuites.propositions.fournisseur", { nom: p.fournisseur_touche })}
                            {" - "}
                            {t("fuites.propositions.publie_le", { date: formaterDate(p.publie_le) })}
                          </p>
                          <div className="k-rangee">
                            {p.statut === "a_valider" && (
                              <>
                                <Bouton variante="principal" onClick={() => ouvrirPanneauTicket(p)} disabled={envoi}>
                                  {t("fuites.propositions.creer_ticket")}
                                </Bouton>
                                <Bouton onClick={() => ecarter(p)} disabled={envoi}>
                                  {t("fuites.propositions.ecarter")}
                                </Bouton>
                              </>
                            )}
                            {p.statut === "ecarte" && (
                              <Bouton onClick={() => retablir(p)} disabled={envoi}>
                                {t("fuites.propositions.retablir")}
                              </Bouton>
                            )}
                            {p.ticket_id && (
                              <Link to={`/tickets/${p.ticket_id}`}>{t("fuites.propositions.ouvrir_ticket")}</Link>
                            )}
                            {lienHttps(p.lien) && (
                              <LienExterne href={lienHttps(p.lien)}>{t("fuites.propositions.voir_source")}</LienExterne>
                            )}
                          </div>
                        </div>
                      </li>
                    ))}
                  </ul>
                  {donneesProps.total > PAR_PAGE && (
                    <Pagination
                      pag={pagination(donneesProps.total, page, PAR_PAGE)}
                      objet={t("fuites.propositions.objet")}
                      objetPluriel={t("fuites.propositions.pluriel")}
                      onPage={setPage}
                    />
                  )}
                </>
              )}
            </div>
          )
        )}

        {onglet === "fournisseurs" && (
          !fournisseurs ? (
            errOnglet.fournisseurs ? (
              <div className="k-encadre danger k-avis-alerte" role="alert">
                <p>{errOnglet.fournisseurs}</p>
                <div><Bouton onClick={chargerFournisseurs}>{t("fuites.reessayer")}</Bouton></div>
              </div>
            ) : <Loading label={t("fuites.chargement")} />
          ) : (
            <div className="k-pile">
              <p className="k-encadre neutre">{t("fuites.fournisseurs.bandeau")}</p>

              <form className="card k-pile" onSubmit={ajouterFournisseur}>
                <h2>{t("fuites.fournisseurs.ajouter_titre")}</h2>
                <div className="k-rangee">
                  <Champ
                    id="fuites-ajout-nom"
                    libelle={t("fuites.fournisseurs.nom")}
                    type="text"
                    required
                    maxLength={80}
                    placeholder={t("fuites.fournisseurs.nom_exemple")}
                    value={nomAjout}
                    onChange={(e) => setNomAjout(e.target.value)}
                  />
                  <Champ
                    id="fuites-ajout-alias"
                    libelle={t("fuites.fournisseurs.alias")}
                    type="text"
                    maxLength={500}
                    placeholder={t("fuites.fournisseurs.alias_exemple")}
                    value={aliasAjout}
                    onChange={(e) => setAliasAjout(e.target.value)}
                  />
                </div>
                {avertissementAjout && (
                  <p className="k-encadre attention" role="status">{t("fuites.fournisseurs.avertissement_court")}</p>
                )}
                <div className="k-rangee">
                  <Bouton variante="principal" type="submit" disabled={envoi || !nomAjout.trim()}>
                    {t("fuites.fournisseurs.ajouter_btn")}
                  </Bouton>
                </div>
              </form>

              <section className="card k-pile">
                <h2>{t("fuites.fournisseurs.suggestions_titre")}</h2>
                <p className="muted">{t("fuites.fournisseurs.suggestions_aide")}</p>
                {suggestions && suggestions.suggestions.length === 0 ? (
                  <p className="muted">{t("fuites.fournisseurs.suggestions_vide")}</p>
                ) : (
                  <>
                    <div className="k-rangee">
                      {(suggestions?.suggestions || []).map((s) => (
                        <Bouton key={s.nom} onClick={() => suivreSuggestion(s.nom)} disabled={envoi}>
                          {t("fuites.fournisseurs.suivre")} : {s.nom} ({t(`fuites.fournisseurs.source.${s.source}`)})
                        </Bouton>
                      ))}
                    </div>
                    {restantes > 0 && (
                      <p className="muted">{t("fuites.fournisseurs.suggestions_restantes", { n: restantes })}</p>
                    )}
                  </>
                )}
              </section>

              <section className="card k-pile">
                <h2>{t("fuites.fournisseurs.liste_titre", { n: fournisseurs.total })}</h2>
                {avertissementEdition && (
                  <p className="k-encadre attention" role="status">{t("fuites.fournisseurs.avertissement_court")}</p>
                )}
                {fournisseurs.fournisseurs.length === 0 ? (
                  <p className="muted">{t("fuites.fournisseurs.liste_vide")}</p>
                ) : (
                  <div className="table-wrap">
                    <table>
                      <caption>{t("fuites.fournisseurs.liste_titre", { n: fournisseurs.total })}</caption>
                      <thead>
                        <tr>
                          <th>{t("fuites.fournisseurs.col_nom")}</th>
                          <th>{t("fuites.fournisseurs.col_alias")}</th>
                          <th>{t("fuites.fournisseurs.col_actions")}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {fournisseurs.fournisseurs.map((f) => (
                          <tr key={f.id}>
                            <td>
                              {editionId === f.id ? (
                                <input
                                  type="text"
                                  aria-label={t("fuites.fournisseurs.col_nom")}
                                  maxLength={80}
                                  value={nomEdition}
                                  onChange={(e) => setNomEdition(e.target.value)}
                                />
                              ) : f.nom}
                            </td>
                            <td>
                              {editionId === f.id ? (
                                <input
                                  type="text"
                                  aria-label={t("fuites.fournisseurs.col_alias")}
                                  maxLength={500}
                                  value={aliasEdition}
                                  onChange={(e) => setAliasEdition(e.target.value)}
                                />
                              ) : ((f.alias || []).join(", ") || "-")}
                            </td>
                            <td>
                              <div className="k-rangee">
                                {editionId === f.id ? (
                                  <>
                                    <Bouton variante="principal" onClick={() => enregistrerEdition(f.id)} disabled={envoi || !nomEdition.trim()}>
                                      {t("fuites.fournisseurs.enregistrer")}
                                    </Bouton>
                                    <Bouton onClick={() => setEditionId(null)} disabled={envoi}>
                                      {t("fuites.fournisseurs.annuler")}
                                    </Bouton>
                                  </>
                                ) : (
                                  <>
                                    <Bouton onClick={() => {
                                      setEditionId(f.id);
                                      setNomEdition(f.nom);
                                      setAliasEdition((f.alias || []).join(", "));
                                    }} disabled={envoi}>
                                      {t("fuites.fournisseurs.modifier")}
                                    </Bouton>
                                    <Bouton onClick={() => supprimerFournisseur(f)} disabled={envoi}>
                                      {t("fuites.fournisseurs.supprimer")}
                                    </Bouton>
                                  </>
                                )}
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </div>
          )
        )}

        {onglet === "reglages" && (
          !saisieReglages ? (
            errOnglet.reglages ? (
              <div className="k-encadre danger k-avis-alerte" role="alert">
                <p>{errOnglet.reglages}</p>
                <div><Bouton onClick={chargerReglages}>{t("fuites.reessayer")}</Bouton></div>
              </div>
            ) : <Loading label={t("fuites.chargement")} />
          ) : (
            <form className="card k-pile" onSubmit={enregistrerReglages}>
              <h2>{t("fuites.reglages.titre")}</h2>
              <p className="muted">{t("fuites.reglages.sous_titre")}</p>
              <label className="k-case">
                <input
                  type="checkbox"
                  checked={Boolean(saisieReglages.active)}
                  onChange={(e) => setSaisieReglages((s) => ({ ...s, active: e.target.checked }))}
                />
                <span>{t("fuites.reglages.active")}</span>
              </label>
              <div className="k-rangee">
                <Champ
                  id="fuites-reg-intervalle"
                  libelle={t("fuites.reglages.intervalle")}
                  type="number"
                  min={1}
                  max={168}
                  value={saisieReglages.intervalle_heures}
                  onChange={(e) => setSaisieReglages((s) => ({ ...s, intervalle_heures: Number(e.target.value) }))}
                />
                <Champ
                  id="fuites-reg-alerte"
                  libelle={t("fuites.reglages.alerte")}
                  type="number"
                  min={6}
                  max={336}
                  value={saisieReglages.alerte_heures}
                  onChange={(e) => setSaisieReglages((s) => ({ ...s, alerte_heures: Number(e.target.value) }))}
                />
                <Champ
                  id="fuites-reg-conserve-dec"
                  libelle={t("fuites.reglages.conserve_decision")}
                  type="number"
                  min={7}
                  max={730}
                  value={saisieReglages.conservation_decision_jours}
                  onChange={(e) => setSaisieReglages((s) => ({ ...s, conservation_decision_jours: Number(e.target.value) }))}
                />
                <Champ
                  id="fuites-reg-conserve-sans"
                  libelle={t("fuites.reglages.conserve_sans")}
                  type="number"
                  min={7}
                  max={730}
                  value={saisieReglages.conservation_sans_decision_jours}
                  onChange={(e) => setSaisieReglages((s) => ({ ...s, conservation_sans_decision_jours: Number(e.target.value) }))}
                />
                <Champ
                  id="fuites-reg-bandeau"
                  libelle={t("fuites.reglages.bandeau_manquees")}
                  type="number"
                  min={1}
                  max={30}
                  value={saisieReglages.bandeau_manquees_jours}
                  onChange={(e) => setSaisieReglages((s) => ({ ...s, bandeau_manquees_jours: Number(e.target.value) }))}
                />
              </div>
              <p className="k-encadre neutre">{t("fuites.reglages.protections")}</p>
              <div className="k-rangee">
                <Bouton variante="principal" type="submit" disabled={envoi}>
                  {t("fuites.reglages.enregistrer")}
                </Bouton>
              </div>
            </form>
          )
        )}
      </section>
      </div>

      <Feuille ouverte={Boolean(propTicket)} onFermer={() => setPropTicket(null)} titre={t("fuites.panneau.titre")}>
        {propTicket && (
          <form className="k-pile" onSubmit={creerTicket}>
            {!propTicket.confirme && (
              <div className="k-encadre attention k-avis-alerte" role="status">
                <p><strong>{t("fuites.panneau.avertissement_titre")}</strong></p>
                <p>{t("fuites.panneau.avertissement_texte")}</p>
              </div>
            )}
            <Champ
              id="fuites-ticket-titre"
              libelle={t("fuites.panneau.titre_ticket")}
              type="text"
              required
              maxLength={200}
              value={formTicket.titre}
              onChange={(e) => setFormTicket((f) => ({ ...f, titre: e.target.value }))}
            />
            <div className="k-rangee">
              <Champ
                element="select"
                id="fuites-ticket-entite"
                libelle={t("fuites.panneau.entite")}
                value={formTicket.entiteId}
                onChange={(e) => setFormTicket((f) => ({ ...f, entiteId: e.target.value }))}
              >
                <option value="">{t("fuites.panneau.toutes_entites")}</option>
                {entites.map((ent) => (
                  <option key={ent.id} value={String(ent.id)}>{ent.nom}</option>
                ))}
              </Champ>
              <Champ
                element="select"
                id="fuites-ticket-criticite"
                libelle={t("fuites.panneau.criticite")}
                value={formTicket.criticite}
                onChange={(e) => setFormTicket((f) => ({ ...f, criticite: e.target.value }))}
              >
                <option value="haute">{t("fuites.panneau.criticite.haute")}</option>
                <option value="moyenne">{t("fuites.panneau.criticite.moyenne")}</option>
                <option value="basse">{t("fuites.panneau.criticite.basse")}</option>
              </Champ>
            </div>
            {errEntites && (
              <div className="k-encadre attention k-avis-alerte" role="status">
                <p>{t("fuites.panneau.erreur_entites")}</p>
                <div><Bouton onClick={chargerEntites}>{t("fuites.reessayer")}</Bouton></div>
              </div>
            )}
            <div className="k-pile k-serre">
              <p><strong>{t("fuites.panneau.actions_titre")}</strong></p>
              <ul className="k-liste-puces">
                {CODES_ACTIONS.map((code) => (
                  <li key={code}>{libelleActionTicket(code)}</li>
                ))}
              </ul>
              <p className="muted">{t("fuites.panneau.actions_aide")}</p>
            </div>
            {lienHttps(propTicket.lien) && (
              <p className="muted">
                {t("fuites.bandeau.source")} <LienExterne href={lienHttps(propTicket.lien)}>{t("fuites.propositions.voir_source")}</LienExterne>
              </p>
            )}
            <div className="k-rangee">
              <Bouton onClick={() => setPropTicket(null)} disabled={envoi}>{t("fuites.panneau.annuler")}</Bouton>
              <Bouton variante="principal" type="submit" disabled={envoi || !formTicket.titre.trim()}>
                {t("fuites.panneau.creer")}
              </Bouton>
            </div>
          </form>
        )}
      </Feuille>
    </>
  );
}
