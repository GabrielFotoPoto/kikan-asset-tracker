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
import VuParEdr from "../components/VuParEdr.jsx";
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
import { formaterDate } from "../format.js";
import { localeActive, t, tn } from "../i18n.js";
import { messageMateriel } from "../materiel.js";
import { choixStatutMateriel, identifiantMateriel, mentionRetour, nomMateriel, statutFige } from "../parc.js";
import { codesStatut, statut } from "../statuts.js";
import { fold, paginer, trier } from "../tableau.js";
import { useTableau } from "../useTableau.js";
import { useRepriseFocusListe } from "../useRepriseFocusListe.js";

const DATES = ["date_achat", "fin_garantie", "echeance_renouvellement"];
const TEXTES = ["identifiant_interne", "type", "marque", "modele", "numero_serie", "notes"];
// Colonnes triables, dans l'ordre du tableau. Sans tri choisi : les derniers ajoutes d'abord (id decroissant).
const COLONNES = [
  ["identifiant_interne", "materiel.col.id_interne"], ["type", "materiel.col.type"], ["marque", "materiel.col.marque"],
  ["modele", "materiel.col.modele"], ["numero_serie", "materiel.col.numero_serie"], ["statut", "materiel.col.statut"],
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
  const rechargerListe = useRepriseFocusListe(titreListe, load);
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
      setMsg(editing ? t("materiel.liste.modifie") : t("materiel.liste.ajoute"));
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
      quoi: t("materiel.suppression.quoi"),
      elements: [{ cle: a.id, libelle: `${a.type || t("materiel.defaut")} ${nomMateriel(a)}`, detail: identifiantMateriel(a) }],
      consequence: t("materiel.suppression.consequence"),
    });
    if (!ok) return;
    try {
      await api.del(`/assets/${a.id}`);
      setMsg(t("materiel.liste.supprime"));
      setDetailId(null);
      await rechargerListe();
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
      if (ok.length === 0) {
        const refuses = apercu.refuses.map((x) => `${x.identifiant || t("materiel.numero_id", { id: x.id })} (${x.raison})`).slice(0, 5).join(" ; ");
        setErr(t(action === "reforme" ? "materiel.lot.aucun_reformer" : "materiel.lot.aucun_supprimer", { refuses }));
        return;
      }
      const nb = tn("materiel.nb.materiel", ok.length);
      const valide = await confirm({
        title: t(action === "reforme" ? "materiel.lot.titre_reformer" : "materiel.lot.titre_supprimer", { nb }),
        message: t(action === "reforme" ? "materiel.lot.msg_reformer" : "materiel.lot.msg_supprimer"),
        details: <ApercuLot apercu={apercu} />,
        confirmLabel: t(action === "reforme" ? "materiel.lot.confirmer_reformer" : "materiel.lot.confirmer_supprimer", { nb }),
        danger: true,
        requireText: action === "suppression" ? t("materiel.lot.mot_suppression") : undefined,  // suppression de masse : mot a taper (charte)
      });
      if (!valide) return;
      const r = await api.post(ROUTES_LOT[action], { ids: [...sel], simulation: false });
      const n = (action === "reforme" ? r.reformes : r.supprimes).length;
      const refuses = r.refuses.length ? t("materiel.lot.resultat_refuses", { nb: tn("materiel.nb.refuse", r.refuses.length) }) : "";
      setMsg(tn(action === "reforme" ? "materiel.lot.resultat_reforme" : "materiel.lot.resultat_supprime", n, { refuses }));
      setSel(new Set()); await rechargerListe();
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
    const timer = setTimeout(() => { poussee.current = saisie; setParam("q", saisie); }, 250);
    return () => clearTimeout(timer);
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
    .then(() => notify.ok(t("materiel.liste.lien_copie")))
    .catch(() => notify.err(t("materiel.liste.lien_impossible")));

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
      return termes.every((terme) => meule.includes(terme));
    });
  }, [items, saisie, filtre, filtreType, filtreTypeSauf, filtreEntite, filtreRetour, nouveaux, retours]);
  // Tri puis decoupage en pages : seules les lignes de la page affichee sont rendues (la recherche et les filtres,
  // eux, portent sur toute la liste). Le tri par defaut montre les derniers ajoutes en premier.
  const triees = useMemo(() => (tri ? trier(visibles, tri, sens) : trier(visibles, "id", "desc")), [visibles, tri, sens]);
  const pag = useMemo(() => paginer(triees, page, taille), [triees, page, taille]);
  const selNb = sel.size;
  const filtreToute = triees.length > 0 && triees.every((a) => sel.has(a.id));
  const chips = [
    saisie.trim() && { cle: "q", texte: t("materiel.liste.puce_recherche", { q: saisie.trim() }) },
    filtre && { cle: "statut", texte: t("materiel.liste.puce_statut", { statut: libelleStatut(filtre) }) },
    filtreType && { cle: "type", texte: t(filtreTypeSauf ? "materiel.liste.puce_type_sauf" : "materiel.liste.puce_type", { type: filtreType }) },
    filtreRetour && { cle: "retour", texte: t("materiel.liste.puce_retours") },
    nouveaux.size > 0 && { cle: "nouveaux", texte: t("materiel.dupliquer.filtre", { n: nouveaux.size }) },
    filtreEntite && { cle: "entite", texte: t("materiel.liste.puce_entite", { entite: entites.find((e) => String(e.id) === filtreEntite)?.nom || filtreEntite }) },
  ].filter(Boolean);

  // Lien profond ?asset=ID : ouvre l'inspecteur et affiche la page qui contient le materiel (pagination).
  const cibleTraitee = useRef(false);
  const adefiler = useRef(null);
  useEffect(() => {
    if (!idCible || !items || cibleTraitee.current) return;
    cibleTraitee.current = true;
    const a = items.find((x) => x.id === idCible);
    if (!a) { setErr(t("materiel.liste.introuvable")); return; }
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
    { cle: "identifiant_interne", titre: t("materiel.col.id_interne"), triable: true, rendu: (a) => (a.identifiant_interne ? <span className="k-id">{a.identifiant_interne}</span> : "-") },
    { cle: "type", titre: t("materiel.col.type"), triable: true, rendu: (a) => a.type || "-" },
    { cle: "marque", titre: t("materiel.col.marque"), triable: true, rendu: (a) => a.marque || "-" },
    { cle: "modele", titre: t("materiel.col.modele"), triable: true, rendu: (a) => a.modele || "-" },
    { cle: "numero_serie", titre: t("materiel.col.numero_serie"), triable: true, rendu: (a) => (a.numero_serie ? <span className="k-id">{a.numero_serie}</span> : "-") },
    {
      cle: "statut", titre: t("materiel.col.statut"), triable: true, rendu: (a) => (
        <span className="k-badges">
          <BadgeStatut domaine="materiel" code={a.statut} />
          {retours[a.id] && <BadgeStatut>{mentionRetour(retours[a.id])}</BadgeStatut>}
          {a.preparation_active && (
            <BadgeStatut ton="info" title={a.preparation_active.salarie ? `${a.preparation_active.salarie} (#${a.preparation_active.preparation_id})` : undefined}>
              {a.preparation_active.type === "restitution" ? t("materiel.liste.prepare_restitution") : t("materiel.liste.prepare_echange")}
            </BadgeStatut>
          )}
        </span>
      ),
    },
  ];

  return (
    <div>
      <div className="k-entete-page">
        <h1>{t("materiel.liste.titre")}</h1>
        <div className="k-rangee">
          {user.role === "informatique" && <Link to="/import" className="k-btn k-btn-secondaire">{t("materiel.liste.importer")}</Link>}
          {writable && <Bouton variante="principal" onClick={ouvrirAjout}>{t("materiel.liste.ajouter_btn")}</Bouton>}
        </div>
      </div>
      <Feedback err={err} msg={msg} />

      <section className="card" aria-label={t("materiel.liste.filtres_aria")}>
        <div className="k-filtres">
          <Champ libelle={t("materiel.liste.rechercher")} type="search" value={saisie} onChange={(e) => setSaisie(e.target.value)}
                 placeholder={t("materiel.liste.rechercher_placeholder")} className="k-filtre-large" />
          <Champ libelle={t("materiel.liste.statut")} element="select" value={filtre} onChange={(e) => setParam("statut", e.target.value)}>
            <option value="">{t("materiel.liste.tous")}</option>
            {codesStatut("materiel").map((s) => <option key={s} value={s}>{libelleStatut(s)}</option>)}
          </Champ>
          <div className="k-champ">
            <Champ libelle={t("materiel.liste.type")} element="select" value={filtreType} onChange={(e) => setParam("type", e.target.value)}>
              <option value="">{t("materiel.liste.tous")}</option>
              {typesDispos.map((typeOpt) => <option key={typeOpt} value={typeOpt}>{typeOpt}</option>)}
            </Champ>
            <label className="k-case">
              <input type="checkbox" checked={filtreTypeSauf} disabled={!filtreType}
                     onChange={(e) => setParam("typesauf", e.target.checked ? "1" : "")} />
              {t("materiel.liste.tous_sauf_type")}
            </label>
          </div>
          <Champ libelle={t("materiel.liste.entite")} element="select" value={filtreEntite} onChange={(e) => setParam("entite", e.target.value)}>
            <option value="">{t("materiel.liste.toutes")}</option>
            {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
          </Champ>
          <label className="k-case k-filtre-case">
            <input type="checkbox" checked={filtreRetour} onChange={(e) => setParam("retour", e.target.checked ? "1" : "")} />
            {t("materiel.liste.retours_stock_filtre", { n: Object.keys(retours).length })}
          </label>
        </div>
        {chips.length > 0 && (
          <div className="k-rangee k-puces">
            <span className="muted">{t("materiel.liste.filtres_actifs")}</span>
            {chips.map((c) => (
              <Bouton key={c.cle} petit aria-label={t("materiel.liste.retirer_filtre", { texte: c.texte })} onClick={() => retirer(c.cle)}>
                {c.texte} <span aria-hidden="true">{"×"}</span>
              </Bouton>
            ))}
            <Bouton variante="discret" onClick={effacerFiltres}>{t("materiel.liste.tout_effacer")}</Bouton>
            <Bouton variante="discret" onClick={copierLien}>{t("materiel.liste.copier_lien")}</Bouton>
          </div>
        )}
      </section>

      <div className={detail ? "k-avec-panneau" : undefined}>
        <section className="card" aria-labelledby="titre-liste-materiel">
          <div className="k-entete-liste">
            <h2 id="titre-liste-materiel" ref={titreListe} tabIndex={-1}>{t("materiel.liste.section_titre")}</h2>
            {items && (
              <p className="muted" role="status">
                <strong>{tn("materiel.nb.resultat", visibles.length)}</strong>
                {chips.length > 0 && t("materiel.liste.sur_total", { total: tn("materiel.nb.materiel", items.length) })}
              </p>
            )}
          </div>
          {writable && items && items.length > 0 && visibles.length > 0 && (
            <div className="k-rangee k-barre-selection">
              <Bouton petit onClick={() => cocher(triees, !filtreToute)}>
                {filtreToute ? t("materiel.liste.tout_decocher", { n: triees.length }) : t("materiel.liste.tout_cocher", { n: triees.length })}
              </Bouton>
              {selNb > 0 && <>
                <strong>{tn("materiel.nb.selectionne", selNb)}</strong>
                <Bouton variante="discret" onClick={() => setSel(new Set())}>{t("materiel.liste.vider_selection")}</Bouton>
                <Bouton petit onClick={() => lancerLot("reforme")} disabled={selNb > LOT_MAX}>{t("materiel.liste.reformer_selection")}</Bouton>
                <Bouton petit onClick={() => lancerLot("suppression")} disabled={selNb > LOT_MAX}>{t("materiel.liste.supprimer_selection")}</Bouton>
                {selNb > LOT_MAX && <span className="k-msg-erreur" role="alert">{t("materiel.liste.limite_lot", { max: LOT_MAX })}</span>}
              </>}
            </div>
          )}
          {items === null ? <Loading label={t("materiel.liste.chargement")} />
            : items.length === 0 ? <Empty title={t("materiel.liste.vide_titre")} hint={writable ? t("materiel.liste.vide_aide_ecriture") : t("materiel.liste.vide_aide_lecture")} />
            : visibles.length === 0 ? (
              <Empty title={t("materiel.liste.aucun_correspond_titre")} hint={t("materiel.liste.aucun_correspond_aide")}>
                <Bouton onClick={effacerFiltres}>{t("materiel.liste.effacer_filtres")}</Bouton>
              </Empty>
            ) : (
              <>
                <p className="muted">{t("materiel.liste.aide_ouvrir")}</p>
                {/* Sur petit ecran, les en-tetes de colonnes sont masques : le tri se choisit ici. */}
                <div className="k-tri-mobile">
                  <Champ libelle={t("materiel.tri.libelle")} element="select" value={tri} onChange={(e) => choisirTri(e.target.value)}>
                    <option value="">{t("materiel.liste.tri_defaut")}</option>
                    {COLONNES.map(([cle, cleLibelle]) => <option key={cle} value={cle}>{t(cleLibelle)}</option>)}
                  </Champ>
                  {tri && (
                    <Bouton onClick={inverserSens} aria-label={sens === "asc" ? t("materiel.tri.croissant_aria") : t("materiel.tri.decroissant_aria")}>
                      <span aria-hidden="true">{sens === "asc" ? "▲ " : "▼ "}</span>{sens === "asc" ? t("materiel.tri.croissant") : t("materiel.tri.decroissant")}
                    </Bouton>
                  )}
                </div>
                <Tableau legende={t("materiel.liste.tableau_legende")} legendeMasquee colonnes={colonnes} lignes={pag.tranche} empilable
                         tri={{ tri, sens, onTri: changerTri }} onOuvrir={(a) => setDetailId(a.id)}
                         onModifier={writable ? ouvrirModification : undefined} onActualiser={load}
                         ligneActive={detailId ?? undefined} idLigne={(a) => `actif-${a.id}`}
                         selection={writable ? { choisis: sel, basculer, cocherTout: (v) => cocher(pag.tranche, v), libelle: identifiantMateriel } : undefined} />
                <Pagination pag={pag} taille={taille} objet={t("materiel.pagination.materiel.one")}
                            objetPluriel={t("materiel.pagination.materiel.other")} onTaille={changerTaille} onPage={changerPage} />
              </>
            )}
        </section>
        {detail && (
          <Inspecteur key={detail.id} a={detail} retour={retours[detail.id]} entite={nomEntite(detail.entite_id)} writable={writable}
                      estInformatique={user?.role === "informatique"}
                      onFermer={() => setDetailId(null)} onModifier={ouvrirModification} onDupliquer={setADupliquer} onSupprimer={supprimer} />
        )}
      </div>

      {writable && <DupliquerMateriel modele={aDupliquer} onFermer={() => setADupliquer(null)} onCrees={apresDuplication} />}
      {writable && (
        <Feuille ouverte={feuilleOuverte} onFermer={fermerFeuille}
                 titre={editing
                   ? t("materiel.form.titre_modifier", { type: editing.type || t("materiel.form.titre_modifier_type_defaut"), identifiant: identifiantMateriel(editing) })
                   : t("materiel.form.titre_ajouter")}>
          <FormulaireMateriel form={form} setForm={setForm} set={set} types={types} entites={entites} editing={editing}
                              erreur={errFeuille} onSubmit={enregistrer} onAnnuler={fermerFeuille} />
        </Feuille>
      )}
    </div>
  );
}

// Inspecteur d'un materiel : toutes ses informations et ses actions, a cote de la liste.
function Inspecteur({ a, retour, entite, writable, estInformatique, onFermer, onModifier, onDupliquer, onSupprimer }) {
  return (
    <PanneauDetail titre={nomMateriel(a)} onFermer={onFermer}
                   pied={writable && a.statut !== "non_restitue" ? <Bouton variante="danger-discret" onClick={() => onSupprimer(a)}>{t("materiel.inspecteur.supprimer")}</Bouton> : null}>
      <div className="k-badges">
        <BadgeStatut domaine="materiel" code={a.statut} />
        {retour && <BadgeStatut>{mentionRetour(retour)}</BadgeStatut>}
        {a.preparation_active && (
          <BadgeStatut ton="info">
            {a.preparation_active.type === "restitution" ? t("materiel.liste.prepare_restitution") : t("materiel.liste.prepare_echange")}
            {a.preparation_active.salarie ? ` (${a.preparation_active.salarie}, #${a.preparation_active.preparation_id})` : ""}
          </BadgeStatut>
        )}
      </div>
      <dl className="k-liste-def">
        <dt>{t("materiel.col.type")}</dt><dd>{a.type || "-"}</dd>
        <dt>{t("materiel.col.id_interne")}</dt><dd className="k-id">{a.identifiant_interne || "-"}</dd>
        <dt>{t("materiel.col.numero_serie")}</dt><dd className="k-id">{a.numero_serie || "-"}</dd>
        {writable && a.id_externe && <><dt>{t("materiel.inspecteur.id_externe")}</dt><dd className="k-id">{a.id_externe}</dd></>}
        <dt>{t("materiel.liste.entite")}</dt><dd>{entite}</dd>
        <dt>{t("materiel.inspecteur.date_achat")}</dt><dd className="chiffres">{formaterDate(a.date_achat)}</dd>
        <dt>{t("materiel.inspecteur.fin_garantie")}</dt><dd className="chiffres">{formaterDate(a.fin_garantie)}</dd>
        <dt>{t("materiel.inspecteur.renouvellement")}</dt><dd className="chiffres">{formaterDate(a.echeance_renouvellement)}</dd>
        {/* Notes libres (peuvent citer une personne) : montrees aux seuls comptes qui gerent le materiel (minimisation). */}
        {writable && a.notes && <><dt>{t("materiel.inspecteur.notes")}</dt><dd>{a.notes}</dd></>}
      </dl>
      {statutFige(a.statut) && (
        <p className="muted">
          {a.statut === "non_restitue"
            ? t("materiel.inspecteur.fige_non_restitue")
            : t("materiel.inspecteur.fige_affecte")}
        </p>
      )}
      {writable && (
        <div className="k-rangee">
          <Bouton onClick={() => onModifier(a)}>{t("materiel.inspecteur.modifier")}</Bouton>
          <Bouton variante="principal" onClick={() => onDupliquer(a)}>{t("materiel.dupliquer.bouton")}</Bouton>
          {a.statut === "affecte" && <Link to={`/renouveler?asset=${a.id}`} className="k-btn k-btn-secondaire">{t("materiel.inspecteur.renouveler")}</Link>}
        </div>
      )}
      {estInformatique && <VuParEdr assetId={a.id} />}
    </PanneauDetail>
  );
}

// Formulaire de la feuille : le type d'abord (premier champ, focus a l'ouverture), puis les identifiants.
function FormulaireMateriel({ form, setForm, set, types, entites, editing, erreur, onSubmit, onAnnuler }) {
  const fige = editing && statutFige(editing.statut);
  const aideStatut = !fige ? undefined
    : editing.statut === "non_restitue" ? t("materiel.form.aide_non_restitue") : t("materiel.form.aide_affecte");
  return (
    <form className="k-formulaire k-grille-form" onSubmit={onSubmit} aria-describedby="materiel-obligatoire">
      <p className="k-aide k-pleine" id="materiel-obligatoire">{t("materiel.form.obligatoire")}</p>
      <div className="k-champ">
        <label className="k-libelle" htmlFor="materiel-type">{t("materiel.col.type")}</label>
        <Autocomplete className="k-saisie" id="materiel-type" required value={form.type} items={types} placeholder={t("materiel.form.type_placeholder")} nouveau={t("materiel.form.nouveau_type")}
                      onChange={(v) => setForm({ ...form, type: v })} />
      </div>
      <Champ libelle={t("materiel.col.id_interne")} id="materiel-id-interne" value={form.identifiant_interne} onChange={set("identifiant_interne")} />
      <Champ libelle={t("materiel.col.numero_serie")} id="materiel-serie" value={form.numero_serie} onChange={set("numero_serie")} />
      <div className="k-champ">
        <label className="k-libelle" htmlFor="materiel-marque">{t("materiel.col.marque")}</label>
        <Autocomplete className="k-saisie" id="materiel-marque" value={form.marque} nouveau={t("materiel.form.nouvelle_marque")}
                      fetcher={(q) => api.get(`/assets/catalogue/marques?detail=true&q=${encodeURIComponent(q)}`)}
                      onChange={(v) => setForm({ ...form, marque: v })} />
      </div>
      <div className="k-champ">
        <label className="k-libelle" htmlFor="materiel-modele">{t("materiel.col.modele")}</label>
        <Autocomplete className="k-saisie" id="materiel-modele" value={form.modele} nouveau={t("materiel.form.nouveau_modele")}
                      placeholder={form.marque ? t("materiel.form.modele_placeholder") : t("materiel.form.modele_choisir_marque")}
                      fetcher={(q) => api.get(`/assets/catalogue/modeles?detail=true&marque=${encodeURIComponent(form.marque || "")}&type=${encodeURIComponent(form.type || "")}&q=${encodeURIComponent(q)}`)}
                      onChange={(v) => setForm({ ...form, modele: v })} />
      </div>
      <Champ libelle={t("materiel.col.statut")} element="select" value={form.statut} disabled={fige} onChange={set("statut")} aide={aideStatut}>
        {choixStatutMateriel(editing ? editing.statut : null).map(([c, l]) => <option key={c} value={c}>{l}</option>)}
      </Champ>
      <Champ libelle={t("materiel.inspecteur.date_achat")} type="date" value={form.date_achat} onChange={set("date_achat")} />
      <Champ libelle={t("materiel.inspecteur.fin_garantie")} type="date" value={form.fin_garantie} onChange={set("fin_garantie")} />
      <Champ libelle={t("materiel.form.echeance_renouvellement")} type="date" value={form.echeance_renouvellement} onChange={set("echeance_renouvellement")} />
      <Champ libelle={t("materiel.liste.entite")} element="select" value={form.entite_id} onChange={set("entite_id")}>
        <option value="">-</option>
        {entites.map((e) => <option key={e.id} value={e.id}>{e.nom}</option>)}
      </Champ>
      <Champ libelle={t("materiel.inspecteur.notes")} className="k-pleine" value={form.notes} onChange={set("notes")} />
      {erreur && <p className="k-msg-erreur k-pleine" role="alert">{`! ${erreur}`}</p>}
      <div className="k-rangee fin k-pleine">
        <Bouton onClick={onAnnuler}>{t("materiel.form.annuler")}</Bouton>
        <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée">{editing ? t("materiel.form.enregistrer") : t("materiel.form.ajouter")}</Bouton>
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
          <strong>{t("materiel.lot.refuses_entete", { nb: tn("materiel.nb.refuse", apercu.refuses.length) })}</strong>
          <ul>{apercu.refuses.map((r) => <li key={r.id}>{r.identifiant ? <><span className="k-id">{r.identifiant}</span> ({t("materiel.numero_id", { id: r.id })})</> : t("materiel.numero_id", { id: r.id })} : {r.raison}</li>)}</ul>
        </div>
      )}
      {apercu.apercu.length > 0 && (
        <div className="k-defile apercu-lot" tabIndex={0} role="region" aria-label={t("materiel.lot.apercu_aria")}>
          <table className="k-tableau">
            <caption className="visually-hidden">{t("materiel.lot.apercu_aria")}</caption>
            <thead><tr><th scope="col">{t("materiel.col.id_interne")}</th><th scope="col">{t("materiel.col.type")}</th><th scope="col">{t("materiel.col.marque")}</th><th scope="col">{t("materiel.col.modele")}</th><th scope="col">{t("materiel.col.numero_serie")}</th></tr></thead>
            <tbody>{apercu.apercu.map((a) => (
              <tr key={a.id}><td className="k-id">{a.identifiant || "-"}</td><td>{a.type || "-"}</td><td>{a.marque || "-"}</td><td>{a.modele || "-"}</td><td className="k-id">{a.numero_serie || "-"}</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </>
  );
}
