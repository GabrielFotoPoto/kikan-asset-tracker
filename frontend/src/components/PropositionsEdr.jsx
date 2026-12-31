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

import { useCallback, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorText } from "../api.js";
import { Donnee } from "../donnee.js";
import {
  PAR_PAGE_DEFAUT,
  basculerSelectionLigne,
  basculerSelectionVisible,
  cleVidePropositionsEdr,
  construireUrlPropositions,
  estPremierChargementPropositions,
  estPropositionCochable,
  idsCochablesVisibles,
  plageAffichage,
  reinitialiserErreurAjoutSiSucces,
  resumerIgnores,
  totalPourFiltre,
  tousVisiblesCoches,
} from "../edrPropositions.js";
import { avecVerrouSynchrone } from "../edrSource.js";
import { formaterDateHeure } from "../format.js";
import { t, tn } from "../i18n.js";
import BadgeStatut from "./charte/BadgeStatut.jsx";
import Bouton from "./charte/Bouton.jsx";
import Tableau from "./charte/Tableau.jsx";
import { Loading } from "./State.jsx";

const LIEN_SOURCE_EDR = "/parametres?theme=jetons&onglet=integrations#source-edr";

// Encadre "Propositions de la source EDR (a valider)" sur un ticket de correctif (lot E3b).
// Charge UNIQUEMENT quand le technicien l'ouvre (chaque lecture est tracee et coute ~1 s).
export default function PropositionsEdr({ ticketId, clos, onAppareilsAjoutes }) {
  const verrouAjoutRef = useRef(false);
  const verrouChargementRef = useRef(false);
  const retourRef = useRef(null);
  const btnPrecedenteRef = useRef(null);
  const btnSuivanteRef = useRef(null);
  const indicateurPageRef = useRef(null);

  const [ouvert, setOuvert] = useState(false);
  const [etat, setEtat] = useState("ferme"); // "ferme" | "chargement" | "pret" | "erreur"
  const [errChargement, setErrChargement] = useState(null);
  const [donnees, setDonnees] = useState(null);
  const [niveau, setNiveau] = useState("");
  const [page, setPage] = useState(1);

  const [selection, setSelection] = useState(() => new Set());
  const [envoi, setEnvoi] = useState(false);
  const [msgAjout, setMsgAjout] = useState(null);
  const [errAjout, setErrAjout] = useState(null);

  const charger = useCallback(async (ciblePage = 1, cibleNiveau = "") => {
    await avecVerrouSynchrone(verrouChargementRef, async () => {
      setEtat("chargement");
      setErrChargement(null);
      try {
        const res = await api.get(construireUrlPropositions(ticketId, { page: ciblePage, parPage: PAR_PAGE_DEFAUT, niveau: cibleNiveau }));
        const actif = typeof document !== "undefined" ? document.activeElement : null;
        const focusVersIndicateur = res.total_pages > 1 && (
          (actif === btnSuivanteRef.current && res.page >= res.total_pages)
          || (actif === btnPrecedenteRef.current && res.page <= 1)
        );
        setDonnees(res);
        setPage(res.page);
        setNiveau(cibleNiveau);
        setErrAjout((cur) => reinitialiserErreurAjoutSiSucces(cur, true));
        setEtat("pret");
        if (focusVersIndicateur) {
          indicateurPageRef.current?.focus();
        }
      } catch (ex) {
        setErrChargement(ex?.status === 503 ? t("tickets.edr.erreur_503_lecture") : errorText(ex));
        setEtat("erreur");
      }
    });
  }, [ticketId]);

  const basculerOuverture = (e) => {
    const estOuvert = e.currentTarget.open;
    setOuvert(estOuvert);
    if (estOuvert && etat === "ferme") {
      charger(1, "");
    }
  };

  const changerFiltre = (nouveauNiveau) => {
    if (verrouChargementRef.current || verrouAjoutRef.current) return;
    setMsgAjout(null);
    setErrAjout(null);
    charger(1, nouveauNiveau);
  };

  const changerPage = (nouvellePage) => {
    if (verrouChargementRef.current || verrouAjoutRef.current) return;
    setMsgAjout(null);
    setErrAjout(null);
    charger(nouvellePage, niveau);
  };

  const formaterMessageAjout = (res) => {
    const nbIgnores = (res.ignores || []).length;
    if (!nbIgnores) {
      return tn("tickets.edr.msg_ajout_ok", res.ajoutes);
    }
    const details = resumerIgnores(res.ignores)
      .map(({ motif, nombre }) => tn(`tickets.edr.ignore.${motif}`, nombre))
      .join(", ");
    const txtIgnores = tn("tickets.edr.nb_ignores", nbIgnores);
    if (res.ajoutes > 0) {
      return t("tickets.edr.msg_ajout_avec_ignores", {
        ajoutes: tn("tickets.edr.nb_ajoutes", res.ajoutes),
        ignores: txtIgnores,
        details,
      });
    }
    return t("tickets.edr.msg_aucun_ajoute", { ignores: txtIgnores, details });
  };

  const ajouterSelection = async () => {
    if (clos || selection.size === 0 || verrouChargementRef.current) return;
    await avecVerrouSynchrone(verrouAjoutRef, async () => {
      setEnvoi(true);
      setMsgAjout(null);
      setErrAjout(null);
      try {
        const res = await api.post(`/tickets/${ticketId}/correctif/propositions-edr/ajouter`, {
          machine_edr_ids: Array.from(selection),
        });
        setMsgAjout(formaterMessageAjout(res));
        setSelection(new Set());
        if (res.ajoutes > 0 && typeof onAppareilsAjoutes === "function") {
          onAppareilsAjoutes();
        }
        await charger(page, niveau);
        queueMicrotask(() => retourRef.current?.focus());
      } catch (ex) {
        // Erreur 503 ou 409 (ex. entite changee sous verrou) : selection gardee intacte.
        setErrAjout(ex?.status === 503 ? t("tickets.edr.erreur_503") : errorText(ex));
        queueMicrotask(() => retourRef.current?.focus());
      } finally {
        setEnvoi(false);
      }
    });
  };

  const enChargement = etat === "chargement";
  const premierChargement = estPremierChargementPropositions(donnees, etat);
  const occupe = enChargement || envoi;
  const propositions = donnees?.propositions || [];
  const cochables = idsCochablesVisibles(propositions);
  const toutCoche = tousVisiblesCoches(propositions, selection);
  const totalFiltre = totalPourFiltre(donnees, niveau);
  const { debut, fin } = plageAffichage(donnees?.page || page, donnees?.par_page || PAR_PAGE_DEFAUT, totalFiltre);

  const colonnes = [
    {
      cle: "selection",
      titre: t("tickets.edr.col_selection"),
      classe: "k-edr-prop-col-case",
      rendu: (p) => {
        const cochable = estPropositionCochable(p);
        return (
          <input
            type="checkbox"
            className="k-coche"
            disabled={clos || occupe || !cochable}
            checked={cochable && selection.has(p.machine_edr_id)}
            aria-label={t("tickets.edr.selectionner_nom", { nom: p.nom })}
            onChange={() => setSelection((cur) => basculerSelectionLigne(cur, p.machine_edr_id))}
          />
        );
      },
    },
    {
      cle: "nom",
      titre: t("tickets.edr.col_appareil"),
      classe: "k-edr-prop-col-nom",
      rendu: (p) => (
        <div className="k-edr-prop-appareil">
          <div className="k-edr-prop-ligne-titre">
            <strong><Donnee>{p.nom}</Donnee></strong>
            {p.deja_sur_ticket && <BadgeStatut ton="neutre">{t("tickets.edr.badge_deja")}</BadgeStatut>}
            {p.statut_kikan === "hors_inventaire" && <BadgeStatut ton="attention">{t("tickets.edr.badge_hors_inventaire")}</BadgeStatut>}
            {p.statut_kikan === "ambiguite" && <BadgeStatut ton="attention">{t("tickets.edr.badge_ambiguite")}</BadgeStatut>}
            {p.type_objet === "machine_virtuelle" && <BadgeStatut ton="info">{t("tickets.edr.badge_vm")}</BadgeStatut>}
          </div>
          {p.statut_kikan === "ambiguite" && (
            <div className="k-aide">{t("tickets.edr.texte_ambiguite")}</div>
          )}
          {p.statut_kikan === "hors_inventaire" && (
            <div className="k-aide">{t("tickets.edr.texte_hors_inventaire")}</div>
          )}
          {p.statut_kikan === "rapprochee" && p.cle_rapprochement && (
            <div className="k-aide">{t(`tickets.edr.cle.${p.cle_rapprochement}`)}</div>
          )}
        </div>
      ),
    },
    {
      cle: "justification",
      titre: t("tickets.edr.col_justification"),
      classe: "k-edr-prop-col-justif",
      rendu: (p) => (
        <div className="k-edr-prop-justif">
          <div>
            <BadgeStatut ton={p.niveau === "concerne_cve" ? "danger" : "attention"}>
              {p.niveau === "concerne_cve" ? t("tickets.edr.niveau_cve") : t("tickets.edr.niveau_produit")}
            </BadgeStatut>
          </div>
          {p.cves_trouvees?.length > 0 && (
            <div><Donnee>{p.cves_trouvees.join(", ")}</Donnee></div>
          )}
          {p.logiciels_trouves?.length > 0 && (
            <div className="k-aide"><Donnee>{p.logiciels_trouves.join(", ")}</Donnee></div>
          )}
          {p.niveau === "a_verifier_produit" && (
            <div className="k-aide">{t("tickets.edr.correspondance_approx")}</div>
          )}
          <div className="k-aide">
            {t("tickets.edr.col_derniere_vue")} : {formaterDateHeure(p.derniere_vue_le)}
          </div>
        </div>
      ),
    },
  ];

  return (
    <section className="card k-pile k-edr-prop-carte" aria-labelledby="titre-propositions-edr">
      <details open={ouvert} onToggle={basculerOuverture}>
        <summary className="k-edr-prop-sommaire">
          <h2 id="titre-propositions-edr">{t("tickets.edr.titre")}</h2>
          {!ouvert && <span className="k-aide">{t("tickets.edr.ouvrir_aide")}</span>}
        </summary>

        <div className="k-pile k-edr-prop-corps" aria-busy={enChargement || undefined}>
          {premierChargement && <Loading label={t("tickets.edr.chargement")} />}

          {!donnees && etat === "erreur" && (
            <div className="k-encadre danger k-pile k-encadre-liste" role="alert">
              <p className="k-edr-prop-p">{errChargement || t("tickets.edr.erreur_chargement")}</p>
              <div className="k-rangee">
                <Bouton onClick={() => charger(page, niveau)} disabled={occupe}>{t("tickets.edr.reessayer")}</Bouton>
              </div>
            </div>
          )}

          {donnees && !donnees.source_active && (
            <p className="k-encadre neutre k-edr-prop-p" role="status">
              {t("tickets.edr.source_desactivee")}
            </p>
          )}

          {donnees && donnees.source_active && donnees.avis_importe === false && (
            <p className="k-encadre neutre k-edr-prop-p" role="status">
              {t("tickets.edr.sans_avis_certfr")}
            </p>
          )}

          {donnees && donnees.source_active && donnees.avis_importe !== false && (
            <>
              <div className="k-encadre attention k-pile k-edr-prop-bandeau">
                <p className="k-edr-prop-p">
                  <strong>
                    {donnees.derniere_lecture_le
                      ? t("tickets.edr.derniere_lecture", { date: formaterDateHeure(donnees.derniere_lecture_le) })
                      : t("tickets.edr.aucune_lecture")}
                  </strong>
                  {donnees.couverture_configuree ? (
                    <>
                      {" - "}
                      {t("tickets.edr.couverture", {
                        couvertes: donnees.machines_kikan_couvertes,
                        total: donnees.machines_kikan_total,
                        hors: donnees.nb_hors_couverture,
                      })}
                    </>
                  ) : (
                    <>
                      {" - "}
                      <Link to={LIEN_SOURCE_EDR}>{t("tickets.edr.couverture_non_configuree")}</Link>
                    </>
                  )}
                  {" "}
                  {t("tickets.edr.aucun_ajout_auto")}
                </p>
                {!donnees.couverture_configuree && (
                  <p className="k-aide k-edr-prop-p">
                    {t("tickets.edr.couverture_non_configuree_aide")}
                  </p>
                )}
                <p className="k-edr-prop-p">
                  <strong>{t("tickets.edr.mention_securite")}</strong>
                </p>
                {(donnees.etat_cves === "non_lue" || donnees.etat_logiciels === "non_lue") && (
                  <div className="k-badges" role="status">
                    {donnees.etat_cves === "non_lue" && (
                      <BadgeStatut ton="neutre">{t("tickets.edr.etat_cves_non_lue")}</BadgeStatut>
                    )}
                    {donnees.etat_logiciels === "non_lue" && (
                      <BadgeStatut ton="neutre">{t("tickets.edr.etat_logiciels_non_lue")}</BadgeStatut>
                    )}
                  </div>
                )}
              </div>

              {donnees.donnees_anciennes && donnees.sources_anciennes?.length > 0 && (
                <p className="k-encadre attention k-edr-prop-p" role="status">
                  {t("tickets.edr.alerte_sources_anciennes", {
                    seuil: donnees.seuil_alerte_heures,
                    sources: donnees.sources_anciennes.join(", "),
                  })}
                </p>
              )}

              {donnees.tronque && (
                <p className="k-encadre attention k-edr-prop-p" role="status">
                  {t("tickets.edr.alerte_tronque")}
                  {donnees.motifs_troncature?.length > 0 && (
                    <>
                      {" "}
                      ({donnees.motifs_troncature.map((m) => t(`tickets.edr.troncature.${m}`)).join(", ")})
                    </>
                  )}
                </p>
              )}

              {msgAjout && (
                <p ref={retourRef} tabIndex={-1} className="k-encadre ok k-edr-prop-p" role="status">
                  {msgAjout}
                </p>
              )}

              {errChargement && (
                <div className="k-encadre danger k-edr-prop-erreur-ajout" role="alert">
                  <span>{errChargement}</span>
                  <Bouton petit onClick={() => charger(page, niveau)} disabled={occupe}>
                    {t("tickets.edr.reessayer")}
                  </Bouton>
                </div>
              )}

              {errAjout && (
                <div ref={retourRef} tabIndex={-1} className="k-encadre danger k-edr-prop-erreur-ajout" role="alert">
                  <span>{errAjout}</span>
                  <Bouton petit onClick={() => charger(page, niveau)} disabled={occupe}>
                    {t("tickets.edr.recharger")}
                  </Bouton>
                </div>
              )}

              <div className="k-edr-prop-barre">
                <div className="k-rangee k-edr-prop-filtres" role="group" aria-label={t("tickets.edr.col_niveau")}>
                  <Bouton
                    petit
                    variante={niveau === "" ? "principal" : "secondaire"}
                    aria-pressed={niveau === ""}
                    aria-disabled={occupe ? "true" : undefined}
                    onClick={() => changerFiltre("")}
                  >
                    {t("tickets.edr.filtre_toutes", { n: donnees.total_propositions })}
                  </Bouton>
                  <Bouton
                    petit
                    variante={niveau === "concerne_cve" ? "principal" : "secondaire"}
                    aria-pressed={niveau === "concerne_cve"}
                    aria-disabled={occupe ? "true" : undefined}
                    onClick={() => changerFiltre("concerne_cve")}
                  >
                    {donnees.etat_cves === "non_lue"
                      ? t("tickets.edr.filtre_cve_non_lue")
                      : t("tickets.edr.filtre_cve", { n: donnees.nb_concerne_cve })}
                  </Bouton>
                  <Bouton
                    petit
                    variante={niveau === "a_verifier_produit" ? "principal" : "secondaire"}
                    aria-pressed={niveau === "a_verifier_produit"}
                    aria-disabled={occupe ? "true" : undefined}
                    onClick={() => changerFiltre("a_verifier_produit")}
                  >
                    {donnees.etat_logiciels === "non_lue"
                      ? t("tickets.edr.filtre_produit_non_lue")
                      : t("tickets.edr.filtre_produit", { n: donnees.nb_a_verifier_produit })}
                  </Bouton>
                  {enChargement && (
                    <span className="k-aide" role="status">{t("tickets.edr.rechargement")}</span>
                  )}
                </div>

                {!clos && (
                  <Bouton
                    variante="principal"
                    disabled={selection.size === 0}
                    aria-disabled={selection.size > 0 && occupe ? "true" : undefined}
                    onClick={ajouterSelection}
                  >
                    {t("tickets.edr.btn_ajouter", { n: selection.size })}
                  </Bouton>
                )}
              </div>

              {propositions.length > 0 && (
                <div className="k-edr-prop-selection-barre">
                  <label className="k-case">
                    <input
                      type="checkbox"
                      disabled={clos || occupe || cochables.length === 0}
                      checked={toutCoche}
                      onChange={() => setSelection((cur) => basculerSelectionVisible(propositions, cur))}
                    />
                    <span>{t("tickets.edr.tout_selectionner")}</span>
                  </label>
                  <span className="k-aide">
                    {t("tickets.edr.tri_pagination", {
                      debut,
                      fin,
                      total: totalFiltre,
                      page: donnees.page,
                      pages: Math.max(1, donnees.total_pages),
                      parPage: donnees.par_page,
                    })}
                  </span>
                </div>
              )}

              <Tableau
                legende={t("tickets.edr.legende")}
                legendeMasquee
                colonnes={colonnes}
                lignes={propositions}
                cleLigne={(p) => p.machine_edr_id}
                empilable
                vide={t(cleVidePropositionsEdr(donnees, niveau))}
              />

              {donnees.total_pages > 1 && (
                <div className="k-rangee k-edr-prop-pagination">
                  <Bouton
                    ref={btnPrecedenteRef}
                    petit
                    disabled={donnees.page <= 1}
                    aria-disabled={donnees.page > 1 && occupe ? "true" : undefined}
                    onClick={() => changerPage(donnees.page - 1)}
                  >
                    {t("tickets.edr.page_precedente")}
                  </Bouton>
                  <span ref={indicateurPageRef} tabIndex={-1} className="k-aide">
                    {t("tickets.edr.page_indicateur", { page: donnees.page, pages: donnees.total_pages })}
                  </span>
                  <Bouton
                    ref={btnSuivanteRef}
                    petit
                    disabled={donnees.page >= donnees.total_pages}
                    aria-disabled={donnees.page < donnees.total_pages && occupe ? "true" : undefined}
                    onClick={() => changerPage(donnees.page + 1)}
                  >
                    {t("tickets.edr.page_suivante")}
                  </Bouton>
                </div>
              )}

              <div className="k-pile k-edr-prop-resume">
                <p className="k-aide k-edr-prop-p">
                  {tn("tickets.edr.sans_correspondance", donnees.nb_sans_correspondance)}
                </p>
              </div>
            </>
          )}
        </div>
      </details>
    </section>
  );
}
