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
import { acronymePropose } from "../translitteration.js";
import { localeActive } from "../i18n.js";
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
  actionPrincipaleFiche, chargeurDeFiche, formulaireSalarie, libelleOngletFiche, lignesResumeFiche, ongletsFiche,
  routeParcoursFiche,
} from "../ficheSalarie.js";
import { etapesArrivee } from "../cycle.js";
import { EtapesParcours, JournalParcours, PastilleParcours } from "../components/EtapesParcours.jsx";
import { compter, formaterDate, pluriel } from "../format.js";
import { voitServiceEtDates } from "../lectureMinimisee.js";
import {
  INFO_DERNIERE_ACTIVITE, choixStatutSalarie, colonnesTriSalaries,
  filtrerListeSalaries, formaterDerniereActivite, nomSalarie, nombreFiltresActifs, pucesFiltresSalaries,
  salarieVerrouille, statsStatutsSalaries,
} from "../personnes.js";
import { paginer, trier } from "../tableau.js";
import { useTableau } from "../useTableau.js";

const VIDE = { matricule: "", acronyme: "", nom: "", prenom: "", entite_id: "", service: "", code_poste: "", email: "", statut: "actif", date_arrivee: "", date_sortie: "" };
const LOT_SUPPRESSION_MAX = 500;
const LOT_PORTAIL_MAX = 200;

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
  const [panneauFiltresOuvert, setPanneauFiltresOuvert] = useState(false);
  const [feuilleFiltresOuverte, setFeuilleFiltresOuverte] = useState(false);
  const [brouillonFiltres, setBrouillonFiltres] = useState({ entiteId: "", service: "", afficherSortis: false });
  useEffect(() => { if (!estEtroit) setFeuilleFiltresOuverte(false); }, [estEtroit]);

  // Colonne Derniere activite Kikan : visible uniquement si le role y a droit ET si le serveur renvoie le champ.
  const voitActivite = detaille && Array.isArray(items) && items.some((u) => "derniere_activite" in u);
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
    q: saisie, statut: filtreStatut, entiteId: filtreEntite, service: filtreService, afficherSortis, detaille,
  }), [lignes, saisie, filtreStatut, filtreEntite, filtreService, afficherSortis, detaille]);
  const triees = useMemo(() => (tri ? trier(visibles, tri, sens) : trier(visibles, "id", "desc")), [visibles, tri, sens]);
  const pag = useMemo(() => paginer(triees, page, taille), [triees, page, taille]);
  const detail = lignes.find((u) => u.id === detailId) || null;

  const pucesActives = useMemo(() => pucesFiltresSalaries({
    entiteId: filtreEntite, service: filtreService, afficherSortis, entites, detaille, estEtroit,
  }), [filtreEntite, filtreService, afficherSortis, entites, detaille, estEtroit]);
  const nbFiltres = nombreFiltresActifs({
    entiteId: filtreEntite, service: filtreService, afficherSortis, entites, detaille, estEtroit,
  });
  const nbResultatsBrouillon = useMemo(() => {
    if (!feuilleFiltresOuverte) return 0;
    return filtrerListeSalaries(lignes, {
      q: saisie,
      statut: filtreStatut,
      entiteId: brouillonFiltres.entiteId,
      service: brouillonFiltres.service,
      afficherSortis: brouillonFiltres.afficherSortis,
      detaille,
    }).length;
  }, [feuilleFiltresOuverte, lignes, saisie, filtreStatut, brouillonFiltres, detaille]);

  const chercher = (v) => { setSaisie(v); setParam("page", ""); };
  const basculerTuileStatut = (code) => { setFiltreStatut((cur) => (cur === code ? "" : code)); setParam("page", ""); };
  const choisirEntite = (id) => { setFiltreEntite(id); setParam("page", ""); };
  const choisirService = (v) => { setFiltreService(v); setParam("page", ""); };
  const basculerSortis = (v) => { setAfficherSortis(Boolean(v)); setParam("page", ""); };
  const effacerFiltres = () => {
    setSaisie("");
    setFiltreStatut("");
    setFiltreEntite("");
    setFiltreService("");
    setAfficherSortis(false);
    setParam("page", "");
  };
  const retirerPuce = (clePuce) => {
    if (clePuce === "entite") setFiltreEntite("");
    else if (clePuce === "service") setFiltreService("");
    else if (clePuce === "sortis") setAfficherSortis(false);
    setParam("page", "");
  };
  const ouvrirBoutonFiltres = () => {
    if (estEtroit) {
      setBrouillonFiltres({ entiteId: filtreEntite, service: filtreService, afficherSortis });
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
    setParam("page", "");
    setFeuilleFiltresOuverte(false);
  };
  const effacerBrouillonFiltres = () => setBrouillonFiltres({ entiteId: "", service: "", afficherSortis: false });

  // ---- Feuille d'ajout et de modification ----
  const ouvrirAjout = () => { setEditing(null); setForm(VIDE); setBesoins({}); setErrFeuille(null); setFeuilleOuverte(true); };
  // La ligne de liste ne porte pas l'e-mail ni l'acronyme pour les roles autres qu'informatique (GET /users minimise) :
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
      setErr(r.etat === "erreur" ? errorText(r.erreur) : "Fiche incomplète : modification impossible sans risque d'effacer des champs.");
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
        setMsg(`Fiche de ${form.prenom} ${form.nom} modifiée.`);
      } else {
        const homonyme = (items || []).find((u) => cle(u.nom) === cle(form.nom) && cle(u.prenom) === cle(form.prenom));
        if (homonyme && !(await confirm({
          title: "Un salarié du même nom existe déjà",
          message: `${nomSalarie(homonyme)} existe déjà (${entiteNom(homonyme.entite_id) || "sans entité"}). Créer quand même ? Dans ce cas, pensez à différencier l'acronyme.`,
          confirmLabel: "Créer quand même",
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
        setMsg(`${form.prenom} ${form.nom} ajouté${ok ? `, ${compter(ok, "souhait")} de matériel ${pluriel(ok, "enregistré")}` : ""}.`);
        if (echecs.length) setErr(`Souhait non enregistré (${echecs.join(", ")}) : signalez-le à l'informatique.`);
      }
      load();
    } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); } finally { setEnvoi(false); }
  };

  // ---- Suppression d'une fiche (fiche 360°, informatique seulement) ----
  // Saisie du matricule pour confirmer (mécanisme existant de la charte) : le mot attendu est le matricule saisi.
  const supprimer = async (u) => {
    setErr(null); setMsg(null);
    const ok = await demanderSuppression({
      quoi: "cette fiche salarié",
      elements: [{ cle: u.id, libelle: nomSalarie(u), detail: u.matricule || undefined }],
      consequence: "Cette suppression est définitive. Un salarié avec historique se conserve (statut Sorti, page Sorties) ; son effacement relève de la purge RGPD.",
      motAConfirmer: u.matricule || "SUPPRIMER",
    });
    if (!ok) return;
    try {
      await api.del(`/users/${u.id}`);
      setMsg(`Fiche de ${nomSalarie(u)} supprimée.`);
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
      setMsg(`${compter(r.crees.length, "compte")} portail ${pluriel(r.crees.length, "créé")}${r.ignores.length ? `, ${compter(r.ignores.length, "ignoré")}` : ""}.`);
      setSel(new Set());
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
        setErr(`Aucun salarié à supprimer : ${apercu.refuses.map((x) => `n° ${x.id} (${x.raison})`).slice(0, 5).join(" ; ")}`);
        return;
      }
      const nSup = apercu.supprimes.length;
      const valide = await confirm({
        title: `Supprimer ${compter(nSup, "salarié")} ?`,
        message: "Cette suppression est définitive. Un salarié avec historique se conserve (statut Sorti, page Sorties) ; son effacement relève de la purge RGPD.",
        details: <ApercuSuppression apercu={apercu} />,
        confirmLabel: `Confirmer : supprimer ${compter(nSup, "salarié")}`,
        danger: true,
        requireText: "SUPPRIMER",  // suppression de masse : mot a taper (charte)
      });
      if (!valide) return;
      const r = await api.post("/users/suppression-lot", { ids: [...sel], simulation: false });
      setMsg(`${compter(r.supprimes.length, "salarié")} ${pluriel(r.supprimes.length, "supprimé")}${r.refuses.length ? `, ${compter(r.refuses.length, "refusé")}` : ""}.`);
      if (detailId && r.supprimes.includes(detailId)) setDetailId(null);
      setSel(new Set()); await load();
      requestAnimationFrame(() => { if (document.activeElement === document.body) titreListe.current?.focus(); });
    } catch (ex) { setErr(errorText(ex)); } finally { lotEnCours.current = false; }
  };
  const selNb = sel.size;
  const filtreToute = triees.length > 0 && triees.every((u) => sel.has(u.id));
  const aAutresFiltres = filtreStatut !== "" || filtreEntite !== "" || (detaille && filtreService !== "") || afficherSortis;
  const estFiltre = saisie.trim() !== "" || aAutresFiltres;

  const colonnes = [
    { cle: "matricule", titre: "Matricule", triable: true, rendu: (u) => (u.matricule ? <span className="k-id">{u.matricule}</span> : "-") },
    { cle: "nom_tri", titre: "Nom", triable: true, rendu: nomSalarie },
    { cle: "filiale", titre: "Filiale", triable: true, rendu: (u) => u.filiale || "-" },
    detaille && { cle: "service", titre: "Service", triable: true, rendu: (u) => u.service || "-" },
    detaille && { cle: "poste", titre: "Poste", triable: true },
    { cle: "statut", titre: "Statut", triable: true, rendu: (u) => <BadgeStatut domaine="salarie" code={u.statut} /> },
    detaille && { cle: "date_arrivee", titre: "Arrivée", triable: true, classe: "chiffres", rendu: (u) => formaterDate(u.date_arrivee) },
    voitActivite && {
      cle: "derniere_activite",
      titre: "Dernière activité Kikan",
      triable: true,
      classe: "chiffres k-col-activite",
      infoBulle: INFO_DERNIERE_ACTIVITE,
      rendu: (u) => (
        <span className={u.derniere_activite ? undefined : "muted"} title={INFO_DERNIERE_ACTIVITE}>
          {formaterDerniereActivite(u.derniere_activite)}
        </span>
      ),
    },
  ].filter(Boolean);

  return (
    <div>
      <div className="k-entete-page">
        <h1>Utilisateurs</h1>
        {writable && <Bouton variante="principal" onClick={ouvrirAjout}>Ajouter un salarié…</Bouton>}
      </div>
      <Feedback err={err} msg={msg} />

      {items !== null && (
        <ul className="k-chiffres k-chiffres-salaries" aria-label="Synthèse par statut">
          {stats.tuiles.map((t) => (
            <CarteChiffre key={t.code} libelle={t.libelle} valeur={t.valeur} denominateur={t.denominateur}
                          aide={t.aide} anneau={{ pct: t.pct, ton: t.ton }}
                          actif={filtreStatut === t.code} onClick={() => basculerTuileStatut(t.code)} />
          ))}
        </ul>
      )}

      <section className="card" aria-label="Recherche et filtres">
        <div className="k-outils-salaries">
          <Champ libelle="Rechercher un salarié" type="search" value={saisie} onChange={(e) => chercher(e.target.value)}
                 placeholder="Nom, prénom ou matricule" className="k-champ-recherche-salaries" />
          {entites.length > 0 && (
            <div className="k-defile-puces k-bureau-seulement" role="group" aria-label="Filtrer par entité">
              <Bouton className="k-puce" aria-pressed={filtreEntite === ""} onClick={() => choisirEntite("")}>Toutes les entités</Bouton>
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
            Filtres
            {nbFiltres > 0 && (
              <>
                <span className="k-compteur-filtre">{nbFiltres}</span>
                <span className="visually-hidden"> {pluriel(nbFiltres, "actif", "actifs")}</span>
              </>
            )}
          </Bouton>
        </div>

        <div id="panneau-filtres-salaries" className="k-panneau-filtres k-bureau-seulement" hidden={!panneauFiltresOuvert}>
          {detaille && (
            <Champ libelle="Service" element="select" value={filtreService} onChange={(e) => choisirService(e.target.value)}>
              <option value="">Tous les services</option>
              {servicesDispos.map((s) => <option key={s} value={s}>{s}</option>)}
            </Champ>
          )}
          <label className="k-case k-filtre-case">
            <input type="checkbox" checked={afficherSortis} onChange={(e) => basculerSortis(e.target.checked)} />
            Afficher les salariés sortis
          </label>
          <div className="k-panneau-filtres-actions">
            <Bouton variante="discret" onClick={effacerFiltres}>Effacer les filtres</Bouton>
          </div>
        </div>

        {pucesActives.length > 0 && (
          <ul className="k-rangee k-puces k-puces-liste" aria-label="Filtres actifs">
            {pucesActives.map((p) => (
              <li key={p.cle}>
                <Bouton petit className="k-puce" aria-label={`Retirer le filtre : ${p.libelle}`} onClick={() => retirerPuce(p.cle)}>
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
            <h2 id="titre-liste-salaries" ref={titreListe} tabIndex={-1}>Liste des salariés</h2>
            {items && (
              <p className="muted" role="status">
                <strong>{compter(visibles.length, "résultat")}</strong>
                {estFiltre && ` sur ${compter(items.length, "salarié")}`}
              </p>
            )}
          </div>
          {informatique && items && visibles.length > 0 && (
            <div className="k-rangee k-barre-selection">
              <Bouton petit onClick={() => cocher(triees, !filtreToute)}>
                {filtreToute ? `Tout décocher (${triees.length})` : `Tout cocher (${triees.length})`}
              </Bouton>
              {selNb > 0 && <>
                <strong>{compter(selNb, "sélectionné")}</strong>
                <Bouton variante="discret" onClick={() => setSel(new Set())}>Vider la sélection</Bouton>
                <Bouton petit onClick={creerComptesPortailLot} disabled={selNb > LOT_PORTAIL_MAX}>Créer les comptes portail</Bouton>
                <Bouton petit onClick={supprimerLot} disabled={selNb > LOT_SUPPRESSION_MAX}>Supprimer la sélection…</Bouton>
                {selNb > LOT_PORTAIL_MAX && <span className="k-msg-erreur" role="alert">{`! ${LOT_PORTAIL_MAX} comptes portail au plus par lot, ${LOT_SUPPRESSION_MAX} salariés au plus par suppression.`}</span>}
              </>}
            </div>
          )}
          {items === null ? <Loading label="Chargement des salariés" />
            : items.length === 0 ? <Empty title="Aucun salarié enregistré" hint={writable ? "Ajoutez un salarié ou importez un fichier." : "Les salariés sont saisis par les RH ou l'informatique."} />
            : visibles.length === 0 ? (
              !aAutresFiltres && saisie.trim() !== "" ? (
                <Empty title="Aucun salarié ne correspond" hint="Vérifiez l'orthographe ou effacez la recherche.">
                  <Bouton onClick={() => chercher("")}>Effacer la recherche</Bouton>
                </Empty>
              ) : !aAutresFiltres ? (
                <Empty title="Aucun salarié actif ou à venir" hint="Tous les salariés de votre périmètre sont sortis.">
                  <Bouton onClick={() => basculerSortis(true)}>Afficher les salariés sortis</Bouton>
                </Empty>
              ) : (
                <Empty title="Aucun salarié ne correspond" hint="Essayez d'élargir la recherche ou de retirer un filtre.">
                  <Bouton onClick={effacerFiltres}>Effacer les filtres</Bouton>
                </Empty>
              )
            ) : (
              <>
                <p className="muted">Entrée ou un clic ouvre la fiche d'une ligne.</p>
                {voitActivite && (
                  <p className="muted">Dernière activité Kikan : la date du dernier événement, jamais son contenu.</p>
                )}
                {/* Sur petit ecran, les en-tetes de colonnes sont masques : le tri se choisit ici. */}
                <div className="k-tri-mobile">
                  <Champ libelle="Trier par" element="select" value={tri} onChange={(e) => choisirTri(e.target.value)}>
                    <option value="">Derniers ajoutés</option>
                    {colonnesTri.map(([c, libelle]) => <option key={c} value={c}>{libelle}</option>)}
                  </Champ>
                  {tri && (
                    <Bouton onClick={inverserSens} aria-label={sens === "asc" ? "Tri croissant, cliquer pour inverser" : "Tri décroissant, cliquer pour inverser"}>
                      <span aria-hidden="true">{sens === "asc" ? "▲ " : "▼ "}</span>{sens === "asc" ? "Croissant" : "Décroissant"}
                    </Bouton>
                  )}
                </div>
                <Tableau legende="Salariés, page affichée" legendeMasquee colonnes={colonnes} lignes={pag.tranche} empilable
                         tri={{ tri, sens, onTri: changerTri }} onOuvrir={(u) => setDetailId(u.id)}
                         onModifier={writable ? ouvrirModification : undefined} onActualiser={load}
                         ligneActive={detailId ?? undefined} idLigne={(u) => `salarie-${u.id}`}
                         selection={informatique ? { choisis: sel, basculer, cocherTout: (v) => cocher(pag.tranche, v), libelle: nomSalarie } : undefined} />
                <Pagination pag={pag} taille={taille} objet="salarié" onTaille={changerTaille} onPage={changerPage} />
              </>
            )}
        </section>
        {detail && (
          <Fiche360 key={detail.id} u={detail} role={user.role}
                    onFermer={() => setDetailId(null)} onModifier={ouvrirModification} onSupprimer={supprimer} />
        )}
      </div>

      <Feuille ouverte={estEtroit && feuilleFiltresOuverte} onFermer={() => setFeuilleFiltresOuverte(false)} titre="Filtres">
        <form className="k-formulaire k-filtres-feuille" onSubmit={appliquerBrouillonFiltres}>
          <p className="k-aide">Affinez la liste des salariés.</p>
          {entites.length > 0 && (
            <div className="k-champ">
              <span className="k-libelle" id="etq-fd-entite">Entité</span>
              <div className="k-defile-puces" role="group" aria-labelledby="etq-fd-entite">
                <Bouton className="k-puce" aria-pressed={brouillonFiltres.entiteId === ""}
                        onClick={() => setBrouillonFiltres((f) => ({ ...f, entiteId: "" }))}>
                  Toutes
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
            <Champ libelle="Service" element="select" value={brouillonFiltres.service}
                   onChange={(e) => setBrouillonFiltres((f) => ({ ...f, service: e.target.value }))}>
              <option value="">Tous les services</option>
              {servicesDispos.map((s) => <option key={s} value={s}>{s}</option>)}
            </Champ>
          )}
          <label className="k-case">
            <input type="checkbox" checked={brouillonFiltres.afficherSortis}
                   onChange={(e) => setBrouillonFiltres((f) => ({ ...f, afficherSortis: e.target.checked }))} />
            Afficher les salariés sortis
          </label>
          <div className="k-rangee fin">
            <Bouton variante="discret" onClick={effacerBrouillonFiltres}>Effacer</Bouton>
            <Bouton onClick={() => setFeuilleFiltresOuverte(false)}>Annuler</Bouton>
            <Bouton variante="principal" type="submit" aria-live="polite">
              {`Afficher ${compter(nbResultatsBrouillon, "résultat")}`}
            </Bouton>
          </div>
        </form>
      </Feuille>

      {writable && (
        <Feuille ouverte={feuilleOuverte} onFermer={fermerFeuille}
                 titre={editing || lectureFiche ? `Modifier la fiche de ${nomSalarie(editing || lectureFiche)}` : "Ajouter un salarié"}>
          {lectureFiche ? (
            <div className="k-formulaire">
              <Loading label="Chargement de la fiche" />
              <div className="k-rangee fin"><Bouton onClick={fermerFeuille}>Annuler</Bouton></div>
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
               titre={`Comptes portail créés (${portailRes?.crees.length ?? 0})`}>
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

// Fiche 360° d'un salarié (lot D3, maquette v4 Nuit) : le clic sur une ligne l'ouvre dans le panneau latéral, avec des
// onglets bornés au rôle (un onglet non permis n'existe pas dans la page). Le pied porte l'action principale selon
// l'état et le rôle ; la suppression, réservée à l'informatique, reste dans l'onglet Résumé (texte rouge discret).
// Les données viennent des routes existantes, déjà servies au rôle : GET /users pour le résumé,
// GET /lifecycle/holdings/{id} (matériel), GET /users/{id}/applications (accès, rh et informatique),
// GET /arrivee/{id} ou GET /parcours/depart/{id} (parcours, rh et informatique), POST /tickets/recherche (tickets,
// informatique seulement) : aucun champ affiché que l'API ne renvoie déjà à ce rôle (minimisation RGPD).
function Fiche360({ u, role, onFermer, onModifier, onSupprimer }) {
  const onglets = ongletsFiche(role);
  const [onglet, setOnglet] = useState(onglets[0]);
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
          <div className="k-rangee"><Bouton onClick={reessayer}>Réessayer</Bouton></div>
        </div>
      ) : null;
  const action = actionPrincipaleFiche(u, role);
  const ecrit = role === "rh" || role === "informatique";
  const pied = action || ecrit ? (
    <>
      {action?.type === "lien" && <Link className="k-btn k-btn-principal" to={action.to}>{action.libelle}</Link>}
      {action?.type === "modifier" && <Bouton variante="principal" onClick={() => onModifier(u)}>{action.libelle}</Bouton>}
      {ecrit && action?.type !== "modifier" && <Bouton onClick={() => onModifier(u)}>Modifier…</Bouton>}
    </>
  ) : null;
  return (
    <PanneauDetail titre={nomSalarie(u)} onFermer={onFermer} pied={pied}>
      <div className="k-badges"><BadgeStatut domaine="salarie" code={u.statut} /></div>
      <Onglets libelle="Sections de la fiche" options={onglets.map((cle) => [cle, libelleOngletFiche(cle)])}
               valeur={onglet} onChange={setOnglet} idPrefix={`fiche-${u.id}`} />
      <div role="tabpanel" id={`fiche-${u.id}-panneau`} aria-labelledby={`fiche-${u.id}-tab-${onglet}`} tabIndex={0}
           className="k-panneau-corps">
        {onglet === "resume" && (
          <>
            <dl className="k-liste-def">
              {lignesResumeFiche(u, { role, entite: u.filiale, poste: u.poste }).map(([libelle, valeur, identifiant]) => (
                <div key={libelle}><dt>{libelle}</dt><dd className={identifiant ? "k-id" : undefined}>{valeur}</dd></div>
              ))}
            </dl>
            {salarieVerrouille(u.statut) && <p className="muted">Ce salarié est en départ ou sorti : son statut se gère depuis la page Sorties.</p>}
            {role === "informatique" && (
              <div className="k-zone-discrete">
                <p className="muted">La suppression efface la fiche et ses accès. Elle est tracée dans le journal d'audit.</p>
                <Bouton variante="danger-discret" onClick={() => onSupprimer(u)}>Supprimer le salarié…</Bouton>
              </div>
            )}
          </>
        )}
        {onglet === "materiel" && (chargement(materiel, errMateriel, reessayerMateriel, "Chargement du matériel") || (
          materiel.length === 0 ? <Empty title="Aucun matériel remis" hint="Ce salarié n'a pas encore de matériel." />
            : (
              <ul className="k-liste-fiche">
                {materiel.map((m) => (
                  <li key={m.id}>
                    <span className="k-ligne-materiel">
                      <strong>{[m.marque, m.modele].filter(Boolean).join(" ") || `Matériel n° ${m.id}`}</strong>
                      <span className="muted"><span className="k-id">{m.identifiant_interne || `#${m.id}`}</span></span>
                    </span>
                    <BadgeStatut domaine="materiel" code={m.statut} />
                  </li>
                ))}
              </ul>
            )
        ))}
        {onglet === "acces" && (chargement(acces, errAcces, reessayerAcces, "Chargement des accès") || (
          acces.length === 0 ? <Empty title="Aucun accès" hint="Ce salarié n'a aucun accès applicatif." />
            : (
              <ul className="k-liste-fiche">
                {acces.map((a) => (
                  <li key={a.id}>
                    <span className="k-ligne-materiel">
                      <strong>{a.application_nom}</strong>
                      <span className="muted">{a.acces ? "Accordé" : "Retiré"}{a.note ? ` - ${a.note}` : ""}</span>
                    </span>
                    <span className="muted">{[a.attribue_par, a.date_maj ? formaterDate(a.date_maj) : ""].filter(Boolean).join(" · ")}</span>
                  </li>
                ))}
              </ul>
            )
        ))}
        {onglet === "parcours" && (chargement(parcours, errParcours, reessayerParcours, "Chargement du parcours") || (
          <>
            <PastilleParcours etapes={parcours.etapes || []} etapeCourante={parcours.etape_courante}
                              reserves={parcours.reserves} />
            <EtapesParcours etapes={u.statut === "prevu" ? etapesArrivee(parcours.etapes) : parcours.etapes}
                            etapeCourante={parcours.etape_courante} />
            {(parcours.journal || []).length > 0 && <JournalParcours journal={parcours.journal} />}
          </>
        ))}
        {onglet === "tickets" && (chargement(tickets, errTickets, reessayerTickets, "Chargement des tickets") || (
          tickets.items.length === 0 ? <Empty title="Aucun ticket" hint="Aucun ticket pour ce salarié." />
            : (
              <>
                {tickets.items.length < tickets.total && (
                  <p className="muted" role="status">{compter(tickets.items.length, "ticket")} sur {compter(tickets.total, "ticket")}</p>
                )}
                <ul className="k-liste-fiche">
                {tickets.items.map((t) => (
                  <li key={t.id}>
                    <span className="k-ligne-materiel">
                      <Link to={`/tickets/${t.id}`} className="k-id">{t.reference}</Link>
                      <strong>{t.titre}</strong>
                    </span>
                    <span className="k-badges">
                      <BadgeStatut domaine="ticket" code={t.statut} />
                      {t.niveau_securite && t.niveau_securite !== "aucun" && <BadgeStatut domaine="ticket_securite" code={t.niveau_securite} />}
                    </span>
                    <span className="muted">{[t.nature_libelle, formaterDate(t.cree_le)].filter(Boolean).join(" - ")}</span>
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

// Formulaire de la feuille : identite, rattachement, dates, puis souhaits de materiel (a la creation seulement).
function FormulaireSalarie({ form, setForm, editing, entites, services, postes, choix, besoins, setBesoins, erreur, envoi, onSubmit, onAnnuler }) {
  const [filtrePoste, setFiltrePoste] = useState("");
  const [demandePoste, setDemandePoste] = useState(false);  // fenetre « Demander un nouveau poste »
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const verrouille = editing && salarieVerrouille(editing.statut);
  const basculerBesoin = (t) => setBesoins((cur) => {
    if (t in cur) { const { [t]: _retire, ...reste } = cur; return reste; }
    return { ...cur, [t]: "" };
  });
  const postesDispos = postes.some((p) => p.actif) || form.code_poste;
  return (
    <>
      <form className="k-formulaire k-grille-form" onSubmit={onSubmit}>
        <Champ libelle="Matricule" value={form.matricule} onChange={set("matricule")} />
        <Champ libelle="Acronyme (3 lettres)" value={form.acronyme} maxLength={3} placeholder={acronymePropose(form.prenom, form.nom)}
               onChange={(e) => setForm({ ...form, acronyme: e.target.value.toUpperCase() })} />
        <Champ libelle="Nom" value={form.nom} onChange={set("nom")} required />
        <Champ libelle="Prénom" value={form.prenom} onChange={set("prenom")} required />
        <Champ libelle="E-mail" type="email" value={form.email} onChange={set("email")} />
        <Champ libelle="Filiale / entité" element="select" value={form.entite_id} onChange={set("entite_id")}>
          <option value="">-</option>
          {entites.map((x) => <option key={x.id} value={x.id}>{x.nom}</option>)}
        </Champ>
        <div className="k-champ">
          <label className="k-libelle" htmlFor="salarie-service">Service</label>
          <Autocomplete className="k-saisie" id="salarie-service" value={form.service} items={services} nouveau="Nouveau service"
                        onChange={(v) => setForm({ ...form, service: v })} />
        </div>
        <div className="k-champ">
          {postesDispos ? (
            <>
              <Champ libelle="Filtrer les postes" type="search" value={filtrePoste} placeholder="Libellé ou alias"
                     onChange={(e) => setFiltrePoste(e.target.value)} />
              <Champ libelle="Poste" element="select" value={form.code_poste} onChange={set("code_poste")}>
                <option value="">Aucun poste</option>
                {optionsPoste(postes, filtrePoste, form.code_poste).map((o) => <option key={o.code} value={o.code}>{o.libelle}</option>)}
              </Champ>
            </>
          ) : (
            <Champ libelle="Poste" element="select" disabled><option>Aucun poste paramétré</option></Champ>
          )}
          <p className="k-aide">Poste absent de la liste ? <Bouton variante="discret" onClick={() => setDemandePoste(true)}>Demander un nouveau poste</Bouton></p>
        </div>
        <Champ libelle="Statut" element="select" value={form.statut} disabled={verrouille} onChange={set("statut")}
               aide={verrouille ? "En départ ou sorti : le statut se gère depuis la page Sorties." : undefined}>
          {choixStatutSalarie(verrouille ? editing.statut : null).map(([c, l]) => <option key={c} value={c}>{l}</option>)}
        </Champ>
        <Champ libelle="Date d'arrivée" type="date" value={form.date_arrivee} onChange={set("date_arrivee")} />
        <Champ libelle="Date de sortie" type="date" value={form.date_sortie} onChange={set("date_sortie")} />
        {!editing && choix.length > 0 && (
          <fieldset className="k-groupe-cases k-pleine">
            <legend>Matériel souhaité</legend>
            <p className="k-aide">Indiquez ce dont le salarié a besoin ; précisez la gamme si elle est proposée. L'informatique choisira le matériel exact.</p>
            <ul className="k-liste-cases">
              {choix.map((c) => (
                <li key={c.nom} className="k-pile">
                  <label className="k-case">
                    <input type="checkbox" checked={c.nom in besoins} onChange={() => basculerBesoin(c.nom)} />{c.nom}
                  </label>
                  {c.nom in besoins && c.gammes.length > 0 && (
                    <select className="k-saisie k-retrait" aria-label={`Gamme : ${c.nom}`} value={besoins[c.nom]}
                            onChange={(e) => setBesoins({ ...besoins, [c.nom]: e.target.value })}>
                      <option value="">Gamme : non précisée</option>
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
          <Bouton onClick={onAnnuler}>Annuler</Bouton>
          <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={envoi}>{editing ? "Enregistrer" : "Ajouter"}</Bouton>
        </div>
      </form>
      {/* Hors du formulaire de la fiche : la fenetre a son propre formulaire (jamais de formulaires imbriques). */}
      {demandePoste && <DemandePoste postes={postes} onClose={() => setDemandePoste(false)} />}
    </>
  );
}

// Comptes du portail salarie crees : identifiants et mots de passe provisoires, montres une seule fois.
function ComptesPortailCrees({ resultat, onFermer }) {
  return (
    <form className="k-formulaire" onSubmit={(e) => { e.preventDefault(); onFermer(); }}>
      <p className="k-aide">Les mots de passe provisoires ne sont affichés qu'une seule fois : notez-les maintenant. Ils devront être changés à la première connexion.</p>
      {resultat.crees.length > 0 && (
        <div className="k-defile" tabIndex={0} role="region" aria-label="Comptes créés">
          <table className="k-tableau">
            <caption className="visually-hidden">Comptes créés</caption>
            <thead><tr><th scope="col">Identifiant</th><th scope="col">Mot de passe provisoire</th></tr></thead>
            <tbody>
              {resultat.crees.map((c) => (
                <tr key={c.account_id}><td className="k-id">{c.username}</td><td className="k-id">{c.mot_de_passe_provisoire || "(lien envoyé)"}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {resultat.ignores?.length > 0 && (
        <p className="muted">{compter(resultat.ignores.length, "salarié")} {pluriel(resultat.ignores.length, "ignoré")} : compte déjà existant ou salarié non actif.</p>
      )}
      <div className="k-rangee fin">
        <Bouton variante="principal" type="submit">J'ai noté les mots de passe</Bouton>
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
          <strong>{compter(apercu.refuses.length, "refusé")} :</strong>
          <ul>{apercu.refuses.map((r) => <li key={r.id}>n° {r.id} : {r.raison}</li>)}</ul>
        </div>
      )}
      {apercu.apercu.length > 0 && (
        <div className="k-defile apercu-lot" tabIndex={0} role="region" aria-label="Fiches concernées">
          <table className="k-tableau">
            <caption className="visually-hidden">Fiches concernées</caption>
            <thead><tr><th scope="col">Matricule</th><th scope="col">Nom</th><th scope="col">Prénom</th></tr></thead>
            <tbody>{apercu.apercu.map((u) => (
              <tr key={u.id}><td className="k-id">{u.matricule || "-"}</td><td>{u.nom || "-"}</td><td>{u.prenom || "-"}</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </>
  );
}
