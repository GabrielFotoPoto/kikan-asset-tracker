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
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, champErreur, errorText } from "../api.js";
import Autocomplete from "../components/Autocomplete.jsx";
import ImportAvisCertFr from "../components/ImportAvisCertFr.jsx";
import { Feedback } from "../components/Notifications.jsx";
import Pagination from "../components/Pagination.jsx";
import { Empty, Loading, useFocusErreur } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import BadgeSuspicion from "../components/charte/BadgeSuspicion.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import CarteChiffre from "../components/charte/CarteChiffre.jsx";
import Champ from "../components/charte/Champ.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Segmente from "../components/charte/Segmente.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { choixCorrespond, corpsRechercheChoix, libelleSalarieChoix } from "../choixRecherche.js";
import { useCompteurs } from "../compteurs.jsx";
import { CRITICITE_TICKET_LABELS, STATUT_TICKET_LABELS, libelleCanalTicket } from "../format.js";
import { t, tn } from "../i18n.js";
import { SUSPICIONS_FILTRE, corpsRechercheTickets, dernierePageDepassee, estCampagne, expediteurInconnu, etatSuspicion, filtrerTicketsParType, filtresSansResultatPossible, identifiantMateriel, libelleMails, nomMateriel, pageValide, texteCampagnesSecurite, texteEcheanceCorrectif, tonEcheanceCorrectif } from "../support.js";
import { pagination } from "../tableau.js";
import { conserverAssetPourSalarie, grouperParType, menuMaterielAffecte } from "../ticketsMateriel.js";
import { useTableau } from "../useTableau.js";

const FORMULAIRE_VIDE = {
  nature_code: "", criticite: "moyenne", user_id: "", asset_id: "", materiel_hors_affectation: false,
  salarie_texte: "", salarie_libelle: "", materiel_texte: "", materiel_libelle: "",
  titre: "", description: "", signaler_securite: false,
};

// Sans materiel retenu, le texte du champ de recherche materiel est vide lui aussi.
const sansMaterielAbsent = (f) => (f.asset_id ? f : { ...f, materiel_texte: "", materiel_libelle: "" });

// Tickets (informatique) : chiffres du support, filtres, liste navigable au clavier (Entree ouvre la fiche) ; un ticket
// se cree dans une feuille (bouton principal, ou lien ?nouveau=1 de la palette) et la creation ouvre sa fiche.
export default function Tickets() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { taille, page, changerTaille, changerPage } = useTableau(searchParams, setSearchParams, []);
  const pageDemandee = pageValide(page);
  const { recharger: rechargerCompteurs } = useCompteurs();

  const [items, setItems] = useState(null);
  const [total, setTotal] = useState(0);
  const [pageAffichee, setPageAffichee] = useState(pageDemandee);
  const [tailleAffichee, setTailleAffichee] = useState(taille);
  const [tentative, setTentative] = useState(0);
  const [compteurs, setCompteurs] = useState(null);
  const [natures, setNatures] = useState([]);
  const [assetsSalarie, setAssetsSalarie] = useState([]);
  const [err, setErr] = useState(null);
  const [filtres, setFiltres] = useState({ statut: "", nature: "", criticite: "", securite: "", suspicion: "", q: "" });
  const [typeTicket, setTypeTicket] = useState("tous");
  const [feuilleOuverte, setFeuilleOuverte] = useState(() => searchParams.get("nouveau") === "1");
  const [form, setForm] = useState(FORMULAIRE_VIDE);
  const [errFeuille, setErrFeuille] = useState(null);
  const [champErr, setChampErr] = useState(null);
  useFocusErreur(errFeuille, champErr);
  const [envoi, setEnvoi] = useState(false);
  const [importOuvert, setImportOuvert] = useState(false);
  const demande = useRef(0);

  useEffect(() => { if (searchParams.get("nouveau") === "1") setFeuilleOuverte(true); }, [searchParams]);

  const chargerCompteurs = useCallback(() => {
    api.get("/tickets/compteurs").then(setCompteurs).catch(() => {});
  }, []);

  useEffect(() => { chargerCompteurs(); }, [chargerCompteurs]);

  const load = useCallback(async () => {
    // Une reponse tardive d'une ancienne demande ne doit pas ecraser la plus recente.
    const numero = ++demande.current;
    try {
      // POST : le terme cherche (souvent un nom de salarie) reste dans le corps, hors de l'adresse et des journaux d'acces.
      const liste = await api.post("/tickets/recherche", corpsRechercheTickets({
        ...filtres, limit: taille, offset: (pageDemandee - 1) * taille,
      }));
      if (numero !== demande.current) return;
      const n = Number(liste.total) || 0;
      const derniere = dernierePageDepassee(n, pageDemandee, taille);
      if (derniere !== null) {
        changerPage(derniere);
        return;
      }
      setItems(liste.items || []);
      setTotal(n);
      setPageAffichee(pageDemandee);
      setTailleAffichee(taille);
      setErr(null);
    } catch (e) {
      if (numero !== demande.current) return;
      setErr(errorText(e));
      setItems((x) => x ?? []);
    }
  }, [filtres, taille, pageDemandee, tentative]);

  useEffect(() => { load(); }, [load]);

  const actualiser = () => { chargerCompteurs(); load(); };
  const allerPage = (n) => {
    if (n === pageDemandee) setTentative((c) => c + 1);
    else changerPage(n);
  };
  const pag = pagination(total, pageAffichee, tailleAffichee);

  useEffect(() => {
    // Seules les natures sont chargees : salaries et materiel se cherchent a la frappe (POST /palette, un seul groupe).
    api.get("/tickets/natures").then((n) => setNatures(n || [])).catch(() => {});
  }, []);

  // Materiel affecte au salarie choisi : la liste proposee s'y limite, sauf « Autre matériel » (ticketsMateriel.js).
  useEffect(() => {
    const demande = form.user_id;
    setAssetsSalarie([]);
    if (!demande) return undefined;
    let annule = false;
    api.get(`/tickets/materiel-salarie/${demande}`)
      .then((rows) => {
        if (annule) return;
        const liste = Array.isArray(rows) ? rows : [];
        setAssetsSalarie(liste);
        setForm((f) => (String(f.user_id) !== String(demande) || f.materiel_hors_affectation
          ? f : sansMaterielAbsent({ ...f, asset_id: conserverAssetPourSalarie(f.asset_id, liste) })));
      })
      .catch(() => { if (!annule) setAssetsSalarie([]); });
    return () => { annule = true; };
  }, [form.user_id]);

  const filtrer = (cle) => (e) => {
    setFiltres((f) => ({ ...f, [cle]: e.target.value }));
    if (pageDemandee !== 1) changerPage(1);
  };
  const set = (cle) => (e) => setForm((f) => ({ ...f, [cle]: e.target.value }));

  // Changer de salarie (ou l'effacer) vide le materiel, sauf « hors affectation » deja coche ; sans salarie, la case retombe.
  const avecSalarie = (f, userId) => sansMaterielAbsent({
    ...f, user_id: userId,
    asset_id: f.materiel_hors_affectation ? f.asset_id : "",
    materiel_hors_affectation: userId ? f.materiel_hors_affectation : false,
  });
  // Modifier le texte apres un choix annule ce choix : jamais de salarie ou de materiel pris sur un texte libre.
  const saisirSalarie = (texte) => setForm((f) => (f.user_id && texte !== f.salarie_libelle
    ? { ...avecSalarie(f, ""), salarie_texte: texte, salarie_libelle: "" } : { ...f, salarie_texte: texte }));
  const choisirSalarie = (item) => setForm((f) => ({ ...avecSalarie(f, String(item.id)), salarie_texte: item.nom, salarie_libelle: item.nom }));
  const saisirMateriel = (texte) => setForm((f) => (f.asset_id && texte !== f.materiel_libelle
    ? { ...f, asset_id: "", materiel_texte: texte, materiel_libelle: "" } : { ...f, materiel_texte: texte }));
  const choisirMateriel = (item) => setForm((f) => ({ ...f, asset_id: String(item.id), materiel_texte: item.nom, materiel_libelle: item.nom }));
  const chercher = (groupe, libelle) => async (q) => {
    const rep = await api.post("/palette", corpsRechercheChoix(groupe, q));
    return (rep.resultats?.[groupe] || []).map((x) => ({ id: x.id, nom: libelle(x) }));
  };

  const choisirNature = (e) => {
    const code = e.target.value;
    const nat = natures.find((n) => n.code === code);
    setForm((f) => ({ ...f, nature_code: code, signaler_securite: nat?.signale_securite ? true : f.signaler_securite }));
  };

  const basculerHorsAffectation = (e) => {
    const coche = e.target.checked;
    setForm((f) => sansMaterielAbsent({ ...f, materiel_hors_affectation: coche, asset_id: coche ? f.asset_id : conserverAssetPourSalarie(f.asset_id, assetsSalarie) }));
  };

  const fermer = () => {
    setFeuilleOuverte(false);
    setErrFeuille(null);
    if (searchParams.get("nouveau")) setSearchParams({});
  };
  const ouvrir = () => { setForm(FORMULAIRE_VIDE); setErrFeuille(null); setFeuilleOuverte(true); };

  const menuAffecte = menuMaterielAffecte({ userId: form.user_id, horsAffectation: form.materiel_hors_affectation });
  // Un texte tape sans suggestion choisie n'est jamais transforme en salarie ou en materiel : on demande de choisir.
  const choixManquant = () => {
    if (form.salarie_texte.trim() && !(form.user_id && choixCorrespond(form.salarie_texte, { libelle: form.salarie_libelle }))) return t("tickets.liste.salarie_a_choisir");
    if (!menuAffecte && form.materiel_texte.trim() && !(form.asset_id && choixCorrespond(form.materiel_texte, { libelle: form.materiel_libelle }))) return t("tickets.liste.materiel_a_choisir");
    return null;
  };

  const creer = async (e) => {
    e.preventDefault();
    if (envoi) return;
    setErrFeuille(null);
    const refus = choixManquant();
    if (refus) { setErrFeuille(refus); return; }
    setEnvoi(true);
    try {
      const cree = await api.post("/tickets", {
        nature_code: form.nature_code,
        criticite: form.criticite,
        user_id: form.user_id ? Number(form.user_id) : null,
        asset_id: form.asset_id ? Number(form.asset_id) : null,
        materiel_hors_affectation: Boolean(form.user_id && form.materiel_hors_affectation),
        titre: form.titre,
        description: form.description || null,
        signaler_securite: form.signaler_securite,
      });
      setFeuilleOuverte(false);
      rechargerCompteurs();
      navigate(`/tickets/${cree.id}`);
    } catch (ex) {
      setErrFeuille(errorText(ex));
      setChampErr(champErreur(ex));
    } finally {
      setEnvoi(false);
    }
  };

  const messagesRecherche = {
    court: t("tickets.liste.recherche_court"), indisponible: t("tickets.liste.recherche_indisponible"), aucun: t("tickets.liste.recherche_aucun"),
  };
  const libelleMateriel = !form.user_id ? t("tickets.liste.materiel_tout_parc")
    : form.materiel_hors_affectation ? t("tickets.liste.materiel_hors_affectation") : t("tickets.liste.materiel_affecte");

  const securiteOptions = [
    ["signale", t("tickets.liste.securite_signale")],
    ["incident", t("tickets.liste.securite_incident")],
    ["sans_suite", t("tickets.liste.securite_sans_suite")],
    ["aucun", t("tickets.liste.securite_aucun")],
  ];

  const colonnes = [
    { cle: "reference", titre: t("tickets.liste.colonne.reference"), rendu: (tk) => <Link to={`/tickets/${tk.id}`} className="k-id">{tk.reference}</Link> },
    {
      cle: "titre", titre: t("tickets.liste.colonne.titre"), rendu: (tk) => (
        <div className="k-pile k-serre">
          <span className="k-badges">
            <strong>{tk.titre}</strong>
            {estCampagne(tk) && <BadgeStatut ton="info">{libelleMails(tk.nb_mails)}</BadgeStatut>}
          </span>
          <span className="muted">{tk.nature_libelle} - {libelleCanalTicket(tk.canal)}{tk.demandeur_verifie ? "" : t("tickets.liste.non_verifie")}</span>
        </div>
      ),
    },
    {
      cle: "salarie", titre: t("tickets.liste.colonne.salarie"), rendu: (tk) => (
        <div className="k-pile k-serre">
          <span>{tk.user_nom || <span className="muted">{t(expediteurInconnu(tk) ? "tickets.liste.expediteur_inconnu" : "tickets.liste.interne_it")}</span>}</span>
          {tk.materiel_modele && <span className="muted">{tk.materiel_marque} {tk.materiel_modele}</span>}
        </div>
      ),
    },
    { cle: "criticite", titre: t("tickets.liste.colonne.criticite"), rendu: (tk) => <BadgeStatut domaine="ticket_criticite" code={tk.criticite} /> },
    {
      cle: "statut", titre: t("tickets.liste.colonne.statut"), rendu: (tk) => {
        const txtCor = texteEcheanceCorrectif(tk.correctif);
        return (
          <span className="k-badges">
            <BadgeStatut domaine="ticket" code={tk.statut} />
            {txtCor && <BadgeStatut ton={tonEcheanceCorrectif(tk.correctif)}>{txtCor}</BadgeStatut>}
            {tk.hors_delai && <BadgeStatut ton="attention">{t("tickets.liste.hors_delai")}</BadgeStatut>}
          </span>
        );
      },
    },
    {
      cle: "securite", titre: t("tickets.liste.colonne.securite"),
      rendu: (tk) => (tk.niveau_securite === "aucun" && !etatSuspicion(tk) ? "-" : (
        <span className="k-badges">
          {tk.niveau_securite !== "aucun" && <BadgeStatut domaine="ticket_securite" code={tk.niveau_securite} />}
          <BadgeSuspicion ticket={tk} />
        </span>
      )),
    },
  ];

  const filtresActifs = Object.values(filtres).some(Boolean) || typeTicket !== "tous";
  const itemsVisibles = items ? filtrerTicketsParType(items, typeTicket, natures) : null;

  return (
    <div>
      <div className="k-entete-page">
        <h1>{t("tickets.liste.titre")}</h1>
        <div className="k-rangee">
          {natures.some((n) => n.suivi_correctif && n.actif) && <Bouton onClick={() => setImportOuvert(true)}>{t("tickets.certfr.bouton")}</Bouton>}
          <Bouton variante="principal" onClick={ouvrir}>{t("tickets.liste.nouveau_bouton")}</Bouton>
        </div>
      </div>
      <Feedback err={err} />

      {compteurs && (
        <ul className="k-chiffres" aria-label={t("tickets.liste.aria_chiffres")}>
          <CarteChiffre valeur={compteurs.nouveaux} libelle={t("tickets.liste.chiffre_nouveaux")} />
          <CarteChiffre valeur={compteurs.en_cours} libelle={t("tickets.liste.chiffre_en_cours")} />
          <CarteChiffre valeur={compteurs.en_attente} libelle={t("tickets.liste.chiffre_en_attente")} />
          <CarteChiffre valeur={compteurs.securite_a_qualifier} libelle={t("tickets.liste.chiffre_securite")}
                        alerte={compteurs.securite_a_qualifier > 0} aide={compteurs.securite_a_qualifier > 0
                          ? [t("tickets.liste.chiffre_securite_aide"), texteCampagnesSecurite(compteurs)].filter(Boolean).join(", ") : undefined} />
          <CarteChiffre valeur={compteurs.hors_delai} libelle={t("tickets.liste.chiffre_hors_delai")}
                        alerte={compteurs.hors_delai > 0} aide={compteurs.hors_delai > 0 ? t("tickets.liste.chiffre_hors_delai_aide") : undefined} />
        </ul>
      )}

      <section className="card" aria-label={t("tickets.liste.aria_filtres")}>
        <div className="k-filtres">
          <Champ libelle={t("commun.rechercher")} type="search" value={filtres.q} onChange={filtrer("q")}
                 placeholder={t("tickets.liste.placeholder_recherche")} className="k-filtre-large" />
          <Champ libelle={t("tickets.liste.filtre_statut")} element="select" value={filtres.statut} onChange={filtrer("statut")}>
            <option value="">{t("tickets.liste.filtre_tous")}</option>
            {Object.entries(STATUT_TICKET_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Champ>
          <Champ libelle={t("tickets.liste.filtre_nature")} element="select" value={filtres.nature} onChange={filtrer("nature")}>
            <option value="">{t("tickets.liste.filtre_toutes")}</option>
            {natures.map((n) => <option key={n.code} value={n.code}>{n.libelle}</option>)}
          </Champ>
          <Champ libelle={t("tickets.liste.filtre_criticite")} element="select" value={filtres.criticite} onChange={filtrer("criticite")}>
            <option value="">{t("tickets.liste.filtre_toutes")}</option>
            {Object.entries(CRITICITE_TICKET_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Champ>
          <Champ libelle={t("tickets.liste.filtre_securite")} element="select" value={filtres.securite} onChange={filtrer("securite")}>
            <option value="">{t("tickets.liste.filtre_tous")}</option>
            {securiteOptions.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Champ>
          <Champ libelle={t("tickets.liste.filtre_suspicion")} element="select" value={filtres.suspicion} onChange={filtrer("suspicion")}>
            <option value="">{t("tickets.liste.filtre_toutes")}</option>
            {SUSPICIONS_FILTRE.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Champ>
        </div>
      </section>

      <section className="card" aria-labelledby="titre-liste-tickets">
        <div className="k-entete-liste">
          <h2 id="titre-liste-tickets">{t("tickets.liste.section_titre")}</h2>
          <Segmente libelle={t("tickets.type.libelle")} options={[["tous", t("tickets.type.tous")], ["demande", t("tickets.type.demande")], ["correctif", t("tickets.type.correctif")]]}
                    valeur={typeTicket} onChange={setTypeTicket} />
          {itemsVisibles && <p className="muted" role="status"><strong>{tn("tickets.liste.compteur", typeTicket === "tous" ? total : itemsVisibles.length)}</strong></p>}
        </div>
        {itemsVisibles === null ? <Loading label={t("tickets.liste.chargement")} />
          : itemsVisibles.length === 0 ? (
            <Empty title={filtresActifs ? t("tickets.liste.vide_filtre_titre") : t("tickets.liste.vide_titre")}
                   hint={filtresActifs ? [filtresSansResultatPossible(filtres) && t("tickets.liste.explication_suspicion_qualifiee"), t("tickets.liste.vide_filtre_aide")].filter(Boolean).join(" ") : t("tickets.liste.vide_aide")} />
          ) : (
            <>
              <p className="muted">{t("tickets.liste.aide_ouverture")}</p>
              <Tableau legende={t("tickets.liste.titre")} legendeMasquee colonnes={colonnes} lignes={itemsVisibles} empilable
                       onOuvrir={(tk) => navigate(`/tickets/${tk.id}`)} onActualiser={actualiser} />
              <Pagination pag={pag} taille={tailleAffichee} onTaille={changerTaille} onPage={allerPage} />
            </>
          )}
      </section>

      <Feuille ouverte={importOuvert} onFermer={() => setImportOuvert(false)} titre={t("tickets.certfr.feuille_titre")}>
        <ImportAvisCertFr onFermer={() => setImportOuvert(false)}
                          onCree={(cree) => { setImportOuvert(false); rechargerCompteurs(); navigate(`/tickets/${cree.ticket_id}`); }} />
      </Feuille>

      <Feuille ouverte={feuilleOuverte} onFermer={fermer} titre={t("tickets.liste.feuille_titre")}>
        <form className="k-formulaire k-grille-form" onSubmit={creer}>
          <p className="k-aide k-pleine">{t("tickets.liste.feuille_aide")}</p>
          <Champ libelle={t("tickets.liste.filtre_nature")} element="select" value={form.nature_code} onChange={choisirNature} required>
            <option value="">{t("tickets.liste.choisir")}</option>
            {natures.map((n) => <option key={n.code} value={n.code}>{n.libelle}</option>)}
          </Champ>
          <Champ libelle={t("tickets.liste.filtre_criticite")} element="select" value={form.criticite} onChange={set("criticite")}>
            {Object.entries(CRITICITE_TICKET_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Champ>
          <div className="k-champ">
            <label className="k-libelle" htmlFor="ticket-salarie">{t("tickets.liste.champ_salarie")}</label>
            <Autocomplete className="k-saisie" id="ticket-salarie" choix value={form.salarie_texte} placeholder={t("tickets.liste.salarie_aucun")}
                          messages={messagesRecherche} fetcher={chercher("utilisateurs", libelleSalarieChoix)}
                          onChange={saisirSalarie} onChoisir={choisirSalarie} />
            <small className="k-aide">{t("tickets.liste.champ_salarie_aide")}</small>
          </div>
          {menuAffecte ? (
            <Champ libelle={libelleMateriel} element="select" value={form.asset_id} onChange={set("asset_id")}>
              <option value="">{t("tickets.liste.materiel_aucun")}</option>
              {grouperParType(assetsSalarie).map((g) => (
                <optgroup key={g.type} label={g.type}>
                  {g.actifs.map((a) => <option key={a.id} value={a.id}>{identifiantMateriel(a)} - {nomMateriel(a)}</option>)}
                </optgroup>
              ))}
            </Champ>
          ) : (
            <div className="k-champ">
              <label className="k-libelle" htmlFor="ticket-materiel">{libelleMateriel}</label>
              <Autocomplete className="k-saisie" id="ticket-materiel" choix value={form.materiel_texte} placeholder={t("tickets.liste.materiel_aucun")}
                            messages={messagesRecherche} fetcher={chercher("materiel", (a) => `${identifiantMateriel(a)} - ${nomMateriel(a)}`)}
                            onChange={saisirMateriel} onChoisir={choisirMateriel} />
            </div>
          )}
          {form.user_id && (
            <label className="k-case k-pleine">
              <input type="checkbox" checked={form.materiel_hors_affectation} onChange={basculerHorsAffectation} />
              {t("tickets.liste.case_hors_affectation")}
            </label>
          )}
          <Champ libelle={t("tickets.liste.champ_titre")} className="k-pleine" value={form.titre} onChange={set("titre")} maxLength={200} required />
          <Champ libelle={t("tickets.liste.champ_description")} aide={t("tickets.liste.champ_description_aide")} element="textarea" rows={3} className="k-pleine"
                 value={form.description} onChange={set("description")} maxLength={5000} />
          <label className="k-case k-pleine">
            <input type="checkbox" checked={form.signaler_securite} onChange={(e) => setForm((f) => ({ ...f, signaler_securite: e.target.checked }))} />
            {t("tickets.liste.case_securite")}
          </label>
          {errFeuille && <p className="k-msg-erreur k-pleine" role="alert">{`! ${errFeuille}`}</p>}
          <div className="k-rangee fin k-pleine">
            <Bouton onClick={fermer}>{t("commun.annuler")}</Bouton>
            <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={envoi}>{t("tickets.liste.creer_bouton")}</Bouton>
          </div>
        </form>
      </Feuille>
    </div>
  );
}
