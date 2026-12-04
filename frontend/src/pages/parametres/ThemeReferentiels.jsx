/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Mistral, Mistral AI).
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
import { api, champErreur, errorText } from "../../api.js";
import { useConfirm } from "../../components/ConfirmDialog.jsx";
import { useFocusErreur } from "../../components/State.jsx";
import CarteParametre from "../../components/parametres/CarteParametre.jsx";
import { useDialogueSuppression } from "../../components/charte/DialogueSuppression.jsx";
import Bouton from "../../components/charte/Bouton.jsx";
import Champ from "../../components/charte/Champ.jsx";
import Feuille from "../../components/charte/Feuille.jsx";
import Segmente from "../../components/charte/Segmente.jsx";
import Tableau from "../../components/charte/Tableau.jsx";
import { compter, pluriel } from "../../format.js";
import ParametresPostes from "../ParametresPostes.jsx";

// Theme « Referentiels metier » : les listes que Kikan propose partout (types, categories de besoin et leurs gammes,
// services), le referentiel des postes, les couts de remplacement et le regroupement des variantes de marque et de modele.


// Liste de parametrage (types d'actifs, services) : ajout, renommage, activation, suppression protegee.
function ListEditor({ kind, label, help, setErr, setMsg }) {
  const demanderSuppression = useDialogueSuppression();
  const [items, setItems] = useState([]);
  const [nom, setNom] = useState("");
  const [renomme, setRenomme] = useState(null);   // { item, nom } : element renomme dans la feuille
  const [errFeuille, setErrFeuille] = useState(null);
  const [champErr, setChampErr] = useState(null);
  useFocusErreur(errFeuille, champErr);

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

  // Renvoie { texte, champ } en cas d'erreur, ou null si l'enregistrement a reussi.
  const save = async (item, patch) => {
    setErr(null); setMsg(null);
    try {
      const r = await api.put(`/parametres/${kind}/${item.id}`, { nom: item.nom, actif: item.actif, ...patch });
      if (r.mis_a_jour) setMsg(`Renommé : ${compter(r.mis_a_jour, "fiche")} ${pluriel(r.mis_a_jour, "mise")} à jour.`);
      load();
      return null;
    } catch (ex) { return { texte: errorText(ex), champ: champErreur(ex) }; }
  };

  const basculerActif = async (item, actif) => {
    const erreur = await save(item, { actif });
    if (erreur) setErr(erreur.texte);
  };

  const renommer = async (e) => {
    e.preventDefault();
    const erreur = await save(renomme.item, { nom: renomme.nom });
    if (erreur) { setErrFeuille(erreur.texte); setChampErr(erreur.champ); } else setRenomme(null);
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
    <CarteParametre titre={`Liste des ${label.toLowerCase()}s`} aide={help}>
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
    </CarteParametre>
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
  const texte = (c) => (c.gammes || []).join(", ");
  const modifiees = cats.filter((c) => (saisie[c.id] ?? "") !== texte(c));
  const save = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    let faites = 0;
    try {
      for (const c of modifiees) {
        const gammes = saisie[c.id].split(",").map((g) => g.trim()).filter(Boolean);
        await api.put(`/parametres/categories-besoin/${c.id}/gammes`, { gammes });
        faites += 1;
      }
      setMsg(`Gammes enregistrées : ${compter(modifiees.length, "catégorie")}.`);
      load();
    } catch (ex) {
      setErr(errorText(ex));
      // Boucle interrompue : les categories deja parties le restent. On relit l'etat du serveur et on le dit.
      if (faites) setMsg(`Enregistré en partie : ${compter(faites, "catégorie")} sur ${modifiees.length}, liste rechargée.`);
      load();
    }
  };
  const annuler = () => {
    setErr(null);
    setSaisie(Object.fromEntries(cats.map((c) => [c.id, texte(c)])));
  };
  const colonnes = [
    { cle: "nom", titre: "Catégorie", rendu: (c) => <>{c.nom}{!c.actif && <span className="muted"> (désactivée)</span>}</> },
    { cle: "gammes", titre: "Gammes", rendu: (c) => (
      <input className="k-saisie" aria-label={`Gammes pour ${c.nom}`} value={saisie[c.id] ?? ""} maxLength={300} placeholder="ex. Normal, Pro, XL"
             onChange={(e) => setSaisie({ ...saisie, [c.id]: e.target.value })} />
    ) },
  ];
  return (
    <CarteParametre titre="Gammes proposées aux RH"
      aide={<>
        Quand les RH cochent une catégorie à l'arrivée d'un salarié, elles peuvent préciser une gamme parmi celles-ci (10 au plus par catégorie,
        séparées par des virgules). Exemples : <i>Normal, Pro, XL</i> pour un smartphone Apple ; <i>Standard, Haut de gamme</i> pour un PC portable.
        Laisser vide : aucune gamme n'est proposée.
      </>}
      modifie={modifiees.length > 0} onEnregistrer={save} onAnnuler={annuler}>
      <Tableau legende="Gammes par catégorie" legendeMasquee colonnes={colonnes} lignes={cats} empilable vide="Aucune catégorie." />
    </CarteParametre>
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
    <CarteParametre titre="Coûts de remplacement estimés"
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
    </CarteParametre>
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
    <CarteParametre titre="Regrouper des variantes"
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
    </CarteParametre>
  );
}

// Contenu du theme pour une section ; cle = parametre d'adresse ?onglet=.
export default function ThemeReferentiels({ cle, setErr, setMsg }) {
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
    case "couts": return <Couts {...p} />;
    case "marques": return <MergeTool {...p} />;
    default: return null;
  }
}
