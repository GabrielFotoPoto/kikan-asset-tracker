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
import { Link, useSearchParams } from "react-router-dom";
import { api, champErreur, errorText } from "../api.js";
import { canWrite, useAuth } from "../auth.jsx";
import Autocomplete from "../components/Autocomplete.jsx";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import DupliquerMateriel from "../components/DupliquerMateriel.jsx";
import { Feedback, useNotify } from "../components/Notifications.jsx";
import Pagination from "../components/Pagination.jsx";
import { Empty, Loading, useFocusErreur } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import { useDialogueSuppression } from "../components/charte/DialogueSuppression.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import PanneauDetail from "../components/charte/PanneauDetail.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { adresseNouveaux, idsNouveaux } from "../dupliquer.js";
import { compter, formaterDate, pluriel } from "../format.js";
import { localeActive, t, tn } from "../i18n.js";
import { messageMateriel } from "../materiel.js";
import { choixStatutMateriel, identifiantMateriel, mentionRetour, nomMateriel, statutFige } from "../parc.js";
import { codesStatut, statut } from "../statuts.js";
import { fold, paginer, trier } from "../tableau.js";
import { useTableau } from "../useTableau.js";

const DATES = ["date_achat", "fin_garantie", "echeance_renouvellement"];
const TEXTES = ["identifiant_interne", "type", "marque", "modele", "numero_serie", "notes"];
// Colonnes triables, dans l'ordre du tableau. Sans tri choisi : les derniers ajoutes d'abord (id decroissant).
const COLONNES = [
  ["identifiant_interne", "Id interne"], ["type", "Type"], ["marque", "Marque"],
  ["modele", "Modèle"], ["numero_serie", "N° de série"], ["statut", "Statut"],
];
const VIDE = {
  identifiant_interne: "", type: "", marque: "", modele: "", numero_serie: "",
  date_achat: "", fin_garantie: "", echeance_renouvellement: "", statut: "stock", entite_id: "", notes: "",
};
const ROUTES_LOT = { suppression: "/assets/suppression-lot", reforme: "/assets/reforme-lot" };
const LOT_MAX = 500;
const libelleStatut = (code) => statut("materiel", code).libelle;

// Materiel : liste filtree et triee (filtres dans l'adresse, lien partageable), inspecteur a la demande (panneau de detail),
// ajout et modification dans une feuille, actions en lot avec apercu. ?asset=ID (etiquettes QR) ouvre l'inspecteur.
export default function Assets() {
  const { user } = useAuth();
  const writable = canWrite(user.role, "materiel");
  const notify = useNotify();
  const confirm = useConfirm();
  const demanderSuppression = useDialogueSuppression();
  const [params, setParams] = useSearchParams();
  const q = params.get("q") || "";
  const filtre = params.get("statut") || "";
  const filtreType = params.get("type") || "";
  const filtreTypeSauf = params.get("typesauf") === "1";   // vrai : tous les types sauf celui choisi
  const filtreRetour = params.get("retour") === "1";       // vrai : seulement les retours en stock (deja remis, restitues)
  const filtreEntite = params.get("entite") || "";
  const nouveaux = useMemo(() => new Set(idsNouveaux(params.get("nouveaux"))), [params]);   // materiels qui viennent d'etre dupliques
  const idCible = Number(params.get("asset")) || null;
  // Tri, sens, nombre de lignes et page vivent dans l'adresse (voir useTableau.js) ; les filtres ci-dessus aussi.
  const { tri, sens, taille, page, setParam, changerTri, choisirTri, inverserSens, changerTaille, changerPage } =
    useTableau(params, setParams, COLONNES);
  const [items, setItems] = useState(null);
  const [entites, setEntites] = useState([]);
  const [types, setTypes] = useState([]);
  const [retours, setRetours] = useState({});
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const [detailId, setDetailId] = useState(null);     // materiel ouvert dans l'inspecteur
  const [feuilleOuverte, setFeuilleOuverte] = useState(false);
  const [aDupliquer, setADupliquer] = useState(null);  // materiel modele de la feuille « Dupliquer » (null : fermee)
  const [editing, setEditing] = useState(null);       // materiel en modification dans la feuille (null : ajout)
  const [form, setForm] = useState(VIDE);
  const [errFeuille, setErrFeuille] = useState(null);
  const [champErr, setChampErr] = useState(null);
  useFocusErreur(errFeuille, champErr);
  const titreListe = useRef(null);

  const load = () => api.get("/assets").then(setItems).catch((e) => setErr(errorText(e)));
  useEffect(() => { api.get("/entites").then(setEntites).catch(() => {}); load(); }, []);
  useEffect(() => { api.get("/assets/catalogue/types").then(setTypes).catch(() => {}); }, [items]);
  // Retours en stock : materiels deja remis puis restitues (id -> date du dernier retour), calcules par le serveur.
  useEffect(() => {
    api.get("/assets/retours-stock").then((r) => setRetours(Object.fromEntries(r.map((x) => [x.asset_id, x.retour_le])))).catch(() => {});
  }, [items]);

  const detail = items?.find((a) => a.id === detailId) || null;
  const nomEntite = (id) => entites.find((e) => e.id === id)?.nom || "-";

  // ---- Feuille d'ajout et de modification ----
  const ouvrirAjout = () => { setEditing(null); setForm(VIDE); setErrFeuille(null); setFeuilleOuverte(true); };
  const ouvrirModification = (a) => {
    const f = { ...VIDE, statut: a.statut, entite_id: a.entite_id ?? "" };
    for (const k of [...TEXTES, ...DATES]) f[k] = a[k] || "";
    setEditing(a); setForm(f); setErrFeuille(null); setFeuilleOuverte(true);
  };
  const fermerFeuille = () => { setFeuilleOuverte(false); setErrFeuille(null); };
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  const enregistrer = async (e) => {
    e.preventDefault();
    setErrFeuille(null); setErr(null); setMsg(null);
    const manque = messageMateriel({ ...form, id_externe: editing?.id_externe });
    if (manque) {
      setErrFeuille(manque); setChampErr(null);
      // Premier champ manquant dans l'ordre du formulaire : le type, sinon l'id interne.
      document.getElementById(form.type.trim() ? "materiel-id-interne" : "materiel-type")?.focus();
      return;
    }
    const payload = { ...form, entite_id: form.entite_id ? Number(form.entite_id) : null };
    for (const k of [...DATES, ...TEXTES]) if (payload[k] === "") payload[k] = null;
    // Champs non affiches dans le formulaire : conserves tels quels a la modification.
    if (editing) { payload.source = editing.source; payload.id_externe = editing.id_externe; }
    try {
      if (editing) await api.put(`/assets/${editing.id}`, payload);
      else await api.post("/assets", payload);
      setMsg(editing ? "Matériel modifié." : "Matériel ajouté.");
      fermerFeuille();
      load();
    } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); }
  };

  // ---- Duplication (inspecteur) : retour a la liste filtree sur les nouveaux materiels ----
  const apresDuplication = async (ids) => {
    setADupliquer(null); setErr(null);
    await load();   // la liste filtree doit deja contenir les nouveaux materiels
    poussee.current = ""; setSaisie("");
    setParams((prev) => {
      const p = new URLSearchParams(prev);
      ["q", "statut", "type", "typesauf", "retour", "entite", "page"].forEach((k) => p.delete(k));
      p.set("nouveaux", adresseNouveaux(ids));
      return p;
    }, { replace: true });
    setMsg(tn("materiel.dupliquer.succes", ids.length));
    requestAnimationFrame(() => titreListe.current?.focus());
  };

  // ---- Suppression d'un materiel (inspecteur) ----
  const supprimer = async (a) => {
    setErr(null); setMsg(null);
    const ok = await demanderSuppression({
      quoi: "ce matériel",
      elements: [{ cle: a.id, libelle: `${a.type || "Matériel"} ${nomMateriel(a)}`, detail: identifiantMateriel(a) }],
      consequence: "Cette suppression est définitive. Un matériel déjà remis n'est jamais supprimé : passez-le au statut Réformé.",
    });
    if (!ok) return;
    try {
      await api.del(`/assets/${a.id}`);
      setMsg("Matériel supprimé.");
      setDetailId(null);
      await load();
      // La ligne supprimee a disparu avec le focus qu'on lui rendait : le titre de la liste le reprend.
      requestAnimationFrame(() => { if (document.activeElement === document.body) titreListe.current?.focus(); });
    } catch (ex) { setErr(errorText(ex)); }
  };

  // ---- Selection multiple (informatique) : portee sur toute la liste filtree, pas seulement la page affichee ----
  // La suppression et la mise au rebut passent toujours par un apercu (simulation) affiche dans la fenetre de confirmation.
  const [sel, setSel] = useState(() => new Set());
  // Le declencheur reste actif pendant le traitement : desactive, il perdrait le focus que la boite de confirmation
  // lui rend a sa fermeture (RGAA 12.8). La reference bloque le double declenchement.
  const lotEnCours = useRef(false);
  const basculer = (a) => setSel((cur) => { const n = new Set(cur); if (n.has(a.id)) n.delete(a.id); else n.add(a.id); return n; });
  const cocher = (liste, valeur) => setSel((cur) => { const n = new Set(cur); liste.forEach((a) => (valeur ? n.add(a.id) : n.delete(a.id))); return n; });
  const lancerLot = async (action) => {
    if (lotEnCours.current) return;
    lotEnCours.current = true;
    setErr(null); setMsg(null);
    try {
      const apercu = await api.post(ROUTES_LOT[action], { ids: [...sel], simulation: true });
      const ok = action === "reforme" ? apercu.reformes : apercu.supprimes;
      const verbe = action === "reforme" ? "réformer" : "supprimer";
      if (ok.length === 0) {
        setErr(`Aucun matériel à ${verbe} : ${apercu.refuses.map((x) => `${x.identifiant || `n° ${x.id}`} (${x.raison})`).slice(0, 5).join(" ; ")}`);
        return;
      }
      const valide = await confirm({
        title: `${action === "reforme" ? "Réformer" : "Supprimer"} ${compter(ok.length, "matériel")} ?`,
        message: action === "reforme"
          ? "Le matériel passe au statut Réformé et sort des prévisions et des rappels ; son historique de remise est conservé. Un matériel actuellement remis est refusé."
          : "Cette suppression est définitive. Un matériel déjà remis n'est jamais supprimé : passez-le au statut Réformé.",
        details: <ApercuLot apercu={apercu} />,
        confirmLabel: `Confirmer : ${verbe} ${compter(ok.length, "matériel")}`,
        danger: true,
        requireText: action === "suppression" ? "SUPPRIMER" : undefined,  // suppression de masse : mot a taper (charte)
      });
      if (!valide) return;
      const r = await api.post(ROUTES_LOT[action], { ids: [...sel], simulation: false });
      const n = (action === "reforme" ? r.reformes : r.supprimes).length;
      setMsg(`${compter(n, "matériel")} ${pluriel(n, action === "reforme" ? "réformé" : "supprimé")}${r.refuses.length ? `, ${compter(r.refuses.length, "refusé")}` : ""}.`);
      setSel(new Set()); await load();
      requestAnimationFrame(() => { if (document.activeElement === document.body) titreListe.current?.focus(); });
    } catch (ex) { setErr(errorText(ex)); } finally { lotEnCours.current = false; }
  };

  // ---- Recherche et filtres ----
  // La saisie reste dans un etat local (sinon la valeur du champ suit l'adresse avec du retard et perd des lettres)
  // et gagne l'adresse apres 250 ms ; l'adresse ne reecrase la saisie que si elle change de l'exterieur.
  const [saisie, setSaisie] = useState(q);
  const poussee = useRef(q);
  useEffect(() => {
    if (q !== poussee.current) { poussee.current = q; setSaisie(q); }
  }, [q]);
  useEffect(() => {
    if (saisie === poussee.current) return undefined;
    const t = setTimeout(() => { poussee.current = saisie; setParam("q", saisie); }, 250);
    return () => clearTimeout(t);
  }, [saisie]);

  const retirer = (cle) => {
    if (cle === "q") { poussee.current = ""; setSaisie(""); }
    if (cle === "type") setParam("typesauf", "");
    setParam(cle, "");
  };
  const effacerFiltres = () => {
    poussee.current = ""; setSaisie("");
    setParams((prev) => {
      const p = new URLSearchParams(prev);
      ["q", "statut", "type", "typesauf", "retour", "entite", "nouveaux", "page"].forEach((k) => p.delete(k));
      return p;
    }, { replace: true });
  };
  const copierLien = () => navigator.clipboard?.writeText(window.location.href)
    .then(() => notify.ok("Lien copié."))
    .catch(() => notify.err("Copie impossible : copiez l'adresse dans la barre du navigateur."));

  const typesDispos = useMemo(
    () => [...new Set((items || []).map((a) => a.type).filter(Boolean))].sort((a, b) => a.localeCompare(b, localeActive())),
    [items]);
  const visibles = useMemo(() => {
    const termes = fold(saisie).split(/\s+/).filter(Boolean);
    return (items || []).filter((a) => {
      if (filtre && a.statut !== filtre) return false;
      if (filtreType && (a.type === filtreType) === filtreTypeSauf) return false;
      if (filtreEntite && String(a.entite_id ?? "") !== filtreEntite) return false;
      if (filtreRetour && !retours[a.id]) return false;
      if (nouveaux.size && !nouveaux.has(a.id)) return false;
      if (!termes.length) return true;
      const meule = fold([a.identifiant_interne, a.type, a.marque, a.modele, a.numero_serie, a.notes].filter(Boolean).join(" "));
      return termes.every((t) => meule.includes(t));
    });
  }, [items, saisie, filtre, filtreType, filtreTypeSauf, filtreEntite, filtreRetour, nouveaux, retours]);
  // Tri puis decoupage en pages : seules les lignes de la page affichee sont rendues (la recherche et les filtres,
  // eux, portent sur toute la liste). Le tri par defaut montre les derniers ajoutes en premier.
  const triees = useMemo(() => (tri ? trier(visibles, tri, sens) : trier(visibles, "id", "desc")), [visibles, tri, sens]);
  const pag = useMemo(() => paginer(triees, page, taille), [triees, page, taille]);
  const selNb = sel.size;
  const filtreToute = triees.length > 0 && triees.every((a) => sel.has(a.id));
  const chips = [
    saisie.trim() && { cle: "q", texte: `Recherche : ${saisie.trim()}` },
    filtre && { cle: "statut", texte: `Statut : ${libelleStatut(filtre)}` },
    filtreType && { cle: "type", texte: `Type : ${filtreTypeSauf ? "tous sauf " : ""}${filtreType}` },
    filtreRetour && { cle: "retour", texte: "Retours en stock" },
    nouveaux.size > 0 && { cle: "nouveaux", texte: t("materiel.dupliquer.filtre", { n: nouveaux.size }) },
    filtreEntite && { cle: "entite", texte: `Entité : ${entites.find((e) => String(e.id) === filtreEntite)?.nom || filtreEntite}` },
  ].filter(Boolean);

  // Lien profond ?asset=ID : ouvre l'inspecteur et affiche la page qui contient le materiel (pagination).
  const cibleTraitee = useRef(false);
  const adefiler = useRef(null);
  useEffect(() => {
    if (!idCible || !items || cibleTraitee.current) return;
    cibleTraitee.current = true;
    const a = items.find((x) => x.id === idCible);
    if (!a) { setErr("Ce matériel n'existe pas ou n'est pas dans votre périmètre."); return; }
    const rang = triees.findIndex((x) => x.id === a.id);
    if (rang >= 0) setParam("page", String(Math.floor(rang / taille) + 1));
    adefiler.current = a.id;
    setDetailId(a.id);
  }, [idCible, items]);
  useEffect(() => {
    if (adefiler.current === null) return;
    const ligne = document.getElementById(`actif-${adefiler.current}`);
    if (!ligne) return;
    adefiler.current = null;
    requestAnimationFrame(() => ligne.scrollIntoView({ block: "center" }));
  }, [pag.page, items]);

  const colonnes = [
    { cle: "identifiant_interne", titre: "Id interne", triable: true, rendu: (a) => (a.identifiant_interne ? <span className="k-id">{a.identifiant_interne}</span> : "-") },
    { cle: "type", titre: "Type", triable: true, rendu: (a) => a.type || "-" },
    { cle: "marque", titre: "Marque", triable: true, rendu: (a) => a.marque || "-" },
    { cle: "modele", titre: "Modèle", triable: true, rendu: (a) => a.modele || "-" },
    { cle: "numero_serie", titre: "N° de série", triable: true, rendu: (a) => (a.numero_serie ? <span className="k-id">{a.numero_serie}</span> : "-") },
    {
      cle: "statut", titre: "Statut", triable: true, rendu: (a) => (
        <span className="k-badges">
          <BadgeStatut domaine="materiel" code={a.statut} />
          {retours[a.id] && <BadgeStatut>{mentionRetour(retours[a.id])}</BadgeStatut>}
        </span>
      ),
    },
  ];

  return (
    <div>
      <div className="k-entete-page">
        <h1>Matériel</h1>
        <div className="k-rangee">
          {user.role === "informatique" && <Link to="/import" className="k-btn k-btn-secondaire">Importer un fichier</Link>}
          {writable && <Bouton variante="principal" onClick={ouvrirAjout}>Ajouter du matériel…</Bouton>}
        </div>
      </div>
      <Feedback err={err} msg={msg} />

      <section className="card" aria-label="Recherche et filtres">
        <div className="k-filtres">
          <Champ libelle="Rechercher" type="search" value={saisie} onChange={(e) => setSaisie(e.target.value)}
                 placeholder="N° de série, marque, modèle, id interne" className="k-filtre-large" />
          <Champ libelle="Statut" element="select" value={filtre} onChange={(e) => setParam("statut", e.target.value)}>
            <option value="">Tous</option>
            {codesStatut("materiel").map((s) => <option key={s} value={s}>{libelleStatut(s)}</option>)}
          </Champ>
          <div className="k-champ">
            <Champ libelle="Type" element="select" value={filtreType} onChange={(e) => setParam("type", e.target.value)}>
              <option value="">Tous</option>
              {typesDispos.map((t) => <option key={t} value={t}>{t}</option>)}
            </Champ>
            <label className="k-case">
              <input type="checkbox" checked={filtreTypeSauf} disabled={!filtreType}
                     onChange={(e) => setParam("typesauf", e.target.checked ? "1" : "")} />
              Tous sauf ce type
            </label>
          </div>
          <Champ libelle="Filiale / entité" element="select" value={filtreEntite} onChange={(e) => setParam("entite", e.target.value)}>
            <option value="">Toutes</option>
            {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
          </Champ>
          <label className="k-case k-filtre-case">
            <input type="checkbox" checked={filtreRetour} onChange={(e) => setParam("retour", e.target.checked ? "1" : "")} />
            Seulement les retours en stock ({Object.keys(retours).length})
          </label>
        </div>
        {chips.length > 0 && (
          <div className="k-rangee k-puces">
            <span className="muted">Filtres actifs :</span>
            {chips.map((c) => (
              <Bouton key={c.cle} petit aria-label={`Retirer le filtre ${c.texte}`} onClick={() => retirer(c.cle)}>
                {c.texte} <span aria-hidden="true">{"×"}</span>
              </Bouton>
            ))}
            <Bouton variante="discret" onClick={effacerFiltres}>Tout effacer</Bouton>
            <Bouton variante="discret" onClick={copierLien}>Copier le lien</Bouton>
          </div>
        )}
      </section>

      <div className={detail ? "k-avec-panneau" : undefined}>
        <section className="card" aria-labelledby="titre-liste-materiel">
          <div className="k-entete-liste">
            <h2 id="titre-liste-materiel" ref={titreListe} tabIndex={-1}>Liste du matériel</h2>
            {items && (
              <p className="muted" role="status">
                <strong>{compter(visibles.length, "résultat")}</strong>
                {chips.length > 0 && ` sur ${compter(items.length, "matériel")}`}
              </p>
            )}
          </div>
          {writable && items && items.length > 0 && visibles.length > 0 && (
            <div className="k-rangee k-barre-selection">
              <Bouton petit onClick={() => cocher(triees, !filtreToute)}>
                {filtreToute ? `Tout décocher (${triees.length})` : `Tout cocher (${triees.length})`}
              </Bouton>
              {selNb > 0 && <>
                <strong>{compter(selNb, "sélectionné")}</strong>
                <Bouton variante="discret" onClick={() => setSel(new Set())}>Vider la sélection</Bouton>
                <Bouton petit onClick={() => lancerLot("reforme")} disabled={selNb > LOT_MAX}>Réformer la sélection…</Bouton>
                <Bouton petit onClick={() => lancerLot("suppression")} disabled={selNb > LOT_MAX}>Supprimer la sélection…</Bouton>
                {selNb > LOT_MAX && <span className="k-msg-erreur" role="alert">{`! ${LOT_MAX} matériels au plus par action en lot.`}</span>}
              </>}
            </div>
          )}
          {items === null ? <Loading label="Chargement du matériel" />
            : items.length === 0 ? <Empty title="Aucun matériel enregistré" hint={writable ? "Ajoutez un équipement ou importez un fichier." : "Le matériel est saisi par l'informatique."} />
            : visibles.length === 0 ? (
              <Empty title="Aucun matériel ne correspond" hint="Vérifiez l'orthographe ou retirez un filtre.">
                <Bouton onClick={effacerFiltres}>Effacer les filtres</Bouton>
              </Empty>
            ) : (
              <>
                <p className="muted">Entrée ou un clic ouvre le détail d'une ligne.</p>
                {/* Sur petit ecran, les en-tetes de colonnes sont masques : le tri se choisit ici. */}
                <div className="k-tri-mobile">
                  <Champ libelle="Trier par" element="select" value={tri} onChange={(e) => choisirTri(e.target.value)}>
                    <option value="">Derniers ajoutés</option>
                    {COLONNES.map(([cle, libelle]) => <option key={cle} value={cle}>{libelle}</option>)}
                  </Champ>
                  {tri && (
                    <Bouton onClick={inverserSens} aria-label={sens === "asc" ? "Tri croissant, cliquer pour inverser" : "Tri décroissant, cliquer pour inverser"}>
                      <span aria-hidden="true">{sens === "asc" ? "▲ " : "▼ "}</span>{sens === "asc" ? "Croissant" : "Décroissant"}
                    </Bouton>
                  )}
                </div>
                <Tableau legende="Matériel, page affichée" legendeMasquee colonnes={colonnes} lignes={pag.tranche} empilable
                         tri={{ tri, sens, onTri: changerTri }} onOuvrir={(a) => setDetailId(a.id)}
                         onModifier={writable ? ouvrirModification : undefined} onActualiser={load}
                         ligneActive={detailId ?? undefined} idLigne={(a) => `actif-${a.id}`}
                         selection={writable ? { choisis: sel, basculer, cocherTout: (v) => cocher(pag.tranche, v), libelle: identifiantMateriel } : undefined} />
                <Pagination pag={pag} taille={taille} objet="matériel" onTaille={changerTaille} onPage={changerPage} />
              </>
            )}
        </section>
        {detail && (
          <Inspecteur key={detail.id} a={detail} retour={retours[detail.id]} entite={nomEntite(detail.entite_id)} writable={writable}
                      onFermer={() => setDetailId(null)} onModifier={ouvrirModification} onDupliquer={setADupliquer} onSupprimer={supprimer} />
        )}
      </div>

      {writable && <DupliquerMateriel modele={aDupliquer} onFermer={() => setADupliquer(null)} onCrees={apresDuplication} />}
      {writable && (
        <Feuille ouverte={feuilleOuverte} onFermer={fermerFeuille}
                 titre={editing ? `Modifier ${editing.type || "le matériel"} ${identifiantMateriel(editing)}` : "Ajouter du matériel"}>
          <FormulaireMateriel form={form} setForm={setForm} set={set} types={types} entites={entites} editing={editing}
                              erreur={errFeuille} onSubmit={enregistrer} onAnnuler={fermerFeuille} />
        </Feuille>
      )}
    </div>
  );
}

// Inspecteur d'un materiel : toutes ses informations et ses actions, a cote de la liste.
function Inspecteur({ a, retour, entite, writable, onFermer, onModifier, onDupliquer, onSupprimer }) {
  return (
    <PanneauDetail titre={nomMateriel(a)} onFermer={onFermer}
                   pied={writable && a.statut !== "non_restitue" ? <Bouton variante="danger-discret" onClick={() => onSupprimer(a)}>Supprimer…</Bouton> : null}>
      <div className="k-badges">
        <BadgeStatut domaine="materiel" code={a.statut} />
        {retour && <BadgeStatut>{mentionRetour(retour)}</BadgeStatut>}
      </div>
      <dl className="k-liste-def">
        <dt>Type</dt><dd>{a.type || "-"}</dd>
        <dt>Id interne</dt><dd className="k-id">{a.identifiant_interne || "-"}</dd>
        <dt>N° de série</dt><dd className="k-id">{a.numero_serie || "-"}</dd>
        {writable && a.id_externe && <><dt>Id externe</dt><dd className="k-id">{a.id_externe}</dd></>}
        <dt>Filiale / entité</dt><dd>{entite}</dd>
        <dt>Date d'achat</dt><dd className="chiffres">{formaterDate(a.date_achat)}</dd>
        <dt>Fin de garantie</dt><dd className="chiffres">{formaterDate(a.fin_garantie)}</dd>
        <dt>Renouvellement</dt><dd className="chiffres">{formaterDate(a.echeance_renouvellement)}</dd>
        {/* Notes libres (peuvent citer une personne) : montrees aux seuls comptes qui gerent le materiel (minimisation). */}
        {writable && a.notes && <><dt>Notes</dt><dd>{a.notes}</dd></>}
      </dl>
      {statutFige(a.statut) && (
        <p className="muted">
          {a.statut === "non_restitue"
            ? "Ce matériel est déclaré non restitué : son statut est figé."
            : "Ce matériel est affecté : il se libère par la restitution du salarié (page Sorties)."}
        </p>
      )}
      {writable && (
        <div className="k-rangee">
          <Bouton onClick={() => onModifier(a)}>Modifier…</Bouton>
          <Bouton variante="principal" onClick={() => onDupliquer(a)}>{t("materiel.dupliquer.bouton")}</Bouton>
          {a.statut === "affecte" && <Link to={`/renouveler?asset=${a.id}`} className="k-btn k-btn-secondaire">Renouveler</Link>}
        </div>
      )}
    </PanneauDetail>
  );
}

// Formulaire de la feuille : le type d'abord (premier champ, focus a l'ouverture), puis les identifiants.
function FormulaireMateriel({ form, setForm, set, types, entites, editing, erreur, onSubmit, onAnnuler }) {
  const fige = editing && statutFige(editing.statut);
  const aideStatut = !fige ? undefined
    : editing.statut === "non_restitue" ? "Déclaré non restitué : statut figé." : "Affecté : se libère par la restitution (page Sorties).";
  return (
    <form className="k-formulaire k-grille-form" onSubmit={onSubmit} aria-describedby="materiel-obligatoire">
      <p className="k-aide k-pleine" id="materiel-obligatoire">Obligatoire : le type, et le numéro de série ou l'id interne.</p>
      <div className="k-champ">
        <label className="k-libelle" htmlFor="materiel-type">Type</label>
        <Autocomplete className="k-saisie" id="materiel-type" required value={form.type} items={types} placeholder="PC portable, Smartphone..." nouveau="Nouveau type"
                      onChange={(v) => setForm({ ...form, type: v })} />
      </div>
      <Champ libelle="Id interne" id="materiel-id-interne" value={form.identifiant_interne} onChange={set("identifiant_interne")} />
      <Champ libelle="N° de série" id="materiel-serie" value={form.numero_serie} onChange={set("numero_serie")} />
      <div className="k-champ">
        <label className="k-libelle" htmlFor="materiel-marque">Marque</label>
        <Autocomplete className="k-saisie" id="materiel-marque" value={form.marque} nouveau="Nouvelle marque"
                      fetcher={(t) => api.get(`/assets/catalogue/marques?detail=true&q=${encodeURIComponent(t)}`)}
                      onChange={(v) => setForm({ ...form, marque: v })} />
      </div>
      <div className="k-champ">
        <label className="k-libelle" htmlFor="materiel-modele">Modèle</label>
        <Autocomplete className="k-saisie" id="materiel-modele" value={form.modele} nouveau="Nouveau modèle"
                      placeholder={form.marque ? "Modèles de cette marque" : "Choisissez d'abord la marque"}
                      fetcher={(t) => api.get(`/assets/catalogue/modeles?detail=true&marque=${encodeURIComponent(form.marque || "")}&type=${encodeURIComponent(form.type || "")}&q=${encodeURIComponent(t)}`)}
                      onChange={(v) => setForm({ ...form, modele: v })} />
      </div>
      <Champ libelle="Statut" element="select" value={form.statut} disabled={fige} onChange={set("statut")} aide={aideStatut}>
        {choixStatutMateriel(editing ? editing.statut : null).map(([c, l]) => <option key={c} value={c}>{l}</option>)}
      </Champ>
      <Champ libelle="Date d'achat" type="date" value={form.date_achat} onChange={set("date_achat")} />
      <Champ libelle="Fin de garantie" type="date" value={form.fin_garantie} onChange={set("fin_garantie")} />
      <Champ libelle="Échéance de renouvellement" type="date" value={form.echeance_renouvellement} onChange={set("echeance_renouvellement")} />
      <Champ libelle="Filiale / entité" element="select" value={form.entite_id} onChange={set("entite_id")}>
        <option value="">-</option>
        {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
      </Champ>
      <Champ libelle="Notes" className="k-pleine" value={form.notes} onChange={set("notes")} />
      {erreur && <p className="k-msg-erreur k-pleine" role="alert">{`! ${erreur}`}</p>}
      <div className="k-rangee fin k-pleine">
        <Bouton onClick={onAnnuler}>Annuler</Bouton>
        <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée">{editing ? "Enregistrer" : "Ajouter"}</Bouton>
      </div>
    </form>
  );
}

// Contenu de la fenetre de confirmation d'une action en lot : refus motives et liste de ce qui sera touche.
function ApercuLot({ apercu }) {
  return (
    <>
      {apercu.refuses.length > 0 && (
        <div>
          <strong>{compter(apercu.refuses.length, "refusé")} :</strong>
          <ul>{apercu.refuses.map((r) => <li key={r.id}>{r.identifiant ? <><span className="k-id">{r.identifiant}</span> (n° {r.id})</> : `n° ${r.id}`} : {r.raison}</li>)}</ul>
        </div>
      )}
      {apercu.apercu.length > 0 && (
        <div className="k-defile apercu-lot" tabIndex={0} role="region" aria-label="Matériel concerné">
          <table className="k-tableau">
            <caption className="visually-hidden">Matériel concerné</caption>
            <thead><tr><th scope="col">Id interne</th><th scope="col">Type</th><th scope="col">Marque</th><th scope="col">Modèle</th><th scope="col">N° de série</th></tr></thead>
            <tbody>{apercu.apercu.map((a) => (
              <tr key={a.id}><td className="k-id">{a.identifiant || "-"}</td><td>{a.type || "-"}</td><td>{a.marque || "-"}</td><td>{a.modele || "-"}</td><td className="k-id">{a.numero_serie || "-"}</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </>
  );
}
