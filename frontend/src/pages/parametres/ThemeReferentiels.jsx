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
import { Donnee } from "../../donnee.js";
import { formaterMontant } from "../../format.js";
import { t, tn } from "../../i18n.js";
import ParametresPostes from "../ParametresPostes.jsx";

// Theme « Referentiels metier » : les listes que Kikan propose partout (types, categories de besoin et leurs gammes,
// services), le referentiel des postes, les couts de remplacement et le regroupement des variantes de marque et de modele.


// Liste de parametrage (types d'actifs, categories-besoin, services) : ajout, renommage, activation, suppression protegee.
function ListEditor({ kind, setErr, setMsg }) {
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
      setMsg(t(`parametrage.liste.${kind}.msg_ajoute`));
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  // Renvoie { texte, champ } en cas d'erreur, ou null si l'enregistrement a reussi.
  const save = async (item, patch) => {
    setErr(null); setMsg(null);
    try {
      const r = await api.put(`/parametres/${kind}/${item.id}`, { nom: item.nom, actif: item.actif, ...patch });
      if (r.mis_a_jour) setMsg(tn("parametrage.liste.msg_renomme", r.mis_a_jour));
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
    if (!(await demanderSuppression({ quoi: t("parametrage.liste.supprimer_quoi", { nom: item.nom }), elements: [{ cle: item.id, libelle: item.nom }] }))) return;
    try { await api.del(`/parametres/${kind}/${item.id}`); setMsg(t("parametrage.liste.msg_supprime", { nom: item.nom })); load(); } catch (ex) { setErr(errorText(ex)); }
  };

  const colonnes = [
    { cle: "nom", titre: t("parametrage.liste.col_nom"), rendu: (it) => <Donnee>{it.nom}</Donnee> },
    { cle: "actif", titre: t("parametrage.liste.col_actif"), rendu: (it) => (
      <input type="checkbox" className="k-coche" aria-label={t("parametrage.liste.actif_aria", { nom: it.nom })} checked={it.actif} onChange={(e) => basculerActif(it, e.target.checked)} />
    ) },
    { cle: "utilise", titre: t("parametrage.liste.col_utilise"), classe: "k-nombre" },
    { cle: "actions", titre: t("parametrage.liste.col_actions"), classe: "k-actions", rendu: (it) => (
      <div className="k-rangee">
        <Bouton petit aria-label={t("parametrage.liste.renommer_aria", { nom: it.nom })} onClick={() => { setErrFeuille(null); setRenomme({ item: it, nom: it.nom }); }}>{t("parametrage.liste.renommer_btn")}</Bouton>
        <Bouton petit variante="danger-discret" aria-label={t("parametrage.liste.supprimer_aria", { nom: it.nom })} onClick={() => remove(it)}>{t("parametrage.liste.supprimer_btn")}</Bouton>
      </div>
    ) },
  ];

  return (
    <CarteParametre titre={t(`parametrage.liste.${kind}.titre`)} aide={t(`parametrage.liste.${kind}.aide`)}>
      <form className="k-ligne-ajout" onSubmit={add}>
        <Champ libelle={t(`parametrage.liste.${kind}.nouveau`)} value={nom} maxLength={100} onChange={(e) => setNom(e.target.value)} required />
        <Bouton type="submit" variante="principal">{t("commun.ajouter")}</Bouton>
      </form>
      <Tableau legende={t(`parametrage.liste.${kind}.legende`)} legendeMasquee colonnes={colonnes} lignes={items} empilable
               vide={t("parametrage.liste.vide")} />
      <Feuille ouverte={!!renomme} onFermer={() => setRenomme(null)} titre={renomme ? t("parametrage.liste.feuille_titre", { nom: renomme.item.nom }) : ""}>
        {renomme && (
          <form className="k-formulaire" onSubmit={renommer}>
            <Champ libelle={t("parametrage.liste.nouveau_nom")} value={renomme.nom} maxLength={100} required onChange={(e) => setRenomme({ ...renomme, nom: e.target.value })}
                   aide={t("parametrage.liste.nouveau_nom_aide")} />
            {errFeuille && <p className="k-msg-erreur" role="alert">{`! ${errFeuille}`}</p>}
            <div className="k-rangee fin">
              <Bouton onClick={() => setRenomme(null)}>{t("commun.annuler")}</Bouton>
              <Bouton type="submit" variante="principal" raccourci={t("parametrage.raccourci.enregistrer")}>{t("commun.enregistrer")}</Bouton>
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
      setMsg(tn("parametrage.gammes.msg_enregistrees", modifiees.length));
      load();
    } catch (ex) {
      setErr(errorText(ex));
      // Boucle interrompue : les categories deja parties le restent. On relit l'etat du serveur et on le dit.
      if (faites) {
        setMsg(t("parametrage.gammes.msg_partiel", {
          faites: tn("parametrage.gammes.nb_categories", faites),
          total: modifiees.length,
        }));
      }
      load();
    }
  };
  const annuler = () => {
    setErr(null);
    setSaisie(Object.fromEntries(cats.map((c) => [c.id, texte(c)])));
  };
  const colonnes = [
    { cle: "nom", titre: t("parametrage.gammes.col_categorie"), rendu: (c) => <><Donnee>{c.nom}</Donnee>{!c.actif && <span className="muted">{t("parametrage.gammes.desactivee")}</span>}</> },
    { cle: "gammes", titre: t("parametrage.gammes.col_gammes"), rendu: (c) => (
      <input className="k-saisie" aria-label={t("parametrage.gammes.saisie_aria", { nom: c.nom })} value={saisie[c.id] ?? ""} maxLength={300} placeholder={t("parametrage.gammes.placeholder")}
             onChange={(e) => setSaisie({ ...saisie, [c.id]: e.target.value })} />
    ) },
  ];
  return (
    <CarteParametre titre={t("parametrage.gammes.titre")}
      aide={<>
        {t("parametrage.gammes.aide_avant")}<i>{t("parametrage.gammes.aide_ex1")}</i>{t("parametrage.gammes.aide_milieu")}<i>{t("parametrage.gammes.aide_ex2")}</i>{t("parametrage.gammes.aide_apres")}
      </>}
      modifie={modifiees.length > 0} onEnregistrer={save} onAnnuler={annuler}>
      <Tableau legende={t("parametrage.gammes.legende")} legendeMasquee colonnes={colonnes} lignes={cats} empilable vide={t("parametrage.gammes.vide")} />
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

  const load = () => {
    api.get("/parametres/couts").then(setCouts).catch((e) => setErr(errorText(e)));
    api.get("/parametres/types").then((ty) => setTypes(ty.filter((x) => x.actif))).catch(() => {});
  };
  useEffect(() => { load(); }, []);

  const save = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      await api.put("/parametres/couts", { type: f.type, marque: f.marque || null, modele: f.modele || null, montant: f.montant });
      setMsg(t("parametrage.couts.msg_enregistre"));
      setF({ ...vide, type: f.type });
      load();
    } catch (ex) { setErr(errorText(ex)); }
  };
  const libelleCout = (c) => (c.modele ? `${c.type} : ${c.marque} ${c.modele}` : c.type);
  const remove = async (c) => {
    setErr(null); setMsg(null);
    if (!(await demanderSuppression({ quoi: t("parametrage.couts.supprimer_quoi"), elements: [{ cle: c.id, libelle: libelleCout(c), detail: formaterMontant(c.montant) }] }))) return;
    try { await api.del(`/parametres/couts/${c.id}`); setMsg(t("parametrage.couts.msg_supprime")); load(); } catch (ex) { setErr(errorText(ex)); }
  };
  const sansCout = types.filter((ty) => ty.utilise > 0 && !couts.some((c) => !c.modele && c.type.toLowerCase() === ty.nom.toLowerCase()));

  const colonnes = [
    { cle: "type", titre: t("parametrage.couts.col_type"), rendu: (c) => <Donnee>{c.type}</Donnee> },
    { cle: "exception", titre: t("parametrage.couts.col_exception"), rendu: (c) => (c.modele ? <Donnee>{`${c.marque} ${c.modele}`}</Donnee> : <span className="muted">{t("parametrage.couts.tout_le_type")}</span>) },
    { cle: "montant", titre: t("parametrage.couts.col_montant"), classe: "k-nombre", rendu: (c) => formaterMontant(c.montant) },
    { cle: "utilise", titre: t("parametrage.couts.col_materiels"), classe: "k-nombre" },
    { cle: "actions", titre: t("parametrage.couts.col_action"), classe: "k-actions", rendu: (c) => (
      <Bouton petit variante="danger-discret" aria-label={t("parametrage.couts.supprimer_aria", { libelle: libelleCout(c) })} onClick={() => remove(c)}>{t("parametrage.couts.supprimer_btn")}</Bouton>
    ) },
  ];

  return (
    <CarteParametre titre={t("parametrage.couts.titre")} aide={t("parametrage.couts.aide")}>
      <form className="k-ligne-ajout" onSubmit={save}>
        <Champ libelle={t("parametrage.couts.champ_type")} element="select" value={f.type} onChange={(e) => setF({ ...f, type: e.target.value })} required>
          <option value="">{t("parametrage.couts.choisir")}</option>
          {types.map((ty) => <option key={ty.id} value={ty.nom}>{ty.nom}</option>)}
        </Champ>
        <Champ libelle={t("parametrage.couts.champ_marque")} value={f.marque} maxLength={100} onChange={(e) => setF({ ...f, marque: e.target.value })} />
        <Champ libelle={t("parametrage.couts.champ_modele")} value={f.modele} maxLength={100} onChange={(e) => setF({ ...f, modele: e.target.value })} />
        <Champ libelle={t("parametrage.couts.champ_montant")} type="number" min="0" max="1000000" step="0.01" value={f.montant}
               onChange={(e) => setF({ ...f, montant: e.target.value })} required />
        <Bouton type="submit" variante="principal">{t("commun.enregistrer")}</Bouton>
      </form>
      {sansCout.length > 0 && (
        <p className="k-encadre attention">{t("parametrage.couts.sans_cout", { types: sansCout.map((ty) => ty.nom).join(", ") })}</p>
      )}
      <Tableau legende={t("parametrage.couts.legende")} legendeMasquee colonnes={colonnes} lignes={couts} empilable vide={t("parametrage.couts.vide")} />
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
      setMsg(tn("parametrage.fusion.msg_terminee", r.materiels, { cible: r.cible }));
      setPicked([]); setCible(""); setApercu(null);
      if (mode === "marques") loadMarques(); else loadRows();
    } catch (ex) { setErr(errorText(ex)); }
  };
  const fusionner = async () => {
    const ok = await confirm({
      title: t("parametrage.fusion.confirmer_titre", { valeurs: tn("parametrage.fusion.nb_valeurs", picked.length), cible: apercu.cible }),
      message: tn("parametrage.fusion.confirmer_message", apercu.materiels),
      confirmLabel: tn("parametrage.fusion.confirmer_btn", apercu.materiels),
    });
    if (ok) run(false);
  };

  const colonnes = [
    { cle: "nom", titre: mode === "marques" ? t("parametrage.fusion.col_marque") : t("parametrage.fusion.col_modele"), rendu: (r) => <Donnee>{r.nom}</Donnee> },
    { cle: "count", titre: t("parametrage.fusion.col_materiels"), classe: "k-nombre" },
  ];
  const choisis = new Set(picked);

  return (
    <CarteParametre titre={t("parametrage.fusion.titre")} aide={t("parametrage.fusion.aide")}>
      <div className="k-rangee k-marge-bas">
        <Segmente libelle={t("parametrage.fusion.segmente_libelle")} options={[["marques", t("parametrage.fusion.marques")], ["modeles", t("parametrage.fusion.modeles")]]} valeur={mode} onChange={changerMode} />
        {mode === "modeles" && (
          <Champ libelle={t("parametrage.fusion.champ_marque")} element="select" value={marque} onChange={(e) => setMarque(e.target.value)}>
            <option value="">{t("parametrage.fusion.choisir_marque")}</option>
            {marques.map((m) => <option key={m.nom} value={m.nom}>{m.nom} ({m.count})</option>)}
          </Champ>
        )}
      </div>

      {suspects.length > 0 && (
        <div className="k-encadre attention k-encadre-liste">
          <strong>{t("parametrage.fusion.variantes_probables")}</strong>
          <ul className="k-liste-nue">
            {suspects.map((g) => (
              <li key={g.map((x) => x.nom).join("|")} className="k-rangee">
                <span><Donnee>{g.map((x) => `${x.nom} (${x.count})`).join("  /  ")}</Donnee></span>
                <Bouton petit onClick={() => select(g)}>{t("parametrage.fusion.selectionner")}</Bouton>
              </li>
            ))}
          </ul>
        </div>
      )}

      <Tableau legende={mode === "marques" ? t("parametrage.fusion.marques") : t("parametrage.fusion.modeles")} colonnes={colonnes} lignes={rows} cleLigne={(r) => r.nom}
               vide={mode === "modeles" && !marque ? t("parametrage.fusion.vide_choisir_marque") : t("parametrage.fusion.vide_aucune")}
               selection={{
                 choisis,
                 basculer: (r) => toggle(r.nom),
                 cocherTout: (valeur) => { setPicked(valeur ? rows.map((r) => r.nom) : []); setApercu(null); },
                 libelle: (r) => r.nom,
               }} />

      {picked.length > 0 && (
        <div className="k-pile k-espace-haut">
          <Champ className="k-champ-moyen" libelle={t("parametrage.fusion.nom_retenu")} value={cible} maxLength={100} onChange={(e) => { setCible(e.target.value); setApercu(null); }} />
          <div className="k-rangee">
            <Bouton disabled={!cible.trim()} onClick={() => run(true)}>{t("parametrage.fusion.apercu_btn")}</Bouton>
            {apercu && <Bouton variante="principal" onClick={fusionner}>{t("parametrage.fusion.fusionner_btn")}</Bouton>}
          </div>
          {apercu && (
            <p className="muted">
              {tn("parametrage.fusion.apercu_avant", picked.length)}<b><Donnee>{apercu.cible}</Donnee></b>{tn("parametrage.fusion.apercu_apres", apercu.materiels)}
            </p>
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
      return <ListEditor kind="types" {...p} />;
    case "categories-besoin":
      return (
        <>
          <ListEditor kind="categories-besoin" {...p} />
          <Gammes {...p} />
        </>
      );
    case "services":
      return <ListEditor kind="services" {...p} />;
    case "postes": return <ParametresPostes {...p} />;
    case "couts": return <Couts {...p} />;
    case "marques": return <MergeTool {...p} />;
    default: return null;
  }
}
