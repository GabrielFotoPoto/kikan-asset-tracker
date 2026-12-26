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

import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { api, champErreur, errorText } from "../api.js";
import { raisonIgnore, trierIgnores } from "../comptesPortail.js";
import { acronymePropose } from "../translitteration.js";
import { localeActive, t, tn } from "../i18n.js";
import { canWrite, useAuth } from "../auth.jsx";
import Autocomplete from "../components/Autocomplete.jsx";
import { libellePoste, optionsPoste } from "../postes.js";
import DemandePoste from "../components/DemandePoste.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import Pagination from "../components/Pagination.jsx";
import { Empty, Loading, useFocusErreur } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import CarteChiffre from "../components/charte/CarteChiffre.jsx";
import Champ from "../components/charte/Champ.jsx";
import { useDialogueSuppression } from "../components/charte/DialogueSuppression.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Onglets from "../components/charte/Onglets.jsx";
import PanneauDetail from "../components/charte/PanneauDetail.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import {
  actionPrincipaleFiche, chargeurDeFiche, formulaireSalarie, libelleOngletFiche, lignesResumeFiche, lireContactFiche,
  ongletsFiche, premiereConnexionFiche, routeParcoursFiche,
} from "../ficheSalarie.js";
import { etapesArrivee } from "../cycle.js";
import { EtapesParcours, JournalParcours, PastilleParcours } from "../components/EtapesParcours.jsx";
import { formaterDate } from "../format.js";
import { preparerConfirmationPremiereConnexion } from "../dureesConnexion.js";
import { voitServiceEtDates } from "../lectureMinimisee.js";
import {
  choixStatutSalarie, colonnesTriSalaries,
  filtrerListeSalaries, formaterDerniereActivite, infoDerniereActivite, messageAutorisation, nomSalarie, nombreFiltresActifs,
  pucesFiltresSalaries, regleActive, salarieVerrouille, statsStatutsSalaries,
} from "../personnes.js";
import { paginer, trier } from "../tableau.js";
import { useTableau } from "../useTableau.js";

const VIDE = { matricule: "", acronyme: "", nom: "", prenom: "", entite_id: "", service: "", code_poste: "", email: "", statut: "actif", date_arrivee: "", date_sortie: "" };
const LOT_SUPPRESSION_MAX = 500;
const LOT_PORTAIL_MAX = 200;
const LOT_AUTORISATION_MAX = 500;

const FILTRES_VIDES = { entiteId: "", service: "", afficherSortis: false, premiereConnexion: false };

const cle = (v) => (v || "").trim().toLowerCase();

function useEcranEtroit() {
  const [etroit, setEtroit] = useState(() => (typeof window !== "undefined" && window.matchMedia
    ? window.matchMedia("(max-width: 640px)").matches
    : false));
  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return undefined;
    const mq = window.matchMedia("(max-width: 640px)");
    const maj = () => setEtroit(mq.matches);
    maj();
    mq.addEventListener("change", maj);
    return () => mq.removeEventListener("change", maj);
  }, []);
  return etroit;
}

// Utilisateurs (salaries) : tuiles par statut, filtres locaux (feuille sur mobile), recherche locale (le terme ne part jamais
// dans une adresse), inspecteur a la demande, ajout/modification dans une feuille, actions en lot (informatique).
export default function Users() {
  const { user } = useAuth();
  const confirm = useConfirm();
  const demanderSuppression = useDialogueSuppression();
  const writable = canWrite(user.role, "users");
  const informatique = user.role === "informatique";
  // Le role lecture ne recoit ni service, ni poste, ni dates, ni derniere activite (GET /users) : ni colonne, ni tri, ni filtre.
  const detaille = voitServiceEtDates(user.role);
  const estEtroit = useEcranEtroit();

  const [items, setItems] = useState(null);
  const [entites, setEntites] = useState([]);
  const [services, setServices] = useState([]);
  const [postes, setPostes] = useState([]);           // liste fermee (Parametrage > Postes), desactives compris
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const [detailId, setDetailId] = useState(null);     // salarie ouvert dans l'inspecteur
  const [feuilleOuverte, setFeuilleOuverte] = useState(false);
  const [editing, setEditing] = useState(null);       // salarie en modification dans la feuille (null : ajout)
  const [form, setForm] = useState(VIDE);
  const [errFeuille, setErrFeuille] = useState(null);
  const [champErr, setChampErr] = useState(null);
  useFocusErreur(errFeuille, champErr);
  const [besoins, setBesoins] = useState({});         // souhaits coches : { categorie: gamme choisie ("" = non precisee) }
  const [choix, setChoix] = useState([]);             // categories de besoin actives, avec leurs gammes
  const [portailRes, setPortailRes] = useState(null); // comptes portail crees : mots de passe montres une seule fois
  const [envoi, setEnvoi] = useState(false);          // enregistrement en cours : pas de double envoi
  const [lectureFiche, setLectureFiche] = useState(null);  // salarie dont la fiche complete est en cours de lecture
  const chargeurFiche = useRef(null);
  if (!chargeurFiche.current) chargeurFiche.current = chargeurDeFiche((id) => api.get(`/users/${id}`));
  const titreListe = useRef(null);

  // Filtres locaux (ni la recherche ni les filtres ne partent dans l'adresse).
  const [filtreStatut, setFiltreStatut] = useState("");
  const [filtreEntite, setFiltreEntite] = useState("");
  const [filtreService, setFiltreService] = useState("");
  const [afficherSortis, setAfficherSortis] = useState(false);
  const [filtrePremiere, setFiltrePremiere] = useState(false);
  const [panneauFiltresOuvert, setPanneauFiltresOuvert] = useState(false);
  const [feuilleFiltresOuverte, setFeuilleFiltresOuverte] = useState(false);
  const [brouillonFiltres, setBrouillonFiltres] = useState(FILTRES_VIDES);
  useEffect(() => { if (!estEtroit) setFeuilleFiltresOuverte(false); }, [estEtroit]);

  // Colonne Derniere activite Kikan : visible uniquement si le role y a droit ET si le serveur renvoie le champ.
  const voitActivite = detaille && Array.isArray(items) && items.some((u) => "derniere_activite" in u);
  const voitPremiere = useMemo(() => regleActive(items), [items]);
  const premiereConnexion = voitPremiere && filtrePremiere;
  // Colonnes triables ; sans tri choisi : les derniers ajoutes d'abord.
  const colonnesTri = colonnesTriSalaries(detaille, voitActivite);

  // La palette Ctrl K mene ici avec le salarie cherche, par l'etat de navigation (jamais de nom dans l'adresse).
  // Le tri, la page et la taille vivent dans l'adresse (useTableau).
  const [params, setParams] = useSearchParams();
  const etatNavigation = useLocation().state;
  const { tri, sens, taille, page, setParam, changerTri, choisirTri, inverserSens, changerTaille, changerPage } =
    useTableau(params, setParams, colonnesTri);
  const qArrivee = etatNavigation?.q ?? null;
  const [saisie, setSaisie] = useState(qArrivee || "");
  useEffect(() => { if (qArrivee !== null) setSaisie(qArrivee); }, [qArrivee]);

  // La liste entiere du perimetre est chargee une fois ; recherche et filtres se font ici (meme portee que le serveur).
  const load = () => api.get("/users").then(setItems).catch((e) => { setErr(errorText(e)); setItems((x) => x ?? []); });
  useEffect(() => { load(); api.get("/entites").then(setEntites).catch(() => {}); }, []);
  useEffect(() => { api.get("/besoins/choix").then(setChoix).catch(() => {}); }, []);
  // Services et postes ne servent qu'au formulaire et aux colonnes Service et Poste : inutiles au role lecture.
  useEffect(() => { if (writable) api.get("/users/catalogue/services").then(setServices).catch(() => {}); }, [items]);
  useEffect(() => { if (detaille) api.get("/postes").then(setPostes).catch(() => {}); }, [items]);

  const entiteNom = (id) => entites.find((e) => e.id === id)?.nom || "";
  const lignes = useMemo(() => (items || []).map((u) => ({
    ...u, nom_tri: `${u.nom || ""} ${u.prenom || ""}`.trim(), filiale: entiteNom(u.entite_id), poste: libellePoste(postes, u.code_poste),
  })), [items, entites, postes]);
  const servicesDispos = useMemo(() => {
    if (!detaille) return [];
    return [...new Set([...services, ...(items || []).map((u) => u.service).filter(Boolean)])]
      .sort((a, b) => a.localeCompare(b, localeActive()));
  }, [detaille, services, items]);
  const stats = useMemo(() => statsStatutsSalaries(items, { detaille }), [items, detaille]);
  const visibles = useMemo(() => filtrerListeSalaries(lignes, {
    q: saisie, statut: filtreStatut, entiteId: filtreEntite, service: filtreService, afficherSortis, premiereConnexion, detaille,
  }), [lignes, saisie, filtreStatut, filtreEntite, filtreService, afficherSortis, premiereConnexion, detaille]);
  const triees = useMemo(() => (tri ? trier(visibles, tri, sens) : trier(visibles, "id", "desc")), [visibles, tri, sens]);
  const pag = useMemo(() => paginer(triees, page, taille), [triees, page, taille]);
  const detail = lignes.find((u) => u.id === detailId) || null;

  const pucesActives = useMemo(() => pucesFiltresSalaries({
    entiteId: filtreEntite, service: filtreService, afficherSortis, premiereConnexion, entites, detaille, estEtroit,
  }), [filtreEntite, filtreService, afficherSortis, premiereConnexion, entites, detaille, estEtroit]);
  const nbFiltres = nombreFiltresActifs({
    entiteId: filtreEntite, service: filtreService, afficherSortis, premiereConnexion, entites, detaille, estEtroit,
  });
  const nbResultatsBrouillon = useMemo(() => {
    if (!feuilleFiltresOuverte) return 0;
    return filtrerListeSalaries(lignes, {
      q: saisie,
      statut: filtreStatut,
      entiteId: brouillonFiltres.entiteId,
      service: brouillonFiltres.service,
      afficherSortis: brouillonFiltres.afficherSortis,
      premiereConnexion: brouillonFiltres.premiereConnexion,
      detaille,
    }).length;
  }, [feuilleFiltresOuverte, lignes, saisie, filtreStatut, brouillonFiltres, detaille]);

  const chercher = (v) => { setSaisie(v); setParam("page", ""); };
  const basculerTuileStatut = (code) => { setFiltreStatut((cur) => (cur === code ? "" : code)); setParam("page", ""); };
  const choisirEntite = (id) => { setFiltreEntite(id); setParam("page", ""); };
  const choisirService = (v) => { setFiltreService(v); setParam("page", ""); };
  const basculerSortis = (v) => { setAfficherSortis(Boolean(v)); setParam("page", ""); };
  const basculerPremiere = (v) => { setFiltrePremiere(v); setParam("page", ""); };
  const effacerFiltres = () => {
    setSaisie("");
    setFiltreStatut("");
    setFiltreEntite("");
    setFiltreService("");
    setAfficherSortis(false);
    setFiltrePremiere(false);
    setParam("page", "");
  };
  const retirerPuce = (clePuce) => {
    if (clePuce === "entite") setFiltreEntite("");
    else if (clePuce === "service") setFiltreService("");
    else if (clePuce === "sortis") setAfficherSortis(false);
    else if (clePuce === "premiere_connexion") setFiltrePremiere(false);
    setParam("page", "");
  };
  const ouvrirBoutonFiltres = () => {
    if (estEtroit) {
      setBrouillonFiltres({ entiteId: filtreEntite, service: filtreService, afficherSortis, premiereConnexion });
      setFeuilleFiltresOuverte(true);
    } else {
      setPanneauFiltresOuvert((v) => !v);
    }
  };
  const appliquerBrouillonFiltres = (e) => {
    e.preventDefault();
    setFiltreEntite(brouillonFiltres.entiteId);
    setFiltreService(detaille ? brouillonFiltres.service : "");
    setAfficherSortis(brouillonFiltres.afficherSortis);
    setFiltrePremiere(brouillonFiltres.premiereConnexion);
    setParam("page", "");
    setFeuilleFiltresOuverte(false);
  };
  const effacerBrouillonFiltres = () => setBrouillonFiltres(FILTRES_VIDES);

  // ---- Feuille d'ajout et de modification ----
  const ouvrirAjout = () => { setEditing(null); setForm(VIDE); setBesoins({}); setErrFeuille(null); setFeuilleOuverte(true); };
  // La ligne de liste ne porte ni l'e-mail ni l'acronyme (GET /users minimise) :
  // le formulaire se remplit depuis la fiche complete GET /users/{id}, sinon l'enregistrement les effacerait. Pendant la
  // lecture, la feuille montre l'etat de chargement a la place du formulaire (aucun envoi possible) ; seule la derniere
  // demande compte, et un echec referme la feuille au lieu de la laisser sur un autre salarie.
  const ouvrirModification = async (u) => {
    setErr(null); setMsg(null); setErrFeuille(null);
    setEditing(null); setForm(VIDE);
    setLectureFiche(u); setFeuilleOuverte(true);
    const r = await chargeurFiche.current.charger(u.id);
    if (r.etat === "perimee") return;  // une autre demande (ou la fermeture de la feuille) a pris la main
    setLectureFiche(null);
    if (r.etat !== "ok") {
      setFeuilleOuverte(false);
      setErr(r.etat === "erreur" ? errorText(r.erreur) : t("comptes.users.fiche_incomplete"));
      return;
    }
    setEditing(r.fiche);
    setForm(formulaireSalarie(r.fiche));
  };
  const fermerFeuille = () => {
    chargeurFiche.current.abandonner();
    setLectureFiche(null); setFeuilleOuverte(false); setErrFeuille(null);
  };

  const enregistrer = async (e) => {
    e.preventDefault();
    if (envoi || lectureFiche) return;
    setErrFeuille(null); setErr(null); setMsg(null);
    const payload = {
      ...form,
      entite_id: form.entite_id ? Number(form.entite_id) : null,
      date_arrivee: form.date_arrivee || null,
      date_sortie: form.date_sortie || null,
      matricule: form.matricule || null,
      acronyme: form.acronyme || null,
      service: form.service || null,
      code_poste: form.code_poste || null,
      email: form.email || null,
    };
    try {
      if (editing) {
        setEnvoi(true);
        await api.put(`/users/${editing.id}`, payload);
        fermerFeuille();
        setMsg(t("comptes.users.modifie", { prenom: form.prenom, nom: form.nom }));
      } else {
        const homonyme = (items || []).find((u) => cle(u.nom) === cle(form.nom) && cle(u.prenom) === cle(form.prenom));
        if (homonyme && !(await confirm({
          title: t("comptes.users.homonyme_titre"),
          message: t("comptes.users.homonyme_msg", { nom: nomSalarie(homonyme), entite: entiteNom(homonyme.entite_id) || t("comptes.users.sans_entite") }),
          confirmLabel: t("comptes.users.creer_quand_meme"),
        }))) return;
        setEnvoi(true);
        const cree = await api.post("/users", payload);
        const echecs = [];
        const souhaits = Object.entries(besoins);
        for (const [type, gamme] of souhaits) {
          try { await api.post("/besoins", { user_id: cree.id, type, gamme: gamme || null }); } catch { echecs.push(type); }
        }
        const ok = souhaits.length - echecs.length;
        fermerFeuille();
        setMsg(ok
          ? tn("comptes.users.ajoute_souhaits", ok, { prenom: form.prenom, nom: form.nom })
          : t("comptes.users.ajoute", { prenom: form.prenom, nom: form.nom }));
        if (echecs.length) setErr(t("comptes.users.souhait_echec", { liste: echecs.join(", ") }));
      }
      load();
    } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); } finally { setEnvoi(false); }
  };

  // ---- Suppression d'une fiche (fiche 360°, informatique seulement) ----
  // Saisie du matricule pour confirmer (mécanisme existant de la charte) : le mot attendu est le matricule saisi.
  const supprimer = async (u) => {
    setErr(null); setMsg(null);
    const ok = await demanderSuppression({
      quoi: t("comptes.users.supprimer_quoi"),
      elements: [{ cle: u.id, libelle: nomSalarie(u), detail: u.matricule || undefined }],
      consequence: t("comptes.users.supprimer_consequence"),
      motAConfirmer: u.matricule || t("comptes.users.mot_suppression"),
    });
    if (!ok) return;
    try {
      await api.del(`/users/${u.id}`);
      setMsg(t("comptes.users.supprime", { nom: nomSalarie(u) }));
      setDetailId(null);
      await load();
      // La ligne supprimee a disparu avec le focus qu'on lui rendait : le titre de la liste le reprend.
      requestAnimationFrame(() => { if (document.activeElement === document.body) titreListe.current?.focus(); });
    } catch (ex) { setErr(errorText(ex)); }
  };

  // ---- Selection multiple (informatique) : survit au changement de page et de tri ----
  // La suppression passe toujours par un apercu (simulation) qui liste ce qui serait supprime ou refuse.
  const [sel, setSel] = useState(() => new Set());
  // Le declencheur reste actif pendant le traitement : desactive, il perdrait le focus que la boite de confirmation
  // lui rend a sa fermeture (RGAA 12.8). La reference bloque le double declenchement.
  const lotEnCours = useRef(false);
  const basculer = (u) => setSel((cur) => { const n = new Set(cur); if (n.has(u.id)) n.delete(u.id); else n.add(u.id); return n; });
  const cocher = (liste, valeur) => setSel((cur) => { const n = new Set(cur); liste.forEach((u) => (valeur ? n.add(u.id) : n.delete(u.id))); return n; });
  const creerComptesPortailLot = async () => {
    if (lotEnCours.current) return;
    lotEnCours.current = true;
    setErr(null); setMsg(null);
    try {
      const r = await api.post("/users/comptes-demandeurs-lot", { ids: [...sel], mode: "mot_de_passe" });
      setPortailRes(r);
      const ignores = r.ignores.length ? t("comptes.users.lot_ignores", { nb: tn("comptes.nb.ignore", r.ignores.length) }) : "";
      setMsg(tn("comptes.users.portail_lot_cree", r.crees.length, { ignores }));
      setSel(new Set(trierIgnores(r.ignores).aRenvoyer.map((i) => i.user_id)));  // restent coches pour le nouvel envoi
      requestAnimationFrame(() => { if (document.activeElement === document.body) titreListe.current?.focus(); });
    } catch (ex) { setErr(errorText(ex)); } finally { lotEnCours.current = false; }
  };
  const supprimerLot = async () => {
    if (lotEnCours.current) return;
    lotEnCours.current = true;
    setErr(null); setMsg(null);
    try {
      const apercu = await api.post("/users/suppression-lot", { ids: [...sel], simulation: true });
      if (apercu.supprimes.length === 0) {
        const refuses = apercu.refuses.map((x) => `${t("comptes.users.lot_num_id", { id: x.id })} (${x.raison})`).slice(0, 5).join(" ; ");
        setErr(t("comptes.users.lot_aucun_supprimer", { refuses }));
        return;
      }
      const nSup = apercu.supprimes.length;
      const nbSup = tn("comptes.nb.salarie", nSup);
      const valide = await confirm({
        title: t("comptes.users.lot_supprimer_titre", { nb: nbSup }),
        message: t("comptes.users.supprimer_consequence"),
        details: <ApercuSuppression apercu={apercu} />,
        confirmLabel: t("comptes.users.lot_supprimer_confirmer", { nb: nbSup }),
        danger: true,
        requireText: t("comptes.users.mot_suppression"),  // suppression de masse : mot a taper (charte)
      });
      if (!valide) return;
      const r = await api.post("/users/suppression-lot", { ids: [...sel], simulation: false });
      const refuses = r.refuses.length ? t("comptes.users.lot_ignores", { nb: tn("comptes.nb.refuse", r.refuses.length) }) : "";
      setMsg(tn("comptes.users.lot_supprime_msg", r.supprimes.length, { refuses }));
      if (detailId && r.supprimes.includes(detailId)) setDetailId(null);
      setSel(new Set()); await load();
      requestAnimationFrame(() => { if (document.activeElement === document.body) titreListe.current?.focus(); });
    } catch (ex) { setErr(errorText(ex)); } finally { lotEnCours.current = false; }
  };
  const autoriserPremiereLot = async () => {
    if (lotEnCours.current) return;
    lotEnCours.current = true;
    setErr(null); setMsg(null);
    try {
      const prep = await preparerConfirmationPremiereConnexion({ getFn: api.get, lot: true });
      if (!prep.ok) {
        setErr(prep.erreur);
        return;
      }
      if (!(await confirm({
        title: t("comptes.users.premiere_lot_titre", { nb: tn("comptes.nb.salarie", sel.size) }),
        message: prep.message,
        confirmLabel: t("comptes.users.premiere_autoriser"),
      }))) return;
      setMsg(messageAutorisation(await api.post("/users/premiere-liaison", { ids: [...sel] })));
      setSel(new Set()); await load();
      requestAnimationFrame(() => { if (document.activeElement === document.body) titreListe.current?.focus(); });
    } catch (ex) { setErr(errorText(ex)); } finally { lotEnCours.current = false; }
  };
  const autoriserPremiere = async (u) => {
    setErr(null); setMsg(null);
    const prep = await preparerConfirmationPremiereConnexion({ getFn: api.get, nom: nomSalarie(u) });
    if (!prep.ok) {
      setErr(prep.erreur);
      return;
    }
    if (!(await confirm({
      title: t("comptes.users.premiere_titre"),
      message: prep.message,
      confirmLabel: t("comptes.users.premiere_autoriser"),
    }))) return;
    try {
      const r = await api.post("/users/premiere-liaison", { ids: [u.id] });
      setMsg(r.nb_autorises ? t("comptes.users.premiere_ok", { date: formaterDate(r.jusqu_au) }) : messageAutorisation(r));
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };
  const selNb = sel.size;
  const filtreToute = triees.length > 0 && triees.every((u) => sel.has(u.id));
  const aAutresFiltres = filtreStatut !== "" || filtreEntite !== "" || (detaille && filtreService !== "") || afficherSortis || premiereConnexion;
  const estFiltre = saisie.trim() !== "" || aAutresFiltres;

  const infoActivite = infoDerniereActivite();
  const colonnes = [
    { cle: "matricule", titre: t("comptes.personnes.col_matricule"), triable: true, rendu: (u) => (u.matricule ? <span className="k-id">{u.matricule}</span> : "-") },
    { cle: "nom_tri", titre: t("comptes.personnes.col_nom"), triable: true, rendu: nomSalarie },
    { cle: "filiale", titre: t("comptes.personnes.col_filiale"), triable: true, rendu: (u) => u.filiale || "-" },
    detaille && { cle: "service", titre: t("comptes.personnes.col_service"), triable: true, rendu: (u) => u.service || "-" },
    detaille && { cle: "poste", titre: t("comptes.personnes.col_poste"), triable: true },
    { cle: "statut", titre: t("comptes.personnes.col_statut"), triable: true, rendu: (u) => <BadgeStatut domaine="salarie" code={u.statut} /> },
    detaille && { cle: "date_arrivee", titre: t("comptes.personnes.col_arrivee"), triable: true, classe: "chiffres", rendu: (u) => formaterDate(u.date_arrivee) },
    voitActivite && {
      cle: "derniere_activite",
      titre: t("comptes.personnes.col_derniere_activite"),
      triable: true,
      classe: "chiffres k-col-activite",
      infoBulle: infoActivite,
      rendu: (u) => (
        <span className={u.derniere_activite ? undefined : "muted"} title={infoActivite}>
          {formaterDerniereActivite(u.derniere_activite)}
        </span>
      ),
    },
  ].filter(Boolean);

  return (
    <div>
      <div className="k-entete-page">
        <h1>{t("comptes.users.titre")}</h1>
        {writable && <Bouton variante="principal" onClick={ouvrirAjout}>{t("comptes.users.ajouter_btn")}</Bouton>}
      </div>
      <Feedback err={err} msg={msg} />

      {items !== null && (
        <ul className="k-chiffres k-chiffres-salaries" aria-label={t("comptes.users.synthese_aria")}>
          {stats.tuiles.map((tuile) => (
            <CarteChiffre key={tuile.code} libelle={tuile.libelle} valeur={tuile.valeur} denominateur={tuile.denominateur}
                          aide={tuile.aide} anneau={{ pct: tuile.pct, ton: tuile.ton }}
                          actif={filtreStatut === tuile.code} onClick={() => basculerTuileStatut(tuile.code)} />
          ))}
        </ul>
      )}

      <section className="card" aria-label={t("comptes.users.filtres_aria")}>
        <div className="k-outils-salaries">
          <Champ libelle={t("comptes.users.rechercher_libelle")} type="search" value={saisie} onChange={(e) => chercher(e.target.value)}
                 placeholder={t("comptes.users.rechercher_placeholder")} className="k-champ-recherche-salaries" />
          {entites.length > 0 && (
            <div className="k-defile-puces k-bureau-seulement" role="group" aria-label={t("comptes.users.filtrer_entite_aria")}>
              <Bouton className="k-puce" aria-pressed={filtreEntite === ""} onClick={() => choisirEntite("")}>{t("comptes.users.toutes_entites")}</Bouton>
              {entites.map((ent) => (
                <Bouton key={ent.id} className="k-puce" aria-pressed={String(filtreEntite) === String(ent.id)}
                        onClick={() => choisirEntite(String(ent.id))}>
                  {ent.nom}
                </Bouton>
              ))}
            </div>
          )}
          <Bouton aria-expanded={!estEtroit ? panneauFiltresOuvert : undefined}
                  aria-haspopup={estEtroit ? "dialog" : undefined}
                  aria-controls={!estEtroit ? "panneau-filtres-salaries" : undefined}
                  onClick={ouvrirBoutonFiltres}>
            {t("comptes.users.filtres_btn")}
            {nbFiltres > 0 && (
              <>
                <span className="k-compteur-filtre">{nbFiltres}</span>
                <span className="visually-hidden"> {tn("comptes.users.filtre_actif_sr", nbFiltres)}</span>
              </>
            )}
          </Bouton>
        </div>

        <div id="panneau-filtres-salaries" className="k-panneau-filtres k-bureau-seulement" hidden={!panneauFiltresOuvert}>
          {detaille && (
            <Champ libelle={t("comptes.personnes.col_service")} element="select" value={filtreService} onChange={(e) => choisirService(e.target.value)}>
              <option value="">{t("comptes.users.tous_services")}</option>
              {servicesDispos.map((s) => <option key={s} value={s}>{s}</option>)}
            </Champ>
          )}
          <label className="k-case k-filtre-case">
            <input type="checkbox" checked={afficherSortis} onChange={(e) => basculerSortis(e.target.checked)} />
            {t("comptes.users.afficher_sortis")}
          </label>
          {voitPremiere && (
            <label className="k-case k-filtre-case">
              <input type="checkbox" checked={premiereConnexion} onChange={(e) => basculerPremiere(e.target.checked)} />
              {t("comptes.users.premiere_a_valider")}
            </label>
          )}
          <div className="k-panneau-filtres-actions">
            <Bouton variante="discret" onClick={effacerFiltres}>{t("comptes.users.effacer_filtres")}</Bouton>
          </div>
        </div>

        {pucesActives.length > 0 && (
          <ul className="k-rangee k-puces k-puces-liste" aria-label={t("comptes.users.filtres_actifs_aria")}>
            {pucesActives.map((p) => (
              <li key={p.cle}>
                <Bouton petit className="k-puce" aria-label={t("comptes.users.retirer_filtre", { libelle: p.libelle })} onClick={() => retirerPuce(p.cle)}>
                  {p.libelle} <span className="k-puce-x" aria-hidden="true">×</span>
                </Bouton>
              </li>
            ))}
          </ul>
        )}
      </section>

      <div className={detail ? "k-avec-panneau" : undefined}>
        <section className="card" aria-labelledby="titre-liste-salaries">
          <div className="k-entete-liste">
            <h2 id="titre-liste-salaries" ref={titreListe} tabIndex={-1}>{t("comptes.users.section_titre")}</h2>
            {items && (
              <p className="muted" role="status">
                <strong>{tn("comptes.nb.resultat", visibles.length)}</strong>
                {estFiltre && t("comptes.users.sur_total", { total: tn("comptes.nb.salarie", items.length) })}
              </p>
            )}
          </div>
          {informatique && items && visibles.length > 0 && (
            <div className="k-rangee k-barre-selection">
              <Bouton petit onClick={() => cocher(triees, !filtreToute)}>
                {filtreToute ? t("comptes.users.tout_decocher", { n: triees.length }) : t("comptes.users.tout_cocher", { n: triees.length })}
              </Bouton>
              {selNb > 0 && <>
                <strong>{tn("comptes.nb.selectionne", selNb)}</strong>
                <Bouton variante="discret" onClick={() => setSel(new Set())}>{t("comptes.users.vider_selection")}</Bouton>
                <Bouton petit onClick={creerComptesPortailLot} disabled={selNb > LOT_PORTAIL_MAX}>{t("comptes.users.creer_portail_lot")}</Bouton>
                {voitPremiere && (
                  <Bouton petit onClick={autoriserPremiereLot} disabled={selNb > LOT_AUTORISATION_MAX}>{t("comptes.users.premiere_btn")}</Bouton>
                )}
                <Bouton petit onClick={supprimerLot} disabled={selNb > LOT_SUPPRESSION_MAX}>{t("comptes.users.supprimer_selection")}</Bouton>
                {selNb > LOT_PORTAIL_MAX && <span className="k-msg-erreur" role="alert">{t("comptes.users.limite_lot", { maxPortail: LOT_PORTAIL_MAX, maxSup: LOT_SUPPRESSION_MAX })}</span>}
                {voitPremiere && selNb > LOT_AUTORISATION_MAX && (
                  <span className="k-msg-erreur" role="alert">{t("comptes.users.premiere_limite", { max: LOT_AUTORISATION_MAX })}</span>
                )}
              </>}
            </div>
          )}
          {items === null ? <Loading label={t("comptes.users.chargement")} />
            : items.length === 0 ? <Empty title={t("comptes.users.vide_titre")} hint={writable ? t("comptes.users.vide_aide_ecriture") : t("comptes.users.vide_aide_lecture")} />
            : visibles.length === 0 ? (
              premiereConnexion && !items.some((u) => u.premiere_liaison?.a_valider) ? (
                <Empty title={t("comptes.users.premiere_aucune")}>
                  <Bouton onClick={effacerFiltres}>{t("comptes.users.effacer_filtres")}</Bouton>
                </Empty>
              ) : !aAutresFiltres && saisie.trim() !== "" ? (
                <Empty title={t("comptes.users.aucun_recherche_titre")} hint={t("comptes.users.aucun_recherche_aide")}>
                  <Bouton onClick={() => chercher("")}>{t("comptes.users.effacer_recherche")}</Bouton>
                </Empty>
              ) : !aAutresFiltres ? (
                <Empty title={t("comptes.users.aucun_actif_titre")} hint={t("comptes.users.aucun_actif_aide")}>
                  <Bouton onClick={() => basculerSortis(true)}>{t("comptes.users.afficher_sortis")}</Bouton>
                </Empty>
              ) : (
                <Empty title={t("comptes.users.aucun_recherche_titre")} hint={t("comptes.users.aucun_filtre_aide")}>
                  <Bouton onClick={effacerFiltres}>{t("comptes.users.effacer_filtres")}</Bouton>
                </Empty>
              )
            ) : (
              <>
                <p className="muted">{t("comptes.users.aide_ouvrir")}</p>
                {voitActivite && (
                  <p className="muted">{t("comptes.users.aide_activite")}</p>
                )}
                {/* Sur petit ecran, les en-tetes de colonnes sont masques : le tri se choisit ici. */}
                <div className="k-tri-mobile">
                  <Champ libelle={t("comptes.tri.libelle")} element="select" value={tri} onChange={(e) => choisirTri(e.target.value)}>
                    <option value="">{t("comptes.tri.defaut")}</option>
                    {colonnesTri.map(([c, libelle]) => <option key={c} value={c}>{libelle}</option>)}
                  </Champ>
                  {tri && (
                    <Bouton onClick={inverserSens} aria-label={sens === "asc" ? t("comptes.tri.croissant_aria") : t("comptes.tri.decroissant_aria")}>
                      <span aria-hidden="true">{sens === "asc" ? "▲ " : "▼ "}</span>{sens === "asc" ? t("comptes.tri.croissant") : t("comptes.tri.decroissant")}
                    </Bouton>
                  )}
                </div>
                <Tableau legende={t("comptes.users.tableau_legende")} legendeMasquee colonnes={colonnes} lignes={pag.tranche} empilable
                         tri={{ tri, sens, onTri: changerTri }} onOuvrir={(u) => setDetailId(u.id)}
                         onModifier={writable ? ouvrirModification : undefined} onActualiser={load}
                         ligneActive={detailId ?? undefined} idLigne={(u) => `salarie-${u.id}`}
                         selection={informatique ? { choisis: sel, basculer, cocherTout: (v) => cocher(pag.tranche, v), libelle: nomSalarie } : undefined} />
                <Pagination pag={pag} taille={taille} objet={t("comptes.pagination.salarie.one")}
                            objetPluriel={t("comptes.pagination.salarie.other")} onTaille={changerTaille} onPage={changerPage} />
              </>
            )}
        </section>
        {detail && (
          <Fiche360 key={detail.id} u={detail} role={user.role} liste={items}
                    onFermer={() => setDetailId(null)} onModifier={ouvrirModification} onSupprimer={supprimer}
                    onAutoriserPremiere={autoriserPremiere} />
        )}
      </div>

      <Feuille ouverte={estEtroit && feuilleFiltresOuverte} onFermer={() => setFeuilleFiltresOuverte(false)} titre={t("comptes.users.filtres_btn")}>
        <form className="k-formulaire k-filtres-feuille" onSubmit={appliquerBrouillonFiltres}>
          <p className="k-aide">{t("comptes.users.feuille_filtres_aide")}</p>
          {entites.length > 0 && (
            <div className="k-champ">
              <span className="k-libelle" id="etq-fd-entite">{t("comptes.users.entite")}</span>
              <div className="k-defile-puces" role="group" aria-labelledby="etq-fd-entite">
                <Bouton className="k-puce" aria-pressed={brouillonFiltres.entiteId === ""}
                        onClick={() => setBrouillonFiltres((f) => ({ ...f, entiteId: "" }))}>
                  {t("comptes.users.toutes")}
                </Bouton>
                {entites.map((ent) => (
                  <Bouton key={ent.id} className="k-puce"
                          aria-pressed={String(brouillonFiltres.entiteId) === String(ent.id)}
                          onClick={() => setBrouillonFiltres((f) => ({ ...f, entiteId: String(ent.id) }))}>
                    {ent.nom}
                  </Bouton>
                ))}
              </div>
            </div>
          )}
          {detaille && (
            <Champ libelle={t("comptes.personnes.col_service")} element="select" value={brouillonFiltres.service}
                   onChange={(e) => setBrouillonFiltres((f) => ({ ...f, service: e.target.value }))}>
              <option value="">{t("comptes.users.tous_services")}</option>
              {servicesDispos.map((s) => <option key={s} value={s}>{s}</option>)}
            </Champ>
          )}
          <label className="k-case">
            <input type="checkbox" checked={brouillonFiltres.afficherSortis}
                   onChange={(e) => setBrouillonFiltres((f) => ({ ...f, afficherSortis: e.target.checked }))} />
            {t("comptes.users.afficher_sortis")}
          </label>
          {voitPremiere && (
            <label className="k-case">
              <input type="checkbox" checked={brouillonFiltres.premiereConnexion}
                     onChange={(e) => setBrouillonFiltres((f) => ({ ...f, premiereConnexion: e.target.checked }))} />
              {t("comptes.users.premiere_a_valider")}
            </label>
          )}
          <div className="k-rangee fin">
            <Bouton variante="discret" onClick={effacerBrouillonFiltres}>{t("comptes.users.effacer")}</Bouton>
            <Bouton onClick={() => setFeuilleFiltresOuverte(false)}>{t("commun.annuler")}</Bouton>
            <Bouton variante="principal" type="submit" aria-live="polite">
              {t("comptes.users.afficher_resultats", { nb: tn("comptes.nb.resultat", nbResultatsBrouillon) })}
            </Bouton>
          </div>
        </form>
      </Feuille>

      {writable && (
        <Feuille ouverte={feuilleOuverte} onFermer={fermerFeuille}
                 titre={editing || lectureFiche ? t("comptes.users.feuille_modifier", { nom: nomSalarie(editing || lectureFiche) }) : t("comptes.users.feuille_ajouter")}>
          {lectureFiche ? (
            <div className="k-formulaire">
              <Loading label={t("comptes.users.chargement_fiche")} />
              <div className="k-rangee fin"><Bouton onClick={fermerFeuille}>{t("commun.annuler")}</Bouton></div>
            </div>
          ) : (
            <FormulaireSalarie form={form} setForm={setForm} editing={editing} entites={entites} services={services}
                               postes={postes} choix={choix} besoins={besoins} setBesoins={setBesoins}
                               erreur={errFeuille} envoi={envoi} onSubmit={enregistrer} onAnnuler={fermerFeuille} />
          )}
        </Feuille>
      )}

      {/* Mots de passe montres une seule fois : Echap ne ferme pas, seul le bouton « J'ai noté » le fait. */}
      <Feuille ouverte={!!portailRes} onFermer={() => setPortailRes(null)} echapFerme={false}
               titre={t("comptes.users.portail_titre", { n: portailRes?.crees.length ?? 0 })}>
        {portailRes && <ComptesPortailCrees resultat={portailRes} onFermer={() => setPortailRes(null)} />}
      </Feuille>
    </div>
  );
}

// Chargement paresseux d'un onglet de la fiche 360° : null = pas encore ouvert ; en cas d'erreur, donnees = [] et
// err porte le message (bouton Réessayer). charger n'est pas dans les dependances : seule la garde donnees compte.
function useOngletLazy(ongletActif, cle, id, charger) {
  const [donnees, setDonnees] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    if (ongletActif !== cle || donnees !== null) return undefined;
    let vivant = true;
    charger()
      .then((r) => { if (vivant) setDonnees(r); })
      .catch((e) => { if (vivant) { setErr(errorText(e)); setDonnees([]); } });
    return () => { vivant = false; };
  }, [ongletActif, cle, donnees, id]);
  return [donnees, err, () => { setErr(null); setDonnees(null); }];
}

// E-mail et acronyme du salarié ouvert (informatique) : lus à l'ouverture du panneau et relus après chaque rechargement
// de la liste, pour qu'une modification enregistrée s'y voie. Les valeurs déjà lues restent affichées pendant la relecture
// (le panneau est propre à un salarié) ; la réponse d'une lecture dépassée est ignorée.
function useContactFiche(role, id, liste) {
  const [lecture, setLecture] = useState(null);
  const [essai, setEssai] = useState(0);
  useEffect(() => {
    if (role !== "informatique") return undefined;
    let vivant = true;
    lireContactFiche((x) => api.get(`/users/${x}`), id).then((r) => { if (vivant) setLecture(r); });
    return () => { vivant = false; };
  }, [role, id, liste, essai]);
  return [lecture, () => { setLecture(null); setEssai((n) => n + 1); }];
}

// Fiche 360° d'un salarié (lot D3, maquette v4 Nuit) : le clic sur une ligne l'ouvre dans le panneau latéral, avec des
// onglets bornés au rôle (un onglet non permis n'existe pas dans la page). Le pied porte l'action principale selon
// l'état et le rôle ; la suppression, réservée à l'informatique, reste dans l'onglet Résumé (texte rouge discret).
// Les données viennent des routes existantes, déjà servies au rôle : GET /users pour le résumé (complété pour
// l'informatique par GET /users/{id} : e-mail et acronyme), GET /lifecycle/holdings/{id} (matériel), GET /users/{id}/applications (accès, rh et informatique),
// GET /arrivee/{id} ou GET /parcours/depart/{id} (parcours, rh et informatique), POST /tickets/recherche (tickets,
// informatique seulement) : aucun champ affiché que l'API ne renvoie déjà à ce rôle (minimisation RGPD).
function Fiche360({ u, role, liste, onFermer, onModifier, onSupprimer, onAutoriserPremiere }) {
  const onglets = ongletsFiche(role);
  const [onglet, setOnglet] = useState(onglets[0]);
  const [contact, relireContact] = useContactFiche(role, u.id, liste);
  const erreurContact = contact && contact.etat !== "ok"
    ? [t("comptes.fiche.contact_indisponible"), contact.erreur && errorText(contact.erreur)].filter(Boolean).join(" ")
    : null;
  const [materiel, errMateriel, reessayerMateriel] =
    useOngletLazy(onglet, "materiel", u.id, () => api.get(`/lifecycle/holdings/${u.id}`));
  const [acces, errAcces, reessayerAcces] =
    useOngletLazy(onglet, "acces", u.id, () => api.get(`/users/${u.id}/applications`));
  const [parcours, errParcours, reessayerParcours] =
    useOngletLazy(onglet, "parcours", u.id, () => api.get(routeParcoursFiche(u)));
  const [tickets, errTickets, reessayerTickets] =
    useOngletLazy(onglet, "tickets", u.id, () => api.post("/tickets/recherche", { user_id: u.id })
      .then((r) => ({ items: r.items || [], total: r.total ?? (r.items || []).length })));
  // En-tête commun des onglets chargés à la demande : chargement, erreur avec Réessayer, puis contenu.
  const chargement = (donnees, err, reessayer, label) =>
    donnees === null ? <Loading label={label} />
      : err ? (
        <div>
          <p className="k-msg-erreur" role="alert">{`! ${err}`}</p>
          <div className="k-rangee"><Bouton onClick={reessayer}>{t("comptes.fiche.reessayer")}</Bouton></div>
        </div>
      ) : null;
  const action = actionPrincipaleFiche(u, role);
  const ecrit = role === "rh" || role === "informatique";
  const pied = action || ecrit ? (
    <>
      {action?.type === "lien" && <Link className="k-btn k-btn-principal" to={action.to}>{action.libelle}</Link>}
      {action?.type === "modifier" && <Bouton variante="principal" onClick={() => onModifier(u)}>{action.libelle}</Bouton>}
      {ecrit && action?.type !== "modifier" && <Bouton onClick={() => onModifier(u)}>{t("comptes.fiche.modifier")}</Bouton>}
    </>
  ) : null;
  return (
    <PanneauDetail titre={nomSalarie(u)} onFermer={onFermer} pied={pied}>
      <div className="k-badges"><BadgeStatut domaine="salarie" code={u.statut} /></div>
      <Onglets libelle={t("comptes.fiche.sections_aria")} options={onglets.map((cle) => [cle, libelleOngletFiche(cle)])}
               valeur={onglet} onChange={setOnglet} idPrefix={`fiche-${u.id}`} />
      <div role="tabpanel" id={`fiche-${u.id}-panneau`} aria-labelledby={`fiche-${u.id}-tab-${onglet}`} tabIndex={0}
           className="k-panneau-corps">
        {onglet === "resume" && (
          <>
            <dl className="k-liste-def">
              {lignesResumeFiche({ ...u, ...contact?.champs }, { role, entite: u.filiale, poste: u.poste }).map(([libelle, valeur, identifiant]) => (
                <div key={libelle}><dt>{libelle}</dt><dd className={identifiant ? "k-id" : undefined}>{valeur}</dd></div>
              ))}
              <LignePremiereConnexion u={u} onAutoriser={onAutoriserPremiere} />
            </dl>
            {role === "informatique" && chargement(contact, erreurContact, relireContact, t("comptes.users.chargement_fiche"))}
            {salarieVerrouille(u.statut) && <p className="muted">{t("comptes.fiche.verrouille_aide")}</p>}
            {role === "informatique" && (
              <div className="k-zone-discrete">
                <p className="muted">{t("comptes.fiche.suppression_aide")}</p>
                <Bouton variante="danger-discret" onClick={() => onSupprimer(u)}>{t("comptes.fiche.supprimer_btn")}</Bouton>
              </div>
            )}
          </>
        )}
        {onglet === "materiel" && (chargement(materiel, errMateriel, reessayerMateriel, t("comptes.fiche.chargement_materiel")) || (
          materiel.length === 0 ? <Empty title={t("comptes.fiche.materiel_vide_titre")} hint={t("comptes.fiche.materiel_vide_aide")} />
            : (
              <ul className="k-liste-fiche">
                {materiel.map((m) => (
                  <li key={m.id}>
                    <span className="k-ligne-materiel">
                      <strong>{[m.marque, m.modele].filter(Boolean).join(" ") || t("comptes.fiche.materiel_id", { id: m.id })}</strong>
                      <span className="muted"><span className="k-id">{m.identifiant_interne || `#${m.id}`}</span></span>
                    </span>
                    <BadgeStatut domaine="materiel" code={m.statut} />
                  </li>
                ))}
              </ul>
            )
        ))}
        {onglet === "acces" && (chargement(acces, errAcces, reessayerAcces, t("comptes.fiche.chargement_acces")) || (
          acces.length === 0 ? <Empty title={t("comptes.fiche.acces_vide_titre")} hint={t("comptes.fiche.acces_vide_aide")} />
            : (
              <ul className="k-liste-fiche">
                {acces.map((a) => (
                  <li key={a.id}>
                    <span className="k-ligne-materiel">
                      <strong>{a.application_nom}</strong>
                      <span className="muted">{a.acces ? t("comptes.fiche.acces_accorde") : t("comptes.fiche.acces_retire")}{a.note ? ` - ${a.note}` : ""}</span>
                    </span>
                    <span className="muted">{[a.attribue_par, a.date_maj ? formaterDate(a.date_maj) : ""].filter(Boolean).join(" · ")}</span>
                  </li>
                ))}
              </ul>
            )
        ))}
        {onglet === "parcours" && (chargement(parcours, errParcours, reessayerParcours, t("comptes.fiche.chargement_parcours")) || (
          <>
            <PastilleParcours etapes={parcours.etapes || []} etapeCourante={parcours.etape_courante}
                              reserves={parcours.reserves} />
            <EtapesParcours etapes={u.statut === "prevu" ? etapesArrivee(parcours.etapes) : parcours.etapes}
                            etapeCourante={parcours.etape_courante} />
            {(parcours.journal || []).length > 0 && <JournalParcours journal={parcours.journal} />}
          </>
        ))}
        {onglet === "tickets" && (chargement(tickets, errTickets, reessayerTickets, t("comptes.fiche.chargement_tickets")) || (
          tickets.items.length === 0 ? <Empty title={t("comptes.fiche.tickets_vide_titre")} hint={t("comptes.fiche.tickets_vide_aide")} />
            : (
              <>
                {tickets.items.length < tickets.total && (
                  <p className="muted" role="status">
                    {t("comptes.fiche.tickets_sur_total", { affiches: tn("comptes.nb.ticket", tickets.items.length), total: tn("comptes.nb.ticket", tickets.total) })}
                  </p>
                )}
                <ul className="k-liste-fiche">
                {tickets.items.map((tk) => (
                  <li key={tk.id}>
                    <span className="k-ligne-materiel">
                      <Link to={`/tickets/${tk.id}`} className="k-id">{tk.reference}</Link>
                      <strong>{tk.titre}</strong>
                    </span>
                    <span className="k-badges">
                      <BadgeStatut domaine="ticket" code={tk.statut} />
                      {tk.niveau_securite && tk.niveau_securite !== "aucun" && <BadgeStatut domaine="ticket_securite" code={tk.niveau_securite} />}
                    </span>
                    <span className="muted">{[tk.nature_libelle, formaterDate(tk.cree_le)].filter(Boolean).join(" - ")}</span>
                  </li>
                ))}
              </ul>
              </>
            )
        ))}
      </div>
    </PanneauDetail>
  );
}

// Le bouton disparait une fois la fiche autorisee : quand l'etat passe a autorise, la valeur mise a jour reprend le
// focus qu'il perd, sans le voler si l'utilisateur l'a deja place ailleurs.
function LignePremiereConnexion({ u, onAutoriser }) {
  const valeur = useRef(null);
  const ligne = premiereConnexionFiche(u);
  const aValider = Boolean(ligne?.aValider);
  const etaitAValider = useRef(aValider);
  useEffect(() => {
    if (etaitAValider.current && !aValider && document.activeElement === document.body) valeur.current?.focus();
    etaitAValider.current = aValider;
  }, [aValider]);
  if (!ligne) return null;
  return (
    <div>
      <dt>{t("comptes.fiche.champ_premiere")}</dt>
      <dd ref={valeur} tabIndex={-1}>{ligne.texte}</dd>
      {ligne.aValider && <dd className="k-def-action"><Bouton petit onClick={() => onAutoriser(u)}>{t("comptes.users.premiere_btn")}</Bouton></dd>}
    </div>
  );
}

// Formulaire de la feuille : identite, rattachement, dates, puis souhaits de materiel (a la creation seulement).
function FormulaireSalarie({ form, setForm, editing, entites, services, postes, choix, besoins, setBesoins, erreur, envoi, onSubmit, onAnnuler }) {
  const [filtrePoste, setFiltrePoste] = useState("");
  const [demandePoste, setDemandePoste] = useState(false);  // fenetre « Demander un nouveau poste »
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const verrouille = editing && salarieVerrouille(editing.statut);
  const basculerBesoin = (type) => setBesoins((cur) => {
    if (type in cur) { const { [type]: _retire, ...reste } = cur; return reste; }
    return { ...cur, [type]: "" };
  });
  const postesDispos = postes.some((p) => p.actif) || form.code_poste;
  return (
    <>
      <form className="k-formulaire k-grille-form" onSubmit={onSubmit}>
        <Champ libelle={t("comptes.fiche.champ_matricule")} value={form.matricule} onChange={set("matricule")} />
        <Champ libelle={t("comptes.form.acronyme")} value={form.acronyme} maxLength={3} placeholder={acronymePropose(form.prenom, form.nom)}
               onChange={(e) => setForm({ ...form, acronyme: e.target.value.toUpperCase() })} />
        <Champ libelle={t("comptes.form.nom")} value={form.nom} onChange={set("nom")} required />
        <Champ libelle={t("comptes.form.prenom")} value={form.prenom} onChange={set("prenom")} required />
        <Champ libelle={t("comptes.fiche.champ_email")} type="email" value={form.email} onChange={set("email")} />
        <Champ libelle={t("comptes.fiche.champ_entite")} element="select" value={form.entite_id} onChange={set("entite_id")}>
          <option value="">-</option>
          {entites.map((x) => <option key={x.id} value={x.id}>{x.nom}</option>)}
        </Champ>
        <div className="k-champ">
          <label className="k-libelle" htmlFor="salarie-service">{t("comptes.fiche.champ_service")}</label>
          <Autocomplete className="k-saisie" id="salarie-service" value={form.service} items={services} nouveau={t("comptes.form.nouveau_service")}
                        onChange={(v) => setForm({ ...form, service: v })} />
        </div>
        <div className="k-champ">
          {postesDispos ? (
            <>
              <Champ libelle={t("comptes.form.filtrer_postes")} type="search" value={filtrePoste} placeholder={t("comptes.form.filtrer_postes_placeholder")}
                     onChange={(e) => setFiltrePoste(e.target.value)} />
              <Champ libelle={t("comptes.fiche.champ_poste")} element="select" value={form.code_poste} onChange={set("code_poste")}>
                <option value="">{t("comptes.form.aucun_poste")}</option>
                {optionsPoste(postes, filtrePoste, form.code_poste).map((o) => <option key={o.code} value={o.code}>{o.libelle}</option>)}
              </Champ>
            </>
          ) : (
            <Champ libelle={t("comptes.fiche.champ_poste")} element="select" disabled><option>{t("comptes.form.aucun_poste_parametre")}</option></Champ>
          )}
          <p className="k-aide">{t("comptes.form.poste_absent")} <Bouton variante="discret" onClick={() => setDemandePoste(true)}>{t("comptes.form.demander_poste")}</Bouton></p>
        </div>
        <Champ libelle={t("comptes.personnes.col_statut")} element="select" value={form.statut} disabled={verrouille} onChange={set("statut")}
               aide={verrouille ? t("comptes.form.statut_verrouille") : undefined}>
          {choixStatutSalarie(verrouille ? editing.statut : null).map(([c, l]) => <option key={c} value={c}>{l}</option>)}
        </Champ>
        <Champ libelle={t("comptes.form.date_arrivee")} type="date" value={form.date_arrivee} onChange={set("date_arrivee")} />
        <Champ libelle={t("comptes.form.date_sortie")} type="date" value={form.date_sortie} onChange={set("date_sortie")} />
        {!editing && choix.length > 0 && (
          <fieldset className="k-groupe-cases k-pleine">
            <legend>{t("comptes.form.materiel_souhaite")}</legend>
            <p className="k-aide">{t("comptes.form.materiel_souhaite_aide")}</p>
            <ul className="k-liste-cases">
              {choix.map((c) => (
                <li key={c.nom} className="k-pile">
                  <label className="k-case">
                    <input type="checkbox" checked={c.nom in besoins} onChange={() => basculerBesoin(c.nom)} />{c.nom}
                  </label>
                  {c.nom in besoins && c.gammes.length > 0 && (
                    <select className="k-saisie k-retrait" aria-label={t("comptes.form.gamme_aria", { nom: c.nom })} value={besoins[c.nom]}
                            onChange={(e) => setBesoins({ ...besoins, [c.nom]: e.target.value })}>
                      <option value="">{t("comptes.form.gamme_non_precisee")}</option>
                      {c.gammes.map((g) => <option key={g} value={g}>{g}</option>)}
                    </select>
                  )}
                </li>
              ))}
            </ul>
          </fieldset>
        )}
        {erreur && <p className="k-msg-erreur k-pleine" role="alert">{`! ${erreur}`}</p>}
        <div className="k-rangee fin k-pleine">
          <Bouton onClick={onAnnuler}>{t("commun.annuler")}</Bouton>
          <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={envoi}>{editing ? t("commun.enregistrer") : t("commun.ajouter")}</Bouton>
        </div>
      </form>
      {/* Hors du formulaire de la fiche : la fenetre a son propre formulaire (jamais de formulaires imbriques). */}
      {demandePoste && <DemandePoste postes={postes} onClose={() => setDemandePoste(false)} />}
    </>
  );
}

// Comptes du portail salarie crees : identifiants et mots de passe provisoires, montres une seule fois.
function ComptesPortailCrees({ resultat, onFermer }) {
  const { aRenvoyer, autres } = trierIgnores(resultat.ignores);
  return (
    <form className="k-formulaire" onSubmit={(e) => { e.preventDefault(); onFermer(); }}>
      <p className="k-aide">{t("comptes.users.portail_aide")}</p>
      {resultat.crees.length > 0 && (
        <div className="k-defile" tabIndex={0} role="region" aria-label={t("comptes.users.portail_aria")}>
          <table className="k-tableau">
            <caption className="visually-hidden">{t("comptes.users.portail_aria")}</caption>
            <thead><tr><th scope="col">{t("comptes.users.portail_col_identifiant")}</th><th scope="col">{t("comptes.users.portail_col_mdp")}</th></tr></thead>
            <tbody>
              {resultat.crees.map((c) => (
                <tr key={c.account_id}><td className="k-id">{c.username}</td><td className="k-id">{c.mot_de_passe_provisoire || t("comptes.users.portail_lien_envoye")}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {aRenvoyer.length > 0 && (
        <p className="muted">{tn("comptes.users.portail_a_renvoyer", aRenvoyer.length, { raison: raisonIgnore(aRenvoyer[0]) })}</p>
      )}
      {autres.length > 0 && <p className="muted">{tn("comptes.users.portail_ignores", autres.length)}</p>}
      <div className="k-rangee fin">
        <Bouton variante="principal" type="submit">{t("comptes.users.portail_note_btn")}</Bouton>
      </div>
    </form>
  );
}

// Contenu de la fenetre de confirmation de la suppression en lot : refus motives et salaries supprimes.
function ApercuSuppression({ apercu }) {
  return (
    <>
      {apercu.refuses.length > 0 && (
        <div>
          <strong>{t("comptes.users.lot_refuses_entete", { nb: tn("comptes.nb.refuse", apercu.refuses.length) })}</strong>
          <ul>{apercu.refuses.map((r) => <li key={r.id}>{t("comptes.users.lot_num_id", { id: r.id })} : {r.raison}</li>)}</ul>
        </div>
      )}
      {apercu.apercu.length > 0 && (
        <div className="k-defile apercu-lot" tabIndex={0} role="region" aria-label={t("comptes.users.lot_fiches_aria")}>
          <table className="k-tableau">
            <caption className="visually-hidden">{t("comptes.users.lot_fiches_aria")}</caption>
            <thead><tr><th scope="col">{t("comptes.fiche.champ_matricule")}</th><th scope="col">{t("comptes.form.nom")}</th><th scope="col">{t("comptes.form.prenom")}</th></tr></thead>
            <tbody>{apercu.apercu.map((u) => (
              <tr key={u.id}><td className="k-id">{u.matricule || "-"}</td><td>{u.nom || "-"}</td><td>{u.prenom || "-"}</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </>
  );
}
