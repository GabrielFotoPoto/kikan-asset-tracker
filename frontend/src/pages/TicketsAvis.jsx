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
import { Link, useNavigate } from "react-router-dom";
import { api, errorText } from "../api.js";
import { useAuth } from "../auth.jsx";
import { badgesCompteurAvisEdr, detailsCompteurAvisEdr, doitChargerCompteursAvisEdr } from "../avisEdr.js";
import { alerteLecture, enteteLecture, messageTicket, rangApresRetrait, texteNonLus } from "../avisVeille.js";
import Feuille from "../components/charte/Feuille.jsx";
import ImportAvisCertFr from "../components/ImportAvisCertFr.jsx";
import LienExterne from "../components/LienExterne.jsx";
import ResumeAvis from "../components/ResumeAvis.jsx";
import { Feedback } from "../components/Notifications.jsx";
import Pagination from "../components/Pagination.jsx";
import { Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import { useCompteurs } from "../compteurs.jsx";
import { formaterDate, formaterDateHeure } from "../format.js";
import { t, tn } from "../i18n.js";
import { lienHttps } from "../support.js";
import { pagination } from "../tableau.js";

const PAR_PAGE = 50;
const LIEN_SOURCE_EDR = "/parametres?theme=jetons&onglet=integrations#source-edr";
const lirePage = (statut, page) => api.get(`/correctifs/avis?statut=${statut}&limit=${PAR_PAGE}&offset=${(page - 1) * PAR_PAGE}`);

// Avis CERT-FR proposes par la veille : creer le ticket, ecarter (un ou plusieurs), retablir. Titre et resume viennent de
// l'exterieur : ils ne sont rendus que comme du texte.
export default function TicketsAvis() {
  const navigate = useNavigate();
  const { user } = useAuth();
  const { recharger: rechargerCompteurs } = useCompteurs();
  const [donnees, setDonnees] = useState(null);
  const [peutImporter, setPeutImporter] = useState(false);
  const [importOuvert, setImportOuvert] = useState(false);
  const [pages, setPages] = useState({ aValider: 1, ecartes: 1 });
  const [choisis, setChoisis] = useState(() => new Set());
  const [message, setMessage] = useState(null);
  const [err, setErr] = useState(null);
  const [envoi, setEnvoi] = useState(false);
  const [edrEtat, setEdrEtat] = useState(null);
  const [edrErr, setEdrErr] = useState(false);
  const titre = useRef(null);
  const listes = { aValider: useRef(null), ecartes: useRef(null) };
  const resumeEcartes = useRef(null);
  const focus = useRef(null);
  const demande = useRef(0);
  const demandeEdr = useRef(0);
  const edrEtatRef = useRef(null);
  const edrCacheRef = useRef(new Map());

  const charger = useCallback(async () => {
    const numero = ++demande.current;
    try {
      const [aValider, ecartes] = await Promise.all([
        lirePage("a_valider", pages.aValider),
        lirePage("ecarte", pages.ecartes),
      ]);
      if (numero !== demande.current) return;
      const derniere = (liste) => pagination(liste.total, Number.MAX_SAFE_INTEGER, PAR_PAGE).page;
      // La derniere ligne d'une page vient d'etre traitee : revenir a la page qui existe.
      if (pages.aValider > derniere(aValider) || pages.ecartes > derniere(ecartes)) {
        setPages({ aValider: Math.min(pages.aValider, derniere(aValider)), ecartes: Math.min(pages.ecartes, derniere(ecartes)) });
        return;
      }
      setDonnees({ veille: aValider.veille, aValider, ecartes });
      setChoisis((c) => new Set(aValider.lignes.map((a) => a.reference).filter((r) => c.has(r))));
    } catch (e) {
      if (numero === demande.current) setErr(errorText(e));
    }
  }, [pages]);

  useEffect(() => {
    if (user?.role !== "informatique") { setPeutImporter(false); return; }
    api.get("/tickets/natures")
      .then((natures) => setPeutImporter(Array.isArray(natures) && natures.some((n) => n.suivi_correctif && n.actif)))
      .catch(() => {});
  }, [user?.role]);

  useEffect(() => { charger(); }, [charger]);

  // Compteurs EDR charges apres la liste "a valider" : un calcul lent ou une panne ne bloque jamais les avis.
  const refsAValiderCle = (donnees?.aValider?.lignes || []).map((a) => a.reference).join(",");
  useEffect(() => {
    const refs = refsAValiderCle ? refsAValiderCle.split(",") : [];
    if (refs.length === 0) {
      demandeEdr.current += 1;
      edrEtatRef.current = null;
      edrCacheRef.current.clear();
      setEdrEtat(null);
      setEdrErr(false);
      return;
    }
    if (!doitChargerCompteursAvisEdr(refs, edrEtatRef.current, edrCacheRef.current)) {
      return;
    }
    const numero = ++demandeEdr.current;
    setEdrErr(false);
    api.post("/correctifs/avis/compteurs-edr", { references: refs })
      .then((res) => {
        if (numero !== demandeEdr.current) return;
        if (res?.source_active === false) {
          edrCacheRef.current.clear();
        } else {
          for (const c of (res?.compteurs || [])) {
            edrCacheRef.current.set(c.reference, c);
          }
        }
        edrEtatRef.current = res;
        setEdrEtat(res);
      })
      .catch(() => {
        if (numero !== demandeEdr.current) return;
        edrEtatRef.current = null;
        edrCacheRef.current.clear();
        setEdrEtat(null);
        setEdrErr(true);
      });
  }, [refsAValiderCle]);

  // Un bouton disparu avec sa ligne ne doit pas renvoyer le focus en haut de page.
  useEffect(() => {
    if (!donnees || !focus.current) return;
    const { liste, rang } = focus.current;
    focus.current = null;
    const lignes = listes[liste].current?.querySelectorAll("li") || [];
    const suivant = rangApresRetrait(rang, lignes.length);
    const cible = suivant !== null ? lignes[suivant].querySelector("button")
      : liste === "ecartes" ? resumeEcartes.current : titre.current;
    cible?.focus();
  }, [donnees]);

  const agir = async (liste, rang, action) => {
    if (envoi) return;
    setEnvoi(true);
    setErr(null);
    setMessage(null);
    focus.current = { liste, rang };
    try {
      setMessage(await action());
      rechargerCompteurs(true);
    } catch (e) {
      setErr(errorText(e));
    }
    await charger();
    setEnvoi(false);
  };

  const rangDe = (liste, reference) => donnees[liste].lignes.findIndex((a) => a.reference === reference);

  const creer = (avis) => agir("aValider", rangDe("aValider", avis.reference), async () => {
    const r = await api.post(`/correctifs/avis/${avis.reference}/ticket`);
    return { ...messageTicket(r, avis.reference), sansAvis: !r.avis_importe, ticketId: r.ticket_id };
  });

  const ecarter = (references) => agir("aValider", rangDe("aValider", references[0]), async () => {
    await api.post("/correctifs/avis/ecarter", { references });
    return {
      texte: references.length === 1 ? t("tickets.avis.un_ecarte", { reference: references[0] })
        : t("tickets.avis.plusieurs_ecartes", { n: references.length }),
    };
  });

  const retablir = (avis) => agir("ecartes", rangDe("ecartes", avis.reference), async () => {
    await api.post("/correctifs/avis/retablir", { references: [avis.reference] });
    return { texte: t("tickets.avis.retabli", { reference: avis.reference }) };
  });

  const basculer = (reference) => setChoisis((c) => {
    const suivant = new Set(c);
    if (!suivant.delete(reference)) suivant.add(reference);
    return suivant;
  });

  const entete = (
    <div className="k-entete-page">
      <h1 ref={titre} tabIndex={-1}>{t("cadre.nav.item.vulnerabilites")}</h1>
      {peutImporter && (
        <div className="k-rangee">
          <Bouton onClick={() => setImportOuvert(true)}>{t("tickets.certfr.bouton")}</Bouton>
        </div>
      )}
    </div>
  );
  const feuilleImport = (
    <Feuille ouverte={importOuvert} onFermer={() => setImportOuvert(false)} titre={t("tickets.certfr.feuille_titre")}>
      <ImportAvisCertFr onFermer={() => setImportOuvert(false)}
                        onCree={(cree) => { setImportOuvert(false); rechargerCompteurs(true); navigate(`/tickets/${cree.ticket_id}`); }} />
    </Feuille>
  );
  if (!donnees) {
    return <div>{entete}<Feedback err={err} />{!err && <Loading label={t("tickets.avis.chargement")} />}{feuilleImport}</div>;
  }

  const { veille, aValider, ecartes } = donnees;
  const lecture = enteteLecture(veille);
  const alerte = alerteLecture(veille);
  const nonLus = texteNonLus(veille.non_lus);
  const listeOfficielle = lienHttps(veille.non_lus.url_liste);
  const tousChoisis = aValider.lignes.length > 0 && choisis.size === aValider.lignes.length;

  const ligne = (avis, ecarte) => {
    const compteurEdr = !ecarte && edrEtat?.source_active ? edrCacheRef.current.get(avis.reference) : null;
    const badgesEdr = compteurEdr ? badgesCompteurAvisEdr(compteurEdr, edrEtat) : [];
    const detailsEdr = compteurEdr ? detailsCompteurAvisEdr(compteurEdr, edrEtat) : "";
    return (
      <li key={avis.reference} className={ecarte ? "k-avis sans-case" : "k-avis"}>
        {!ecarte && (
          <label className="k-avis-case">
            <input type="checkbox" checked={choisis.has(avis.reference)} onChange={() => basculer(avis.reference)}
                   aria-label={t("tickets.avis.selectionner", { reference: avis.reference })} />
          </label>
        )}
        <div className="k-avis-corps">
          <p className="k-badges">
            <BadgeStatut ton={avis.type === "alerte" ? "attention" : "neutre"}>{t(`tickets.avis.type.${avis.type}`)}</BadgeStatut>
            <span className="k-id">{avis.reference}</span>
          </p>
          <h3>{avis.titre}</h3>
          <ResumeAvis texte={avis.resume} />
          <p className="muted">
            {t("tickets.avis.publie", { date: formaterDate(avis.publie_le) })}
            {ecarte && ` ${t("tickets.avis.ecarte_le", { date: formaterDate(avis.traite_le).slice(0, 10) })}`}
          </p>
          {badgesEdr.length > 0 && (
            <div className="k-avis-edr-ligne">
              {badgesEdr.map((b, idx) => (
                <BadgeStatut key={`${avis.reference}-edr-${idx}`} ton={b.ton}>{b.texte}</BadgeStatut>
              ))}
              {detailsEdr && <span className="k-aide">{detailsEdr}</span>}
            </div>
          )}
          <div className="k-rangee">
            {ecarte ? (
              <Bouton onClick={() => retablir(avis)} disabled={envoi}>
                {t("tickets.avis.retablir")}<span className="visually-hidden"> : {avis.reference}</span>
              </Bouton>
            ) : (
              <>
                <Bouton variante="principal" onClick={() => creer(avis)} disabled={envoi}>
                  {t("tickets.avis.creer")}<span className="visually-hidden"> : {avis.reference}</span>
                </Bouton>
                <Bouton onClick={() => ecarter([avis.reference])} disabled={envoi}>
                  {t("tickets.avis.ecarter")}<span className="visually-hidden"> : {avis.reference}</span>
                </Bouton>
              </>
            )}
            {lienHttps(avis.lien) && (
              <LienExterne href={lienHttps(avis.lien)}>
                {t("tickets.avis.avis_officiel")}<span className="visually-hidden"> : {avis.reference}</span>
              </LienExterne>
            )}
          </div>
        </div>
      </li>
    );
  };

  const barrePages = (liste, donneesListe) => (donneesListe.total > PAR_PAGE && (
    <Pagination pag={pagination(donneesListe.total, pages[liste], PAR_PAGE)} objet={t("tickets.avis.type.avis").toLowerCase()}
                objetPluriel={t("tickets.avis.pluriel")} onPage={(n) => setPages((p) => ({ ...p, [liste]: n }))} />
  ));

  return (
    <div>
      {entete}
      <Feedback err={err} />
      {lecture && <p className="muted">{lecture}</p>}
      <div className="k-pile">
        {alerte && (
          <div className="k-encadre attention k-avis-alerte" role="status">
            <p><strong>{alerte.titre}</strong> {alerte.derniere}</p>
            <p>{t("tickets.avis.echec_suite")}</p>
          </div>
        )}
        {nonLus && (
          <div className="k-encadre attention k-avis-alerte" role="status">
            <p><strong>{nonLus}</strong></p>
            {listeOfficielle && <p><LienExterne href={listeOfficielle}>{t("tickets.avis.liste_officielle")}</LienExterne></p>}
          </div>
        )}
        {!veille.active && (
          <div className="k-encadre neutre k-avis-alerte">
            <p><strong>{t("tickets.avis.inactive_titre")}</strong> {t("tickets.avis.inactive_texte")}</p>
            <p><Link to="/parametres?onglet=tickets">{t("tickets.avis.ouvrir_reglage")}</Link></p>
          </div>
        )}
        {edrErr && (
          <div className="k-encadre neutre k-avis-alerte" role="status">
            <p>{t("tickets.avis.edr_bandeau_erreur")}</p>
          </div>
        )}
        {edrEtat && !edrEtat.source_active && (
          <div className="k-encadre neutre k-avis-edr-bandeau" role="status">
            <p>
              <strong>{t("tickets.avis.edr_bandeau_desactivee")}</strong>{" "}
              <Link to={LIEN_SOURCE_EDR}>{t("tickets.avis.edr_bandeau_reglages")}</Link>
            </p>
            <BadgeStatut ton="attention">{t("tickets.avis.edr_mention_securite")}</BadgeStatut>
          </div>
        )}
        {edrEtat && edrEtat.source_active && (
          <>
            <div className="k-encadre neutre k-avis-edr-bandeau" role="status">
              <p>
                <strong>{t("tickets.avis.edr_bandeau_titre")}</strong>{" "}
                {edrEtat.derniere_lecture_le
                  ? t("tickets.avis.edr_bandeau_derniere_lecture", { date: formaterDateHeure(edrEtat.derniere_lecture_le) })
                  : t("tickets.avis.edr_bandeau_aucune_lecture")}
                {" - "}
                {edrEtat.couverture_configuree ? (
                  t("tickets.avis.edr_bandeau_couverture", {
                    couvertes: edrEtat.machines_kikan_couvertes,
                    total: edrEtat.machines_kikan_total,
                    hors: edrEtat.nb_hors_couverture,
                  })
                ) : (
                  <Link to={LIEN_SOURCE_EDR}>{t("tickets.avis.edr_bandeau_couverture_non_configuree")}</Link>
                )}
                {edrEtat.nb_hors_inventaire > 0 && ` ${tn("tickets.avis.edr_bandeau_hors_inventaire", edrEtat.nb_hors_inventaire)}`}
              </p>
              <BadgeStatut ton="attention">{t("tickets.avis.edr_mention_securite")}</BadgeStatut>
            </div>
            {edrEtat.donnees_anciennes && edrEtat.sources_anciennes?.length > 0 && (
              <div className="k-encadre attention k-avis-alerte" role="status">
                <p>
                  {t("tickets.avis.edr_bandeau_anciennes", {
                    seuil: edrEtat.seuil_alerte_heures,
                    sources: edrEtat.sources_anciennes.join(", "),
                  })}
                </p>
              </div>
            )}
          </>
        )}
        <div role="status">
          {message && (
            <p className={`k-encadre ${message.attention ? "attention" : "ok"}`}>
              <span>{message.texte}{message.sansAvis && ` ${t("tickets.avis.ticket_sans_avis")}`}</span>
              {message.ticketId && <Link to={`/tickets/${message.ticketId}`}>{t("tickets.avis.ouvrir_ticket")}</Link>}
            </p>
          )}
        </div>

        {aValider.total === 0 ? <p className="k-encadre neutre">{t("tickets.avis.vide")}</p> : (
          <>
            <h2>{t("tickets.avis.liste")}</h2>
            <div className="k-rangee k-entre">
              <label className="k-case">
                <input type="checkbox" checked={tousChoisis}
                       ref={(el) => { if (el) el.indeterminate = choisis.size > 0 && !tousChoisis; }}
                       onChange={() => setChoisis(tousChoisis ? new Set() : new Set(aValider.lignes.map((a) => a.reference)))} />
                <span>{t("tickets.avis.tout_selectionner")}</span>
              </label>
              <Bouton onClick={() => ecarter([...choisis])} disabled={envoi || choisis.size === 0}>
                {choisis.size ? t("tickets.avis.ecarter_selection_n", { n: choisis.size }) : t("tickets.avis.ecarter_selection")}
              </Bouton>
            </div>
            <ul className="k-liste-avis" aria-label={t("tickets.avis.liste")} ref={listes.aValider}>
              {aValider.lignes.map((a) => ligne(a, false))}
            </ul>
            {barrePages("aValider", aValider)}
          </>
        )}

        <details>
          <summary ref={resumeEcartes}>{t("tickets.avis.ecartes", { n: ecartes.total })}</summary>
          {ecartes.total === 0 ? <p className="k-aide">{tn("tickets.avis.ecartes_vide", veille.conservation_jours)}</p> : (
            <>
              <ul className="k-liste-avis" aria-label={t("tickets.avis.liste_ecartes")} ref={listes.ecartes}>
                {ecartes.lignes.map((a) => ligne(a, true))}
              </ul>
              {barrePages("ecartes", ecartes)}
            </>
          )}
        </details>

        <p className="k-aide">
          {veille.derniere_lecture ? t("tickets.avis.source", { date: formaterDate(veille.derniere_lecture).slice(0, 10) })
            : t("tickets.avis.source_sans_date")}
        </p>
      </div>
      {feuilleImport}
    </div>
  );
}
