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

import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { api, downloadFile, errorText, fetchDataUrl } from "../api.js";
import { ICONE_DEFAUT, brandingChanged, iconUrl } from "../branding.js";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { Feedback } from "../components/Notifications.jsx";
import { GroupeReglages, ListeProprietes } from "../components/Reglages.jsx";
import { Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import { useDialogueSuppression } from "../components/charte/DialogueSuppression.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Segmente from "../components/charte/Segmente.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { compter, formaterDate, formaterDateHeure, pluriel } from "../format.js";
import { MOTIF_SOURCE_JETON } from "../motifs.js";
import {
  SECTIONS_PARAMETRAGE, adresseSection, etatJeton, libelleSection, sectionDeAdresse, tonMode, tonUsage,
} from "../parametrage.js";
import { ligneChaine } from "../scellement.js";
import {
  AIDE_ADRESSES, AIDE_ASSISTANT, AIDE_DUREE, AIDE_MODIFICATION, HEBERGEMENTS, adressesDepuisTexte, confirmationReseau, libelleReseau, AIDE_REFERENTIELS, AIDE_SENS_UNIQUE, CONVERSION_SANS_DROIT, DROITS_API, DROITS_PAR_DEFAUT,
  DUREE_MAX_JOURS, LIBELLE_DUREE, MODES, ROLES_DELEGANTS, SOUPLE_INTERDIT, USAGES, bilanConversion, cleMode, confirmationMode, confirmationUsage, creationPossible,
  droitImpossible, droitsUtilisables, formulairePourUsage, libelleDroit, libelleDroits, libelleRoles,
} from "../jetons.js";
import Glpi from "./Glpi.jsx";
import ParametresPostes from "./ParametresPostes.jsx";
import ParametresRevue from "./ParametresRevue.jsx";

// Liste de parametrage (types d'actifs, services) : ajout, renommage, activation, suppression protegee.
function ListEditor({ kind, label, help, setErr, setMsg }) {
  const demanderSuppression = useDialogueSuppression();
  const [items, setItems] = useState([]);
  const [nom, setNom] = useState("");
  const [renomme, setRenomme] = useState(null);   // { item, nom } : element renomme dans la feuille
  const [errFeuille, setErrFeuille] = useState(null);

  const load = () => api.get(`/parametres/${kind}`).then(setItems).catch((e) => setErr(errorText(e)));
  useEffect(() => { load(); }, [kind]);

  const add = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      await api.post(`/parametres/${kind}`, { nom, actif: true });
      setNom("");
      setMsg(`${label} ajouté.`);
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  // Renvoie le message d'erreur, ou null si l'enregistrement a reussi.
  const save = async (item, patch) => {
    setErr(null); setMsg(null);
    try {
      const r = await api.put(`/parametres/${kind}/${item.id}`, { nom: item.nom, actif: item.actif, ...patch });
      if (r.mis_a_jour) setMsg(`Renommé : ${compter(r.mis_a_jour, "fiche")} ${pluriel(r.mis_a_jour, "mise")} à jour.`);
      load();
      return null;
    } catch (ex) { return errorText(ex); }
  };

  const basculerActif = async (item, actif) => {
    const erreur = await save(item, { actif });
    if (erreur) setErr(erreur);
  };

  const renommer = async (e) => {
    e.preventDefault();
    const erreur = await save(renomme.item, { nom: renomme.nom });
    if (erreur) setErrFeuille(erreur); else setRenomme(null);
  };

  const remove = async (item) => {
    setErr(null); setMsg(null);
    if (!(await demanderSuppression({ quoi: `« ${item.nom} »`, elements: [{ cle: item.id, libelle: item.nom }] }))) return;
    try { await api.del(`/parametres/${kind}/${item.id}`); setMsg(`${item.nom} supprimé.`); load(); } catch (ex) { setErr(errorText(ex)); }
  };

  const colonnes = [
    { cle: "nom", titre: "Nom" },
    { cle: "actif", titre: "Actif", rendu: (it) => (
      <input type="checkbox" className="k-coche" aria-label={`Actif : ${it.nom}`} checked={it.actif} onChange={(e) => basculerActif(it, e.target.checked)} />
    ) },
    { cle: "utilise", titre: "Utilisé par", classe: "k-nombre" },
    { cle: "actions", titre: "Actions", classe: "k-actions", rendu: (it) => (
      <div className="k-rangee">
        <Bouton petit aria-label={`Renommer ${it.nom}`} onClick={() => { setErrFeuille(null); setRenomme({ item: it, nom: it.nom }); }}>Renommer…</Bouton>
        <Bouton petit variante="danger-discret" aria-label={`Supprimer ${it.nom}`} onClick={() => remove(it)}>Supprimer…</Bouton>
      </div>
    ) },
  ];

  return (
    <GroupeReglages titre={`Liste des ${label.toLowerCase()}s`} aide={help}>
      <form className="k-ligne-ajout" onSubmit={add}>
        <Champ libelle={`Nouveau ${label.toLowerCase()}`} value={nom} maxLength={100} onChange={(e) => setNom(e.target.value)} required />
        <Bouton type="submit" variante="principal">Ajouter</Bouton>
      </form>
      <Tableau legende={`${label}s`} legendeMasquee colonnes={colonnes} lignes={items} empilable
               vide="Liste vide : elle se remplit aussi toute seule à la saisie et à l'import." />
      <Feuille ouverte={!!renomme} onFermer={() => setRenomme(null)} titre={renomme ? `Renommer « ${renomme.item.nom} »` : ""}>
        {renomme && (
          <form className="k-formulaire" onSubmit={renommer}>
            <Champ libelle="Nouveau nom" value={renomme.nom} maxLength={100} required onChange={(e) => setRenomme({ ...renomme, nom: e.target.value })}
                   aide="Les fiches qui portent ce nom sont mises à jour." />
            {errFeuille && <p className="k-msg-erreur" role="alert">{`! ${errFeuille}`}</p>}
            <div className="k-rangee fin">
              <Bouton onClick={() => setRenomme(null)}>Annuler</Bouton>
              <Bouton type="submit" variante="principal" raccourci="Ctrl Entrée">Enregistrer</Bouton>
            </div>
          </form>
        )}
      </Feuille>
    </GroupeReglages>
  );
}

// Cle de rapprochement : "Dell", "DELL" et "dell." sont probablement la meme marque.
const proche = (s) => s.toLowerCase().replace(/[^a-z0-9]/g, "");

// Gammes proposees aux RH pour chaque categorie de besoin (ex. Normal, Pro, XL), separees par des virgules.
function Gammes({ setErr, setMsg }) {
  const [cats, setCats] = useState([]);
  const [saisie, setSaisie] = useState({});
  const load = () => api.get("/parametres/categories-besoin").then((c) => {
    setCats(c); setSaisie(Object.fromEntries(c.map((x) => [x.id, (x.gammes || []).join(", ")])));
  }).catch((e) => setErr(errorText(e)));
  useEffect(() => { load(); }, []);
  const save = async (c) => {
    setErr(null); setMsg(null);
    try {
      const gammes = saisie[c.id].split(",").map((g) => g.trim()).filter(Boolean);
      await api.put(`/parametres/categories-besoin/${c.id}/gammes`, { gammes });
      setMsg(`Gammes de « ${c.nom} » enregistrées.`);
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };
  const colonnes = [
    { cle: "nom", titre: "Catégorie", rendu: (c) => <>{c.nom}{!c.actif && <span className="muted"> (désactivée)</span>}</> },
    { cle: "gammes", titre: "Gammes", rendu: (c) => (
      <input className="k-saisie" aria-label={`Gammes pour ${c.nom}`} value={saisie[c.id] ?? ""} maxLength={300} placeholder="ex. Normal, Pro, XL"
             onChange={(e) => setSaisie({ ...saisie, [c.id]: e.target.value })} />
    ) },
    { cle: "actions", titre: "Action", classe: "k-actions", rendu: (c) => (
      <Bouton petit aria-label={`Enregistrer les gammes de ${c.nom}`} onClick={() => save(c)}>Enregistrer</Bouton>
    ) },
  ];
  return (
    <GroupeReglages titre="Gammes proposées aux RH"
      aide={<>
        Quand les RH cochent une catégorie à l'arrivée d'un salarié, elles peuvent préciser une gamme parmi celles-ci (10 au plus par catégorie,
        séparées par des virgules). Exemples : <i>Normal, Pro, XL</i> pour un smartphone Apple ; <i>Standard, Haut de gamme</i> pour un PC portable.
        Laisser vide : aucune gamme n'est proposée.
      </>}>
      <Tableau legende="Gammes par catégorie" legendeMasquee colonnes={colonnes} lignes={cats} empilable vide="Aucune catégorie." />
    </GroupeReglages>
  );
}

// Apparence : icone de l'application (menu, page de connexion, onglet du navigateur).
function Apparence({ setErr, setMsg }) {
  const demanderSuppression = useDialogueSuppression();
  const [hash, setHash] = useState(null);
  const load = () => api.get("/branding").then((b) => setHash(b.icone || null)).catch((e) => setErr(errorText(e)));
  useEffect(() => { load(); }, []);
  const url = iconUrl(hash);          // icone personnalisee (ou null)
  const apercu = url || ICONE_DEFAUT; // ce qui s'affiche reellement

  const pick = (e) => {
    const file = e.target.files && e.target.files[0];
    e.target.value = "";
    if (!file) return;
    setErr(null); setMsg(null);
    if (file.size > 300000) { setErr("Image trop volumineuse (300 Ko maximum)."); return; }
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        await api.put("/parametres/icone", { image: reader.result });
        setMsg("Icône enregistrée.");
        brandingChanged();
        load();
      } catch (ex) { setErr(errorText(ex)); }
    };
    reader.readAsDataURL(file);
  };
  const remove = async () => {
    setErr(null); setMsg(null);
    if (!(await demanderSuppression({ quoi: "l'icône de l'application", consequence: "Le logo Kikan par défaut la remplace partout." }))) return;
    try { await api.del("/parametres/icone"); setMsg("Icône supprimée."); brandingChanged(); load(); } catch (ex) { setErr(errorText(ex)); }
  };

  return (
    <GroupeReglages titre="Icône de l'application"
      aide={<>
        Icône de l'application : affichée à côté du nom dans le menu, au-dessus du formulaire de connexion et dans l'onglet du navigateur.
        Sans icône déposée, c'est le logo Kikan qui s'affiche.
        Image PNG ou JPEG, 300 Ko au plus, de préférence carrée (256 x 256 px conseillé) avec un fond transparent. L'icône du menu est posée
        sur un fond clair ; la page de connexion l'affiche sans connexion, ne mettez donc rien de confidentiel dans l'image.
      </>}>
      <div className="k-rangee">
        <label className="k-btn k-btn-secondaire k-depot">
          <input type="file" className="visually-hidden" accept="image/png,image/jpeg" onChange={pick} />
          Déposer une icône (PNG ou JPEG)…
        </label>
        {url && <Bouton variante="danger-discret" onClick={remove}>Supprimer l'icône…</Bouton>}
      </div>
      <div className="k-apercus">
        <figure className="k-apercu">
          <figcaption className="muted">Menu</figcaption>
          <div className="k-apercu-menu">
            <img className="brand-icon" src={apercu} alt="Icône actuelle dans le menu" /><b>Kikan</b>
          </div>
        </figure>
        <figure className="k-apercu">
          <figcaption className="muted">Connexion</figcaption>
          <img className="k-apercu-icone" src={apercu} alt="Icône actuelle sur la page de connexion" />
        </figure>
      </div>
      {!url && <p className="muted">Aucune icône personnalisée : le logo Kikan par défaut est utilisé.</p>}
    </GroupeReglages>
  );
}

// Couts de remplacement estimes (previsions de renouvellement) : un montant par type, exception possible par modele.
function Couts({ setErr, setMsg }) {
  const demanderSuppression = useDialogueSuppression();
  const vide = { type: "", marque: "", modele: "", montant: "" };
  const [couts, setCouts] = useState([]);
  const [types, setTypes] = useState([]);
  const [f, setF] = useState(vide);
  const eur = new Intl.NumberFormat("fr-FR", { style: "currency", currency: "EUR" });

  const load = () => {
    api.get("/parametres/couts").then(setCouts).catch((e) => setErr(errorText(e)));
    api.get("/parametres/types").then((t) => setTypes(t.filter((x) => x.actif))).catch(() => {});
  };
  useEffect(() => { load(); }, []);

  const save = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      await api.put("/parametres/couts", { type: f.type, marque: f.marque || null, modele: f.modele || null, montant: f.montant });
      setMsg("Coût enregistré.");
      setF({ ...vide, type: f.type });
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };
  const libelleCout = (c) => (c.modele ? `${c.type} : ${c.marque} ${c.modele}` : c.type);
  const remove = async (c) => {
    setErr(null); setMsg(null);
    if (!(await demanderSuppression({ quoi: "ce coût", elements: [{ cle: c.id, libelle: libelleCout(c), detail: eur.format(c.montant) }] }))) return;
    try { await api.del(`/parametres/couts/${c.id}`); setMsg("Coût supprimé."); load(); } catch (ex) { setErr(errorText(ex)); }
  };
  const sansCout = types.filter((t) => t.utilise > 0 && !couts.some((c) => !c.modele && c.type.toLowerCase() === t.nom.toLowerCase()));

  const colonnes = [
    { cle: "type", titre: "Type" },
    { cle: "exception", titre: "Exception (marque / modèle)", rendu: (c) => (c.modele ? `${c.marque} ${c.modele}` : <span className="muted">tout le type</span>) },
    { cle: "montant", titre: "Montant", classe: "k-nombre", rendu: (c) => eur.format(c.montant) },
    { cle: "utilise", titre: "Matériels concernés", classe: "k-nombre" },
    { cle: "actions", titre: "Action", classe: "k-actions", rendu: (c) => (
      <Bouton petit variante="danger-discret" aria-label={`Supprimer le coût ${libelleCout(c)}`} onClick={() => remove(c)}>Supprimer…</Bouton>
    ) },
  ];

  return (
    <GroupeReglages titre="Coûts de remplacement estimés"
      aide={<>
        Coût de remplacement estimé, en euros, utilisé par la page Prévisions pour chiffrer le budget. Un montant par type de matériel ;
        pour un modèle précis qui coûte autrement, ajoutez une exception avec sa marque et son modèle (elle l'emporte sur le type).
        Enregistrer à nouveau le même type (ou le même modèle) remplace le montant.
      </>}>
      <form className="k-ligne-ajout" onSubmit={save}>
        <Champ libelle="Type de matériel" element="select" value={f.type} onChange={(e) => setF({ ...f, type: e.target.value })} required>
          <option value="">Choisir…</option>
          {types.map((t) => <option key={t.id} value={t.nom}>{t.nom}</option>)}
        </Champ>
        <Champ libelle="Marque (exception)" value={f.marque} maxLength={100} onChange={(e) => setF({ ...f, marque: e.target.value })} />
        <Champ libelle="Modèle (exception)" value={f.modele} maxLength={100} onChange={(e) => setF({ ...f, modele: e.target.value })} />
        <Champ libelle="Montant en euros" type="number" min="0" max="1000000" step="0.01" value={f.montant}
               onChange={(e) => setF({ ...f, montant: e.target.value })} required />
        <Bouton type="submit" variante="principal">Enregistrer</Bouton>
      </form>
      {sansCout.length > 0 && (
        <p className="k-encadre attention">Types utilisés sans coût : {sansCout.map((t) => t.nom).join(", ")}. Leur matériel n'entre pas dans le budget.</p>
      )}
      <Tableau legende="Coûts de remplacement" legendeMasquee colonnes={colonnes} lignes={couts} empilable vide="Aucun coût renseigné." />
    </GroupeReglages>
  );
}

function MergeTool({ setErr, setMsg }) {
  const confirm = useConfirm();
  const [mode, setMode] = useState("marques");
  const [marques, setMarques] = useState([]);
  const [marque, setMarque] = useState("");
  const [rows, setRows] = useState([]);
  const [picked, setPicked] = useState([]);
  const [cible, setCible] = useState("");
  const [apercu, setApercu] = useState(null);

  const loadMarques = () => api.get("/parametres/marques").then(setMarques).catch((e) => setErr(errorText(e)));
  useEffect(() => { loadMarques(); }, []);

  const loadRows = async () => {
    setPicked([]); setCible(""); setApercu(null);
    if (mode === "marques") { setRows(marques); return; }
    if (!marque) { setRows([]); return; }
    try { setRows(await api.get(`/parametres/modeles?marque=${encodeURIComponent(marque)}`)); } catch (ex) { setErr(errorText(ex)); }
  };
  useEffect(() => { loadRows(); }, [mode, marque, marques]);

  const groups = {};
  for (const r of rows) (groups[proche(r.nom)] ||= []).push(r);
  const suspects = Object.values(groups).filter((g) => g.length > 1);

  const select = (g) => {
    setPicked(g.map((x) => x.nom));
    setCible([...g].sort((a, b) => b.count - a.count)[0].nom);
    setApercu(null);
  };
  const toggle = (n) => { setPicked((p) => (p.includes(n) ? p.filter((x) => x !== n) : [...p, n])); setApercu(null); };
  const changerMode = (m) => { setMode(m); if (m === "marques") setMarque(""); };

  const body = (dry) => ({ sources: picked, cible, apercu: dry, ...(mode === "modeles" ? { marque } : {}) });
  const run = async (dry) => {
    setErr(null); setMsg(null);
    try {
      const r = await api.post(`/parametres/${mode}/fusion`, body(dry));
      if (dry) { setApercu(r); return; }
      setMsg(`Fusion terminée : ${compter(r.materiels, "matériel")} ${pluriel(r.materiels, "rattaché")} à ${r.cible}.`);
      setPicked([]); setCible(""); setApercu(null);
      if (mode === "marques") loadMarques(); else loadRows();
    } catch (ex) { setErr(errorText(ex)); }
  };
  const fusionner = async () => {
    const ok = await confirm({
      title: `Fusionner ${compter(picked.length, "valeur")} sous « ${apercu.cible} » ?`,
      message: `${compter(apercu.materiels, "matériel")} ${pluriel(apercu.materiels, "sera mis", "seront mis")} à jour, en une seule opération.`,
      confirmLabel: `Fusionner ${compter(apercu.materiels, "matériel")}`,
    });
    if (ok) run(false);
  };

  const colonnes = [
    { cle: "nom", titre: mode === "marques" ? "Marque" : "Modèle" },
    { cle: "count", titre: "Matériels", classe: "k-nombre" },
  ];
  const choisis = new Set(picked);

  return (
    <GroupeReglages titre="Regrouper des variantes"
      aide="Regroupez les variantes d'une même marque ou d'un même modèle (ex. Dell, DELL, Dell Technologies) sous un nom unique. Tout le matériel concerné est mis à jour, en une seule opération.">
      <div className="k-rangee k-marge-bas">
        <Segmente libelle="Valeurs à regrouper" options={[["marques", "Marques"], ["modeles", "Modèles"]]} valeur={mode} onChange={changerMode} />
        {mode === "modeles" && (
          <Champ libelle="Marque dont regrouper les modèles" element="select" value={marque} onChange={(e) => setMarque(e.target.value)}>
            <option value="">Choisir la marque…</option>
            {marques.map((m) => <option key={m.nom} value={m.nom}>{m.nom} ({m.count})</option>)}
          </Champ>
        )}
      </div>

      {suspects.length > 0 && (
        <div className="k-encadre attention k-encadre-liste">
          <strong>Variantes probables :</strong>
          <ul className="k-liste-nue">
            {suspects.map((g) => (
              <li key={g.map((x) => x.nom).join("|")} className="k-rangee">
                <span>{g.map((x) => `${x.nom} (${x.count})`).join("  /  ")}</span>
                <Bouton petit onClick={() => select(g)}>Sélectionner</Bouton>
              </li>
            ))}
          </ul>
        </div>
      )}

      <Tableau legende={mode === "marques" ? "Marques" : "Modèles"} colonnes={colonnes} lignes={rows} cleLigne={(r) => r.nom}
               vide={mode === "modeles" && !marque ? "Choisissez une marque." : "Aucune valeur."}
               selection={{
                 choisis,
                 basculer: (r) => toggle(r.nom),
                 cocherTout: (valeur) => { setPicked(valeur ? rows.map((r) => r.nom) : []); setApercu(null); },
                 libelle: (r) => r.nom,
               }} />

      {picked.length > 0 && (
        <div className="k-pile k-espace-haut">
          <Champ className="k-champ-moyen" libelle="Nom retenu" value={cible} maxLength={100} onChange={(e) => { setCible(e.target.value); setApercu(null); }} />
          <div className="k-rangee">
            <Bouton disabled={!cible.trim()} onClick={() => run(true)}>Aperçu</Bouton>
            {apercu && <Bouton variante="principal" onClick={fusionner}>Fusionner…</Bouton>}
          </div>
          {apercu && (
            <p className="muted">{compter(picked.length, "valeur")} {pluriel(picked.length, "deviendra", "deviendront")} <b>{apercu.cible}</b> ; {compter(apercu.materiels, "matériel")} {pluriel(apercu.materiels, "concerné")}.</p>
          )}
        </div>
      )}
    </GroupeReglages>
  );
}

function PdfTemplate({ setErr, setMsg }) {
  const demanderSuppression = useDialogueSuppression();
  const [form, setForm] = useState({ organisation: "", mentions: "", pied: "", inclure_acces: false });
  const [logo, setLogo] = useState(null);
  const [apercu, setApercu] = useState(null);
  const [version, setVersion] = useState(0);

  const load = async () => {
    const t = await api.get("/parametres/pdf");
    setForm({ organisation: t.organisation, mentions: t.mentions, pied: t.pied, inclure_acces: !!t.inclure_acces });
    setLogo(t.logo ? await fetchDataUrl("/parametres/pdf/logo") : null);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);
  useEffect(() => { fetchDataUrl("/parametres/pdf/apercu?format=png").then(setApercu).catch(() => setApercu(null)); }, [version]);

  const save = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try { await api.put("/parametres/pdf", form); setMsg("Modèle enregistré. Il s'applique aux prochains documents."); setVersion((v) => v + 1); } catch (ex) { setErr(errorText(ex)); }
  };

  const upload = (e) => {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file) return;
    setErr(null); setMsg(null);
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        await api.post("/parametres/pdf/logo", { image: reader.result });
        setMsg("Logo enregistré.");
        await load();
        setVersion((v) => v + 1);
      } catch (ex) { setErr(errorText(ex)); }
    };
    reader.readAsDataURL(file);
  };

  const removeLogo = async () => {
    setErr(null); setMsg(null);
    if (!(await demanderSuppression({ quoi: "le logo des documents", consequence: "Les prochains documents n'auront plus de logo. Les documents déjà signés ne changent pas." }))) return;
    try { await api.del("/parametres/pdf/logo"); setLogo(null); setMsg("Logo supprimé."); setVersion((v) => v + 1); } catch (ex) { setErr(errorText(ex)); }
  };

  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  return (
    <>
      <GroupeReglages titre="Textes des documents"
        aide="S'applique à l'accusé de remise, à l'accusé de restitution et au rapport PDF. Chaque document signé conserve le modèle en vigueur le jour de la signature (empreinte enregistrée) : modifier ce modèle ne change aucun document existant.">
        <form className="k-grille-form" onSubmit={save}>
          <Champ libelle="Nom de l'organisation (en-tête)" value={form.organisation} maxLength={120} onChange={set("organisation")} />
          <Champ libelle="Pied de page (une ligne)" value={form.pied} maxLength={300} onChange={set("pied")} />
          <Champ className="k-pleine" libelle="Mentions légales" element="textarea" rows={4} value={form.mentions} maxLength={1500} onChange={set("mentions")} />
          <label className="k-case k-pleine">
            <input type="checkbox" checked={form.inclure_acces} onChange={(e) => setForm({ ...form, inclure_acces: e.target.checked })} />
            <span>Inclure les accès applicatifs du salarié dans l'accusé de remise (liste figée au moment de la signature)</span>
          </label>
          <div className="k-rangee k-pleine"><Bouton type="submit" variante="principal">Enregistrer</Bouton></div>
        </form>
      </GroupeReglages>

      <GroupeReglages titre="Logo" aide="PNG ou JPEG, 300 Ko et 1000 x 400 pixels au maximum. L'image est contrôlée et re-encodée par le serveur.">
        {logo && <img className="k-apercu-logo" src={logo} alt="Logo actuel" />}
        <div className="k-rangee">
          <label className="k-btn k-btn-secondaire k-depot">
            <input type="file" className="visually-hidden" accept="image/png,image/jpeg" onChange={upload} />
            Déposer un logo (PNG ou JPEG)…
          </label>
          {logo && <Bouton variante="danger-discret" onClick={removeLogo}>Supprimer le logo…</Bouton>}
        </div>
      </GroupeReglages>

      <GroupeReglages titre="Aperçu" aide="Exemplaire factice, non signé, avec le modèle enregistré.">
        {apercu && <img className="k-apercu-pdf" src={apercu} alt="Aperçu de l'accusé" />}
        <div className="k-rangee">
          <Bouton onClick={() => downloadFile("/parametres/pdf/apercu?format=pdf", "apercu.pdf")}>Télécharger l'aperçu en PDF</Bouton>
        </div>
      </GroupeReglages>
    </>
  );
}

function Etat({ setErr }) {
  const [etat, setEtat] = useState(null);
  useEffect(() => { api.get("/parametres/etat").then(setEtat).catch((e) => setErr(errorText(e))); }, []);
  if (!etat) return <Loading label="Chargement de l'état du scellement" />;
  const c = etat.certificat;
  const chaine = ligneChaine(etat.chaine);
  return (
    <>
      <GroupeReglages titre="Certificat de scellement">
        <ListeProprietes lignes={[
          ["Sujet", c.sujet],
          ["Émetteur", <>{c.emetteur} {c.auto_signe && <BadgeStatut>auto-signé</BadgeStatut>}</>],
          ["Chaîne de certification", chaine && <>{chaine.alerte && <BadgeStatut ton="danger">{chaine.etiquette}</BadgeStatut>} {chaine.texte}</>],
          ["Validité", `du ${c.valide_du} au ${c.valide_au} (${c.jours_restants} jours restants)`],
          ["Empreinte SHA-256", <span className="k-id k-coupe">{c.empreinte_sha256}</span>],
          ["Autorité de temps", etat.autorite_de_temps || "non configurée"],
        ]} />
      </GroupeReglages>
      <GroupeReglages titre="Réglages de déploiement">
        <ListeProprietes lignes={[
          ["Signature manuscrite obligatoire", etat.signature_manuscrite_obligatoire ? "oui" : "non (simple confirmation acceptée)"],
          ["Stockage des documents", `${etat.stockage} (voir la page Stockage)`],
          ["Import", `${etat.limites.import_mo} Mo, ${etat.limites.import_lignes} lignes`],
          ["Chartes", `${etat.limites.charte_mo} Mo, ${etat.limites.charte_pages} pages`],
        ]} />
        <p className="muted">
          Ces réglages ne se modifient pas depuis l'interface : ils touchent à la valeur probante des documents et se changent
          par le déploiement (fichier .env, voir SECURITY.md).
        </p>
      </GroupeReglages>
    </>
  );
}


const SSO_MOTIFS = {
  role: "aucun rôle Kikan (Kikan.IT, Kikan.RH ou Kikan.Demandeur) dans le jeton",
  mfa: "la MFA n'apparaît pas dans le jeton (réglage : exiger la MFA)",
  jeton: "le jeton n'a pas pu être vérifié",
  session: "la connexion a expiré ou a été interrompue",
  idp: "Microsoft a refusé la connexion",
  echange: "l'échange avec Microsoft a échoué",
  reseau: "Microsoft est injoignable depuis le serveur",
  compte: "compte inconnu ou désactivé",
  config: "configuration incohérente",
};

// Etat d'un environnement (SSO, LDAP) : active ou non, configure ou incomplet, en deux badges.
function BadgesEtat({ nom, actif, configure }) {
  return (
    <p className="k-badges">
      <BadgeStatut ton={actif ? "ok" : "neutre"}>{actif ? `${nom} activé` : `${nom} désactivé`}</BadgeStatut>
      <BadgeStatut ton={configure ? "ok" : "danger"}>{configure ? "environnement configuré" : "environnement incomplet"}</BadgeStatut>
    </p>
  );
}

// Connexion Microsoft 365 (SSO) : etat de la configuration, reglages, tests, activation.
function AuthSso({ setErr, setMsg }) {
  const confirm = useConfirm();
  const [data, setData] = useState(null);
  const [form, setForm] = useState(null);

  const load = async () => {
    const d = await api.get("/auth/sso/admin/etat");
    setData(d);
    setForm(d.reglages);
  };
  useEffect(() => {
    load().catch((e) => setErr(errorText(e)));
    const q = new URLSearchParams(window.location.search);
    if (q.get("sso_test") === "ok") setMsg("Test de connexion réussi : votre identité Microsoft 365 est reconnue avec le rôle informatique.");
    if (q.get("sso_test") === "refuse") setErr("Test de connexion refusé : " + (SSO_MOTIFS[q.get("motif")] || "motif inconnu") + ".");
    if (q.get("sso_test")) window.history.replaceState(null, "", "/parametres");
  }, []);

  const run = async (fn, okMsg) => {
    setErr(null); setMsg(null);
    try { const r = await fn(); if (okMsg) setMsg(typeof okMsg === "function" ? okMsg(r) : okMsg); await load(); } catch (ex) { setErr(errorText(ex)); }
  };

  if (!data || !form) return <Loading label="Chargement de la connexion Microsoft 365" />;
  const c = data.config;
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const t = data.test;

  const desactiver = async () => {
    const ok = await confirm({
      title: "Désactiver la connexion Microsoft 365 ?",
      message: "La connexion par mot de passe est de nouveau ouverte à tous les comptes locaux, immédiatement.",
      confirmLabel: "Désactiver le SSO",
      danger: true,
    });
    if (ok) run(() => api.post("/auth/sso/admin/desactiver", {}), "Connexion Microsoft 365 désactivée : la connexion par mot de passe est de nouveau ouverte.");
  };

  return (
    <>
      <GroupeReglages titre="État de la connexion Microsoft 365">
        <BadgesEtat nom="SSO" actif={data.actif} configure={c.configure} />
        {data.avertissement && <p className="k-encadre attention">{data.avertissement}</p>}
        <ListeProprietes lignes={[
          ["Tenant", c.tenant || "non renseigné"],
          ["Identifiant client", c.client_id ? <span className="k-id k-coupe">{c.client_id}</span> : "non renseigné"],
          ["Secret du client", c.secret_present ? "présent dans .env (jamais affiché)" : "absent"],
          ["Autorité", c.autorite],
          ["Adresse publique", c.public_url || "non renseignée"],
          ["Adresse de retour à déclarer dans Entra", <span className="k-id k-coupe">{c.redirect_uri || "-"}</span>],
        ]} />
        {c.manque.length > 0 && <p className="muted">Variables à renseigner dans <code>.env</code> : {c.manque.join(", ")} (voir docs/SSO.md).</p>}
      </GroupeReglages>

      <GroupeReglages titre="Réglages de la connexion">
        <form className="k-grille-form" onSubmit={(e) => { e.preventDefault(); run(() => api.put("/auth/sso/admin/reglages", { ...form, ttl: Number(form.ttl) }), "Réglages enregistrés."); }}>
          <Champ libelle="Connexion par mot de passe (SSO actif)" element="select" value={form.mode_local} onChange={set("mode_local")}>
            <option value="secours">Comptes de secours uniquement</option>
            <option value="autorise">Autorisée pour tous les comptes locaux</option>
          </Champ>
          <Champ libelle="Durée de session (minutes, 30 à 720)" type="number" min={30} max={720} value={form.ttl} onChange={set("ttl")} />
          <Champ libelle="Rôle d'application : informatique" value={form.role_it} maxLength={100} onChange={set("role_it")} />
          <Champ libelle="Rôle d'application : RH" value={form.role_rh} maxLength={100} onChange={set("role_rh")} />
          <Champ libelle="Rôle d'application : demandeur (portail salarié)" value={form.role_demandeur || "Kikan.Demandeur"} maxLength={100} onChange={set("role_demandeur")} />
          <Champ libelle="Expiration du secret client (rappel)" type="date" value={form.secret_expire} onChange={set("secret_expire")} />
          <fieldset className="k-groupe-cases k-pleine">
            <legend>Comptes</legend>
            <label className="k-case"><input type="checkbox" checked={form.creation_auto} onChange={set("creation_auto")} /><span>Créer automatiquement le compte à la première connexion</span></label>
            <label className="k-case"><input type="checkbox" checked={form.exiger_mfa} onChange={set("exiger_mfa")} /><span>Exiger que la MFA apparaisse dans le jeton Microsoft</span></label>
            <label className="k-case"><input type="checkbox" checked={Boolean(form.demandeur_membres_tenant)} onChange={set("demandeur_membres_tenant")} /><span>Autoriser tout membre du tenant (hors invités) dont l'e-mail correspond à un salarié actif</span></label>
          </fieldset>
          <div className="k-rangee k-pleine"><Bouton type="submit" variante="principal">Enregistrer</Bouton></div>
        </form>
        <p className="muted">La durée de session s'applique à toutes les nouvelles connexions (locales et Microsoft 365). Comptes de secours : {data.comptes_secours}.</p>
      </GroupeReglages>

      <GroupeReglages titre="Tests et activation">
        <div className="k-rangee">
          <Bouton disabled={!c.configure} onClick={() => run(() => api.post("/auth/sso/admin/tester-config", {}), (r) => `Configuration valide : ${compter(r.cles, "clé")} de signature ${pluriel(r.cles, "trouvée")}.`)}>
            Tester la configuration
          </Bouton>
          <Bouton disabled={!c.configure} onClick={async () => {
            setErr(null); setMsg(null);
            try { const r = await api.post("/auth/sso/admin/test-start", {}); window.location.href = r.url; } catch (ex) { setErr(errorText(ex)); }
          }}>
            Tester ma connexion Microsoft 365
          </Bouton>
        </div>
        {t && (
          <p className="muted">
            Dernier test : {t.upn} (rôle {t.role}{t.mfa ? ", MFA présente" : ", MFA absente"}), par {t.par}, le {formaterDateHeure(new Date(t.ts * 1000).toISOString())}.
          </p>
        )}
        {!data.actif && data.blocages.length > 0 && (
          <div className="k-encadre attention k-encadre-liste">
            <strong>Pour activer le SSO :</strong>
            <ul className="k-liste-puces">{data.blocages.map((b) => <li key={b}>{b}</li>)}</ul>
          </div>
        )}
        <div className="k-rangee k-espace-haut">
          {!data.actif && (
            <Bouton variante="principal" disabled={data.blocages.length > 0} onClick={() => run(() => api.post("/auth/sso/admin/activer", {}), "Connexion Microsoft 365 activée.")}>Activer le SSO</Bouton>
          )}
          {data.actif && <Bouton onClick={desactiver}>Désactiver le SSO…</Bouton>}
        </div>
        <p className="muted">
          Une activation demande un test de connexion réussi de votre part (moins de 30 minutes) et au moins un compte local de secours.
          Désactiver le SSO rend immédiatement la connexion par mot de passe à tous les comptes locaux.
        </p>
      </GroupeReglages>

      <AuthLdap setErr={setErr} setMsg={setMsg} />
    </>
  );
}

// Annuaire Active Directory local (LDAP / LDAPS), reserve au role demandeur (lot G5).
function AuthLdap({ setErr, setMsg }) {
  const [data, setData] = useState(null);
  const [form, setForm] = useState(null);

  const load = async () => {
    const d = await api.get("/admin/ldap");
    setData(d);
    setForm(d.reglages);
  };
  useEffect(() => { load().catch(() => {}); }, []);

  if (!data || !form) return null;
  const c = data.config;

  const save = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      await api.put("/admin/ldap", form);
      setMsg("Réglages AD/LDAP enregistrés.");
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const testConn = async () => {
    setErr(null); setMsg(null);
    try {
      const r = await api.post("/admin/ldap/test", {});
      setMsg(`Connexion LDAP réussie (${r.host}, ${r.tls}).`);
    } catch (ex) { setErr(errorText(ex)); }
  };

  return (
    <GroupeReglages titre="Annuaire Active Directory local (LDAP / LDAPS)">
      <BadgesEtat nom="LDAP" actif={data.actif} configure={c.configure} />
      <p className="muted">
        Réservé au rôle <strong>demandeur</strong> (portail salarié). Les serveurs, le mode TLS et le secret de bind se règlent uniquement dans <code>.env</code> (voir <code>docs/AD-LDAP.md</code>).
      </p>
      <ListeProprietes lignes={[
        ["Serveurs", c.hosts?.length ? c.hosts.join(", ") : "non renseignés"],
        ["Port / TLS", `${c.port} / ${c.tls}`],
        ["Base DN", c.base_dn ? <span className="k-id k-coupe">{c.base_dn}</span> : "non renseigné"],
        ["Compte de service (bind DN)", <>{c.bind_dn ? <span className="k-id k-coupe">{c.bind_dn}</span> : "non renseigné"} ({c.bind_password_present ? "secret présent dans .env" : "secret absent"})</>],
      ]} />
      {c.manque?.length > 0 && <p className="muted">Variables manquantes dans <code>.env</code> : {c.manque.join(", ")}.</p>}
      <form className="k-grille-form k-espace-haut" onSubmit={save}>
        <Champ libelle="Attribut de correspondance" element="select" value={form.attribut} onChange={(e) => setForm({ ...form, attribut: e.target.value })}>
          <option value="mail">mail</option>
          <option value="userPrincipalName">userPrincipalName</option>
          <option value="sAMAccountName">sAMAccountName</option>
        </Champ>
        <Champ libelle="Groupe AD autorisé (DN, facultatif)" value={form.groupe_dn} maxLength={500} placeholder="CN=Kikan-Demandeurs,OU=Groupes,DC=exemple,DC=local"
               onChange={(e) => setForm({ ...form, groupe_dn: e.target.value })} />
        <label className="k-case k-pleine">
          <input type="checkbox" checked={Boolean(form.actif)} disabled={!c.configure}
                 onChange={(e) => setForm({ ...form, actif: e.target.checked })} />
          <span>Activer l'authentification AD/LDAP pour le portail salarié</span>
        </label>
        <div className="k-rangee k-pleine">
          <Bouton disabled={!c.configure} onClick={testConn}>Tester la connexion LDAP</Bouton>
          <Bouton type="submit" variante="principal">Enregistrer</Bouton>
        </div>
      </form>
    </GroupeReglages>
  );
}

// Rappel a cocher dont la phrase porte une valeur (delai, frequence) : la saisie a son propre nom accessible.
function Rappel({ coche, onCoche, children }) {
  return (
    <li>
      <label className="k-case k-case-phrase">
        <input type="checkbox" checked={coche} onChange={onCoche} />
        <span>{children}</span>
      </label>
    </li>
  );
}

function NombreCourt({ libelle, ...saisie }) {
  return <input type="number" className="k-saisie k-nombre-court" aria-label={libelle} {...saisie} />;
}

// E-mails : serveur SMTP externe, rappels automatiques et rapport mensuel.
function Courriel({ setErr, setMsg }) {
  const confirm = useConfirm();
  const [data, setData] = useState(null);
  const [f, setF] = useState(null);
  const [apercu, setApercu] = useState(null);

  const load = async () => {
    const d = await api.get("/mail/config");
    setData(d);
    setF(d.config);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);

  const run = async (fn, okMsg) => {
    setErr(null); setMsg(null);
    try { const r = await fn(); if (okMsg) setMsg(typeof okMsg === "function" ? okMsg(r) : okMsg); return r; } catch (ex) { setErr(errorText(ex)); }
  };

  if (!data || !f) return <Loading label="Chargement des réglages d'e-mail" />;
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const setN = (k) => (e) => setF({ ...f, [k]: Number(e.target.value) });
  const save = () => run(async () => { const d = await api.put("/mail/config", f); setData(d); setF(d.config); return d; }, "Réglages enregistrés.");
  const summary = (r) => {
    const x = r.resultat || {};
    const parts = Object.entries(x).map(([k, v]) => `${k === "rapport" ? "rapport" : "rappels"} : ${compter(v.envoyes, "message")}${v.erreurs.length ? `, ${compter(v.erreurs.length, "erreur")}` : ""}`);
    return parts.length ? "Exécution terminée - " + parts.join(" ; ") : "Rien à envoyer pour le moment.";
  };
  const envoyer = async (rappels) => {
    const ok = await confirm({
      title: rappels ? "Envoyer les rappels maintenant ?" : "Envoyer le rapport mensuel maintenant ?",
      message: "Les messages partent tout de suite, avec les réglages enregistrés.",
      confirmLabel: "Confirmer l'envoi",
    });
    if (!ok) return;
    await run(() => api.post("/mail/executer", { rappels, rapport: !rappels }), summary);
    load();
  };

  const colonnesApercu = [
    { cle: "destinataire", titre: "Destinataire" },
    ...[["renouv", "Renouvellements"], ["depart", "Départs"], ["nonrestit", "Non restitué"], ["besoins", "Besoins"], ["purge", "Purge RGPD"], ["revue", "Revue des accès"]]
      .map(([cle, titre]) => ({ cle, titre, classe: "k-nombre", rendu: (d) => d.elements[cle] || 0 })),
  ];

  return (
    <>
      <GroupeReglages titre="Serveur de messagerie (SMTP)"
        aide="Kikan n'embarque aucun serveur de messagerie : indiquez celui de votre entreprise. Un serveur interne sans authentification ni chiffrement est possible (sécurité « aucune ») ; préférez STARTTLS ou SSL dès qu'il les propose.">
        <div className="k-grille-form">
          <Champ libelle="Serveur" value={f.hote} onChange={set("hote")} placeholder="smtp.entreprise.local" />
          <Champ libelle="Port" type="number" min="1" max="65535" value={f.port} onChange={setN("port")} />
          <Champ libelle="Sécurité" element="select" value={f.securite} onChange={set("securite")}>
            <option value="aucune">Aucune (réseau interne)</option>
            <option value="starttls">STARTTLS</option>
            <option value="ssl">SSL / TLS</option>
          </Champ>
          <Champ libelle="Identifiant (si le serveur en exige un)" value={f.utilisateur} onChange={set("utilisateur")} autoComplete="off" />
          <Champ libelle="Adresse d'expédition" value={f.expediteur} onChange={set("expediteur")} placeholder="kikan@entreprise.local" />
          <Champ libelle="Adresse de liste (en plus des comptes, reçoit tout)" value={f.liste} onChange={set("liste")} placeholder="informatique@entreprise.local" />
          <label className="k-case k-pleine"><input type="checkbox" checked={f.verifier_cert} onChange={set("verifier_cert")} />
            <span>Vérifier le certificat du serveur (STARTTLS et SSL)</span></label>
        </div>
        <div className="k-secret">
          <span>Mot de passe SMTP :</span>
          {data.mot_de_passe_defini ? <BadgeStatut ton="ok">défini</BadgeStatut> : <BadgeStatut>non défini</BadgeStatut>}
          <span className="muted">variable <code>KIKAN_SMTP_PASSWORD</code> du fichier .env, jamais stocké en base ni affiché.</span>
        </div>
        {!data.lien_defini && <p className="muted">La variable KIKAN_PUBLIC_URL n'est pas définie : les e-mails n'auront pas de lien vers Kikan.</p>}
      </GroupeReglages>

      <GroupeReglages titre="Rappels automatiques"
        aide="Un récapitulatif par personne et par jour, à l'heure choisie. L'informatique et l'adresse de liste reçoivent tout ; une RH ne reçoit que les salariés de son périmètre. Un rappel déjà envoyé n'est renvoyé qu'à l'échéance de relance.">
        <ul className="k-liste-cases">
          <Rappel coche={f.renouv} onCoche={set("renouv")}>
            Renouvellements : matériel dont l'échéance tombe dans les <NombreCourt libelle="Renouvellements : délai en jours" min="1" max="730" value={f.renouv_jours} onChange={setN("renouv_jours")} /> jours
            (informatique, relance tous les 30 jours)
          </Rappel>
          <Rappel coche={f.depart} onCoche={set("depart")}>
            Départs à venir : sortie dans les <NombreCourt libelle="Départs à venir : délai en jours" min="1" max="90" value={f.depart_jours} onChange={setN("depart_jours")} /> jours avec du matériel
            encore détenu (relance chaque semaine)
          </Rappel>
          <Rappel coche={f.nonrestit} onCoche={set("nonrestit")}>
            Matériel non restitué après la date de sortie, relance toutes les <NombreCourt libelle="Matériel non restitué : relance en semaines" min="1" max="12" value={f.nonrestit_sem} onChange={setN("nonrestit_sem")} /> {pluriel(f.nonrestit_sem, "semaine")}
          </Rappel>
          <Rappel coche={f.besoins} onCoche={set("besoins")}>
            Besoins de matériel non traités pour des arrivées dans les <NombreCourt libelle="Besoins non traités : délai en jours" min="1" max="90" value={f.besoins_jours} onChange={setN("besoins_jours")} /> jours
            (informatique, relance chaque semaine)
          </Rappel>
          <Rappel coche={f.purge} onCoche={set("purge")}>
            Purge RGPD en retard ou non terminée (informatique), relance toutes les <NombreCourt libelle="Purge RGPD : relance en semaines" min="1" max="12" value={f.purge_sem} onChange={setN("purge_sem")} /> {pluriel(f.purge_sem, "semaine")}
          </Rappel>
          <Rappel coche={f.revue} onCoche={set("revue")}>
            Revue des droits d'accès : revue périodique à lancer (7 jours avant l'échéance, puis en retard), échéance de la revue en cours, retraits à confirmer,
            allongement de la période (informatique, relance chaque semaine ; période réglée dans la section Revue des accès)
          </Rappel>
        </ul>
        <p className="k-rangee k-espace-haut">
          <label className="k-libelle" htmlFor="heure-envoi">Heure d'envoi :</label>
          <NombreCourt id="heure-envoi" min="0" max="23" value={f.heure} onChange={setN("heure")} /> h (heure de l'organisation : fuseau KIKAN_TIMEZONE, Europe/Paris par défaut)
        </p>
      </GroupeReglages>

      <GroupeReglages titre="Rapport mensuel"
        aide="Un récapitulatif du parc, des remises et restitutions du mois, du matériel non restitué et des renouvellements, envoyé à l'informatique et à l'adresse de liste, avec un lien vers les rapports de Kikan.">
        <ul className="k-liste-cases">
          <Rappel coche={f.rapport} onCoche={set("rapport")}>
            Envoyer le rapport chaque mois, à partir du jour <NombreCourt libelle="Rapport mensuel : jour d'envoi" min="1" max="28" value={f.rapport_jour} onChange={setN("rapport_jour")} />
          </Rappel>
        </ul>
        <Champ className="k-champ-moyen k-espace-haut" libelle="Pièce jointe" element="select" value={f.rapport_pj} onChange={set("rapport_pj")}>
          <option value="aucune">Aucune (lien seulement, recommandé)</option>
          <option value="xlsx">Excel (détentions par salarié)</option>
          <option value="pdf">PDF (détentions par salarié)</option>
        </Champ>
      </GroupeReglages>

      <GroupeReglages titre="Envoi">
        <label className="k-case"><input type="checkbox" checked={f.actif} onChange={set("actif")} />
          <strong>Activer l'envoi d'e-mails</strong></label>
        <div className="k-rangee k-espace-haut">
          <Bouton variante="principal" onClick={save}>Enregistrer</Bouton>
          <Bouton onClick={() => run(() => api.post("/mail/test", {}), (r) => `Message de test envoyé à ${r.destinataire}.`)}>Envoyer un e-mail de test</Bouton>
          <Bouton onClick={async () => { const r = await run(() => api.get("/mail/apercu")); if (r) setApercu(r); }}>Voir ce qui serait envoyé</Bouton>
          <Bouton onClick={() => envoyer(true)}>Envoyer les rappels maintenant…</Bouton>
          <Bouton onClick={() => envoyer(false)}>Envoyer le rapport maintenant…</Bouton>
        </div>
        <p className="muted">
          Le test est envoyé à l'e-mail de votre compte (page Comptes), à défaut à l'adresse de liste. Enregistrez avant de tester.
          {" "}Dernière exécution : {data.derniere_execution ? data.derniere_execution.replace("T", " ") : "jamais"}
          {data.dernier_resultat ? ` (${data.dernier_resultat})` : ""}.
        </p>
        {data.derniere_erreur && <p className="k-encadre danger">Dernière erreur : {data.derniere_erreur}</p>}
      </GroupeReglages>

      {apercu && (
        <GroupeReglages titre="Aperçu des envois">
          <Tableau legende="Rappels à envoyer par destinataire" colonnes={colonnesApercu} lignes={apercu.rappels} cleLigne={(d) => d.destinataire}
                   empilable vide="Aucun rappel à envoyer pour le moment." />
          <p className="muted">Rapport mensuel : {apercu.rapport.length ? apercu.rapport.join(", ") : "aucun destinataire (renseignez l'e-mail d'un compte informatique ou l'adresse de liste)"}.</p>
        </GroupeReglages>
      )}
    </>
  );
}

const fmtDate = (d) => formaterDateHeure(d, "jamais");

// Jetons de l'API d'integration (/v1) : un outil externe pousse du materiel et des salaries vers Kikan.
function JetonsApi({ setErr, setMsg }) {
  const emptyForm = { nom: "", source: "api", droits: DROITS_PAR_DEFAUT, globale: false, strict: true, entites: [], jours: 90, usage: "outil", roles: [], hebergement: "externe", ips: "" };
  const assistant = (f) => f.usage === "assistant";
  const [tokens, setTokens] = useState([]);
  const [entites, setEntites] = useState([]);
  const [form, setForm] = useState(emptyForm);
  const [secret, setSecret] = useState(null);
  const [copied, setCopied] = useState(false);
  const confirm = useConfirm();

  const load = async () => {
    const [t, e] = await Promise.all([api.get("/integrations/tokens"), api.get("/entites")]);
    setTokens(t); setEntites(e);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);

  const toggle = (key, value) => setForm((f) => ({ ...f, [key]: f[key].includes(value) ? f[key].filter((x) => x !== value) : [...f[key], value] }));

  const create = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      const r = await api.post("/integrations/tokens", {
        nom: form.nom, source: form.source, droits: droitsUtilisables(form.droits, form.usage), portee_globale: form.globale, mode_strict: assistant(form) || form.strict,
        entites: form.globale ? [] : form.entites, jours: Number(form.jours) || 90,
        usage: form.usage, roles_delegants: assistant(form) ? form.roles : [],
        hebergement: form.hebergement, ips_autorisees: adressesDepuisTexte(form.ips),
      });
      setSecret({ nom: r.nom, jeton: r.jeton }); setCopied(false);
      setForm(emptyForm);
      setMsg(`Jeton « ${r.nom} » créé.`);
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const revoke = async (t) => {
    const ok = await confirm({
      title: `Révoquer le jeton « ${t.nom} » ?`,
      message: "L'outil qui l'utilise est refusé dès maintenant. Un jeton révoqué ne se réactive pas : il faudra en créer un nouveau.",
      confirmLabel: "Confirmer la révocation",
      danger: true,
    });
    if (!ok) return;
    setErr(null); setMsg(null);
    try { await api.post(`/integrations/tokens/${t.id}/revoquer`, {}); setMsg(`Jeton « ${t.nom} » révoqué.`); await load(); } catch (ex) { setErr(errorText(ex)); }
  };

  // Le serveur reste seul juge (role informatique) ; la confirmation evite un passage en souple par megarde.
  const changeMode = async (t) => {
    const versStrict = !t.mode_strict;
    if (!(await confirm(confirmationMode(t.nom, versStrict)))) return;
    setErr(null); setMsg(null);
    try {
      await api.put(`/integrations/tokens/${t.id}/mode`, { mode_strict: versStrict });
      setMsg(`Jeton « ${t.nom} » passe en mode ${cleMode(versStrict)}.`);
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  // Sens unique outil -> assistant : la personne choisit les roles qui pourront deleguer ; le serveur impose le mode strict.
  const exigerValidation = async (t) => {
    const bilan = bilanConversion(t.droits);
    if (!bilan.possible) { setMsg(null); setErr(CONVERSION_SANS_DROIT); return; }
    const choix = { roles: ["rh"] };
    const opts = confirmationUsage(t.nom, !t.mode_strict, bilan.perdus);
    const ok = await confirm({
      ...opts,
      details: (
        <fieldset className="k-groupe-cases">
          <legend>Personnes qui pourront confier une conversation à cet assistant :</legend>
          {ROLES_DELEGANTS.map(([r, l]) => (
            <label key={r} className="k-case">
              <input type="checkbox" defaultChecked={choix.roles.includes(r)}
                     onChange={(e) => { choix.roles = e.target.checked ? [...choix.roles, r] : choix.roles.filter((x) => x !== r); }} /> {l}
            </label>
          ))}
        </fieldset>
      ),
    });
    if (!ok) return;
    setErr(null); setMsg(null);
    if (!choix.roles.length) { setErr("Choisissez au moins un rôle autorisé à confier une conversation à cet assistant."); return; }
    try {
      await api.put(`/integrations/tokens/${t.id}/usage`, { usage: "assistant", roles_delegants: choix.roles });
      setMsg(`Jeton « ${t.nom} » : validation humaine exigée (assistant).`);
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  // Sens unique : restreindre seulement (externe -> local, adresses resserrees) ; le serveur refuse tout elargissement.
  const restreindreReseau = async (t) => {
    const choix = { hebergement: t.hebergement, ips: (t.ips_autorisees || []).join(", ") };
    const ok = await confirm({
      ...confirmationReseau(t.nom),
      details: (
        <div className="k-pile">
          <fieldset className="k-groupe-cases">
            <legend>Hébergement</legend>
            {["local", "externe"].map((h) => (
              <label key={h} className="k-case">
                <input type="radio" name={`hebergement-${t.id}`} defaultChecked={t.hebergement === h}
                       disabled={t.hebergement === "local" && h === "externe"} onChange={() => { choix.hebergement = h; }} />
                <span><strong>{HEBERGEMENTS[h].titre}</strong> : {HEBERGEMENTS[h].aide}</span>
              </label>
            ))}
          </fieldset>
          <label className="k-champ">Adresses autorisées
            <textarea rows={2} defaultValue={choix.ips} onChange={(e) => { choix.ips = e.target.value; }} />
          </label>
          <p className="k-aide">{AIDE_ADRESSES}</p>
        </div>
      ),
    });
    if (!ok) return;
    setErr(null); setMsg(null);
    try {
      await api.put(`/integrations/tokens/${t.id}/hebergement`, { hebergement: choix.hebergement, ips_autorisees: adressesDepuisTexte(choix.ips) });
      setMsg(`Jeton « ${t.nom} » : accès réseau restreint.`);
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const copy = async () => {
    try { await navigator.clipboard.writeText(secret.jeton); setCopied(true); } catch { setErr("Copie impossible : sélectionnez le jeton à la main."); }
  };
  const scope = (t) => (t.portee_globale ? "Toute l'organisation" : t.entites.map((id) => entites.find((e) => e.id === id)?.nom || "?").join(", "));

  const colonnes = [
    { cle: "nom", titre: "Nom" },
    { cle: "prefixe", titre: "Début", rendu: (t) => <span className="k-id">{t.prefixe}…</span> },
    { cle: "source", titre: "Système", rendu: (t) => <span className="k-id">{t.source}</span> },
    { cle: "droits", titre: "Droits", rendu: (t) => libelleDroits(t.droits) },
    { cle: "mode", titre: "Mode", rendu: (t) => (
      <div className="k-pile k-serre">
        <span title={MODES[cleMode(t.mode_strict)].aide}><BadgeStatut ton={tonMode(t.mode_strict)}>{cleMode(t.mode_strict)}</BadgeStatut></span>
        {t.actif && !(t.usage === "assistant" && t.mode_strict) && (
          <Bouton petit onClick={() => changeMode(t)}>{t.mode_strict ? "Passer en souple…" : "Passer en strict…"}</Bouton>
        )}
      </div>
    ) },
    { cle: "usage", titre: "Usage", rendu: (t) => (
      <div className="k-pile k-serre">
        <span title={USAGES[t.usage === "assistant" ? "assistant" : "outil"].aide}>
          <BadgeStatut ton={tonUsage(t.usage)}>{t.usage === "assistant" ? "assistant" : "outil"}</BadgeStatut>
        </span>
        {t.usage === "assistant"
          ? <span className="k-aide">délégué par : {libelleRoles(t.roles_delegants)}</span>
          : t.actif && <Bouton petit onClick={() => exigerValidation(t)}>Exiger la validation humaine…</Bouton>}
      </div>
    ) },
    { cle: "perimetre", titre: "Périmètre", rendu: scope },
    { cle: "hebergement", titre: "Hébergement", rendu: (t) => (
      <div className="k-pile k-serre">
        <span className="k-id k-coupe-mots">{libelleReseau(t)}</span>
        {t.actif && <Bouton petit onClick={() => restreindreReseau(t)}>Restreindre…</Bouton>}
      </div>
    ) },
    { cle: "expire_le", titre: "Expire le", rendu: (t) => formaterDate(t.expire_le) },
    { cle: "utilisation", titre: "Dernière utilisation", rendu: (t) => `${fmtDate(t.derniere_utilisation)}${t.utilisations ? ` (${t.utilisations})` : ""}` },
    { cle: "etat", titre: "État", rendu: (t) => { const e = etatJeton(t); return <BadgeStatut ton={e.ton}>{e.libelle}</BadgeStatut>; } },
    { cle: "actions", titre: "Action", classe: "k-actions", rendu: (t) => (
      t.actif ? <Bouton petit variante="danger-discret" aria-label={`Révoquer le jeton ${t.nom}`} onClick={() => revoke(t)}>Révoquer…</Bouton> : null
    ) },
  ];

  return (
    <>
      {secret && (
        <section className="card k-carte-secret" role="alert" aria-labelledby="titre-secret-jeton">
          <h3 id="titre-secret-jeton">Jeton « {secret.nom} »</h3>
          <p>Copiez-le maintenant : il ne sera <strong>plus jamais affiché</strong> (Kikan n'en garde que l'empreinte).</p>
          <p><code className="k-id k-coupe k-jeton">{secret.jeton}</code></p>
          <div className="k-rangee">
            <Bouton variante="principal" onClick={copy}>{copied ? "Copié" : "Copier"}</Bouton>
            <Bouton onClick={() => setSecret(null)}>J'ai noté le jeton, fermer</Bouton>
          </div>
        </section>
      )}

      <GroupeReglages titre="Jetons d'accès à l'API"
        aide={<>
          Un jeton permet à un outil externe (inventaire, script...) d'envoyer du matériel et des salariés vers Kikan par
          l'API <code>/api/v1</code>, sans compte humain. Droits et périmètre limités, expiration obligatoire, révocable à tout
          moment. L'API ne supprime jamais rien et ne crée pas de remises signées (voir docs/API.md).
        </>}>
        <form className="k-pile" onSubmit={create}>
          <div className="k-grille-form">
            <Champ libelle="Nom du jeton" value={form.nom} minLength={3} maxLength={60} required placeholder="ex. Inventaire GLPI"
                   onChange={(e) => setForm({ ...form, nom: e.target.value })} />
            <Champ libelle="Système d'origine (identifiant court)" value={form.source} pattern={MOTIF_SOURCE_JETON} required
                   onChange={(e) => setForm({ ...form, source: e.target.value })} />
            <Champ libelle={LIBELLE_DUREE} aide={AIDE_DUREE} type="number" min="1" max={DUREE_MAX_JOURS} value={form.jours}
                   onChange={(e) => setForm({ ...form, jours: e.target.value })} />
          </div>
          <fieldset className="k-groupe-cases" aria-describedby="aide-usage">
            <legend>Usage du jeton</legend>
            {["outil", "assistant"].map((u) => (
              <label key={u} className="k-case">
                <input type="radio" name="usage-jeton" checked={form.usage === u} onChange={() => setForm(formulairePourUsage(form, u))} />
                <span><strong>{USAGES[u].titre}</strong> : {USAGES[u].aide}</span>
              </label>
            ))}
            {assistant(form) && (
              <div className="k-retrait k-pile k-serre">
                <p className="k-aide">Personnes qui peuvent confier une conversation à cet assistant :</p>
                {ROLES_DELEGANTS.map(([r, l]) => (
                  <label key={r} className="k-case">
                    <input type="checkbox" checked={form.roles.includes(r)} onChange={() => toggle("roles", r)} /> {l}
                  </label>
                ))}
              </div>
            )}
            <p id="aide-usage" className="k-aide k-retrait">{assistant(form) ? AIDE_ASSISTANT : AIDE_SENS_UNIQUE}</p>
          </fieldset>
          <fieldset className="k-groupe-cases">
            <legend>Droits</legend>
            {DROITS_API.map(([k, l]) => (
              <label key={k} className="k-case">
                <input type="checkbox" checked={form.droits.includes(k)} onChange={() => toggle("droits", k)}
                       disabled={droitImpossible(k, form.usage)} aria-describedby={k === "referentiels_lecture" ? "aide-referentiels" : undefined} /> {libelleDroit(k, l, form.usage)}
              </label>
            ))}
            <p id="aide-referentiels" className="k-aide k-retrait">{AIDE_REFERENTIELS}</p>
          </fieldset>
          <fieldset className="k-groupe-cases" aria-describedby="aide-mode">
            <legend>Valeurs hors référentiel</legend>
            {["strict", "souple"].map((m) => (
              <label key={m} title={MODES[m].aide} className="k-case">
                <input type="radio" name="mode-jeton" checked={cleMode(assistant(form) || form.strict) === m}
                       disabled={assistant(form) && m === "souple"} onChange={() => setForm({ ...form, strict: m === "strict" })} />
                <span><strong>{MODES[m].titre}</strong> : {MODES[m].aide}{assistant(form) && m === "souple" ? ` (${SOUPLE_INTERDIT})` : ""}</span>
              </label>
            ))}
            <p id="aide-mode" className="k-aide k-retrait">{AIDE_MODIFICATION}</p>
          </fieldset>
          <fieldset className="k-groupe-cases">
            <legend>Hébergement</legend>
            {["externe", "local"].map((h) => (
              <label key={h} className="k-case">
                <input type="radio" name="hebergement-jeton" checked={form.hebergement === h} onChange={() => setForm({ ...form, hebergement: h })} />
                <span><strong>{HEBERGEMENTS[h].titre}</strong> : {HEBERGEMENTS[h].aide}</span>
              </label>
            ))}
            <label className="k-champ k-retrait">Adresses autorisées{form.hebergement === "local" ? " (obligatoire)" : " (facultatif)"}
              <input type="text" value={form.ips} maxLength={1000} placeholder="ex. 10.0.0.12, fd00::12"
                     required={form.hebergement === "local"} onChange={(e) => setForm({ ...form, ips: e.target.value })} />
            </label>
            <p className="k-aide k-retrait">{AIDE_ADRESSES}</p>
          </fieldset>
          <fieldset className="k-groupe-cases">
            <legend>Périmètre</legend>
            <label className="k-case">
              <input type="checkbox" checked={form.globale} onChange={(e) => setForm({ ...form, globale: e.target.checked })} />
              Toute l'organisation
            </label>
            {!form.globale && (
              <ul className="k-liste-cases k-colonnes-cases k-retrait">
                {entites.map((e) => (
                  <li key={e.id}>
                    <label className="k-case">
                      <input type="checkbox" checked={form.entites.includes(e.id)} onChange={() => toggle("entites", e.id)} /> {e.nom}
                    </label>
                  </li>
                ))}
              </ul>
            )}
          </fieldset>
          <div className="k-rangee"><Bouton type="submit" variante="principal" disabled={!creationPossible(form)}>Créer le jeton</Bouton></div>
        </form>
      </GroupeReglages>

      <GroupeReglages titre="Jetons existants">
        <Tableau legende="Jetons d'accès à l'API" legendeMasquee colonnes={colonnes} lignes={tokens} empilable vide="Aucun jeton." />
        <p className="k-aide">{AIDE_SENS_UNIQUE}</p>
      </GroupeReglages>
    </>
  );
}

function TicketsSettings({ setErr, setMsg }) {
  const [cfg, setCfg] = useState({
    cloture_auto_jours: 7,
    delais_cibles_heures: { critique: 4, haute: 24, moyenne: 72, faible: 120 },
    pj_taille_max_mio: 5,
    pj_plafond_global_mio: 2048,
  });
  const [natures, setNatures] = useState([]);
  const [nouvelle, setNouvelle] = useState({ code: "", libelle: "", signale_securite: false, ordre: 90 });

  const load = async () => {
    const [p, n] = await Promise.all([api.get("/parametres/tickets"), api.get("/tickets/natures?inclure_inactives=true")]);
    setCfg(p);
    setNatures(n || []);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);

  const saveCfg = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      const r = await api.put("/parametres/tickets", {
        cloture_auto_jours: Number(cfg.cloture_auto_jours),
        delais_cibles_heures: Object.fromEntries(
          Object.entries(cfg.delais_cibles_heures).map(([k, v]) => [k, Number(v)])
        ),
        pj_taille_max_mio: Number(cfg.pj_taille_max_mio ?? 5),
        pj_plafond_global_mio: Number(cfg.pj_plafond_global_mio ?? 2048),
      });
      setCfg(r);
      setMsg("Paramètres tickets enregistrés.");
    } catch (e2) { setErr(errorText(e2)); }
  };

  const toggleNature = async (n, patch) => {
    setErr(null); setMsg(null);
    try {
      await api.put(`/tickets/natures/${n.id}`, patch);
      await load();
      setMsg("Nature mise à jour.");
    } catch (e2) { setErr(errorText(e2)); }
  };

  const addNature = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      await api.post("/tickets/natures", { ...nouvelle, ordre: Number(nouvelle.ordre) });
      setNouvelle({ code: "", libelle: "", signale_securite: false, ordre: 90 });
      await load();
      setMsg("Nature ajoutée.");
    } catch (e2) { setErr(errorText(e2)); }
  };

  const colonnesNatures = [
    { cle: "code", titre: "Code", rendu: (n) => <span className="k-id">{n.code}</span> },
    { cle: "libelle", titre: "Libellé" },
    { cle: "securite", titre: "Auto-sécurité", rendu: (n) => (
      <input type="checkbox" className="k-coche" aria-label={`Auto-sécurité : ${n.libelle}`} checked={n.signale_securite}
             onChange={(e) => toggleNature(n, { signale_securite: e.target.checked })} />
    ) },
    { cle: "actif", titre: "Actif", rendu: (n) => (
      <input type="checkbox" className="k-coche" aria-label={`Actif : ${n.libelle}`} checked={n.actif} onChange={(e) => toggleNature(n, { actif: e.target.checked })} />
    ) },
  ];

  return (
    <>
      <GroupeReglages titre="Clôture automatique et délais cibles indicatifs"
        aide="Les délais cibles sont en heures calendaires (indicatifs). La clôture automatique (0 = désactivée) ne s'applique jamais aux tickets de sécurité.">
        <form className="k-grille-form" onSubmit={saveCfg}>
          <Champ libelle="Clôture automatique après résolution (jours, 0 = désactivée)" type="number" min="0" max="90" value={cfg.cloture_auto_jours}
                 onChange={(e) => setCfg({ ...cfg, cloture_auto_jours: e.target.value })} />
          <Champ libelle="Taille max par pièce jointe (1 à 10 Mio)" type="number" min="1" max="10" value={cfg.pj_taille_max_mio ?? 5}
                 onChange={(e) => setCfg({ ...cfg, pj_taille_max_mio: e.target.value })} />
          <Champ libelle="Plafond global pièces jointes (Mio sur /archive)" type="number" min="10" max="51200" value={cfg.pj_plafond_global_mio ?? 2048}
                 onChange={(e) => setCfg({ ...cfg, pj_plafond_global_mio: e.target.value })} />
          <div />
          {["critique", "haute", "moyenne", "faible"].map((c) => (
            <Champ key={c} libelle={`Délai cible ${c} (heures)`} type="number" min="1" max="720" value={cfg.delais_cibles_heures[c] ?? ""}
                   onChange={(e) => setCfg({ ...cfg, delais_cibles_heures: { ...cfg.delais_cibles_heures, [c]: e.target.value } })} />
          ))}
          <div className="k-rangee k-pleine"><Bouton type="submit" variante="principal">Enregistrer</Bouton></div>
        </form>
      </GroupeReglages>

      <GroupeReglages titre="Catalogue des natures de tickets">
        <Tableau legende="Natures de tickets" legendeMasquee colonnes={colonnesNatures} lignes={natures} empilable vide="Aucune nature." />
        <form className="k-grille-form k-espace-haut" onSubmit={addNature}>
          <Champ libelle="Nouveau code (snake_case)" value={nouvelle.code} onChange={(e) => setNouvelle({ ...nouvelle, code: e.target.value })} placeholder="ex: telephonie" required />
          <Champ libelle="Libellé" value={nouvelle.libelle} onChange={(e) => setNouvelle({ ...nouvelle, libelle: e.target.value })} placeholder="Téléphonie" required />
          <label className="k-case k-pleine">
            <input type="checkbox" checked={nouvelle.signale_securite} onChange={(e) => setNouvelle({ ...nouvelle, signale_securite: e.target.checked })} />
            <span>Coche le signalement de sécurité d'office</span>
          </label>
          <div className="k-rangee k-pleine"><Bouton type="submit">Ajouter la nature</Bouton></div>
        </form>
      </GroupeReglages>
    </>
  );
}

// Integrations : connecteur GLPI et jetons d'API.
function Integrations({ setErr, setMsg }) {
  return (
    <>
      <Glpi setErr={setErr} setMsg={setMsg} />
      <JetonsApi setErr={setErr} setMsg={setMsg} />
    </>
  );
}

// Contenu de chaque section ; cle = parametre d'adresse ?onglet=.
function ContenuSection({ cle, setErr, setMsg }) {
  const p = { setErr, setMsg };
  switch (cle) {
    case "types":
      return <ListEditor kind="types" label="Type" {...p}
        help="Types proposés dans le formulaire matériel. La liste s'enrichit aussi à la saisie et à l'import ; renommer un type met à jour tout le matériel concerné." />;
    case "categories-besoin":
      return (
        <>
          <ListEditor kind="categories-besoin" label="Catégorie" {...p}
            help="Cases à cocher du formulaire d'entrée (souhaits des RH) et menus de la page Besoins (informatique). Une catégorie décrit un usage (ex. PC portable avec pavé numérique, Smartphone Apple), jamais une marque ni un modèle : l'informatique choisit le matériel précis à la remise. Désactiver une catégorie la retire des choix sans toucher aux besoins existants." />
          <Gammes {...p} />
        </>
      );
    case "services":
      return <ListEditor kind="services" label="Service" {...p}
        help="Services proposés dans la fiche salarié (liste commune à toutes les entités). Renommer un service met à jour toutes les fiches concernées." />;
    case "postes": return <ParametresPostes {...p} />;
    case "apparence": return <Apparence {...p} />;
    case "couts": return <Couts {...p} />;
    case "marques": return <MergeTool {...p} />;
    case "tickets": return <TicketsSettings {...p} />;
    case "revue-acces": return <ParametresRevue {...p} />;
    case "pdf": return <PdfTemplate {...p} />;
    case "mail": return <Courriel {...p} />;
    case "integrations": return <Integrations {...p} />;
    case "auth": return <AuthSso {...p} />;
    case "etat": return <Etat setErr={setErr} />;
    default: return null;
  }
}

// Parametrage en « reglages » (charte Clarte) : liste des sections a gauche (au-dessus sous 760 px), section choisie a droite.
// La section vient de l'adresse (?onglet=), que la palette et les liens d'autres ecrans visent.
export default function Parametres() {
  const { search } = useLocation();
  const tab = sectionDeAdresse(search);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const effacer = () => { setErr(null); setMsg(null); };

  return (
    <div>
      <div className="k-entete-page"><h1>Paramétrage</h1></div>
      <Feedback err={err} msg={msg} />
      <div className="k-reglages">
        <nav className="k-reglages-liste" aria-label="Sections du paramétrage">
          <ul>
            {SECTIONS_PARAMETRAGE.map(([k, label]) => (
              <li key={k}>
                <Link to={adresseSection(k)} aria-current={tab === k ? "page" : undefined} onClick={effacer}>{label}</Link>
              </li>
            ))}
          </ul>
        </nav>
        <div className="k-reglages-contenu">
          <h2 className="k-titre-section">{libelleSection(tab)}</h2>
          <ContenuSection key={tab} cle={tab} setErr={setErr} setMsg={setMsg} />
        </div>
      </div>
    </div>
  );
}
