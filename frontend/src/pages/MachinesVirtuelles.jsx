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

import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { api, errorText } from "../api.js";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import ImportVm from "../components/ImportVm.jsx";
import { Feedback } from "../components/Notifications.jsx";
import Pagination from "../components/Pagination.jsx";
import { Empty, Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import { useDialogueSuppression } from "../components/charte/DialogueSuppression.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Onglets from "../components/charte/Onglets.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { formaterDateHeure } from "../format.js";
import { t, tn } from "../i18n.js";
import { fold, memoriserTaille, paginer, tailleMemorisee, tailleParDefaut } from "../tableau.js";
import { memoire } from "../vmImport.js";

const TONS_ETAT = { marche: "ok", arret: "neutre", suspendue: "attention", inconnu: "neutre" };
const libelleType = (genre) => t(`materiel.vm.type_${genre}`);
const libelleEtat = (etat) => t(`materiel.vm.etat_${etat}`);
const Presence = ({ vm }) => (vm.disparue_le
  ? <BadgeStatut ton="attention">{t("materiel.vm.disparue_depuis", { date: formaterDateHeure(vm.disparue_le) })}</BadgeStatut>
  : <BadgeStatut ton="ok">{t("materiel.vm.presente")}</BadgeStatut>);

// Inventaire des machines virtuelles (informatique) : sources, liste filtrable et fiche avec sa note. Les machines ne se
// saisissent pas ici : elles viennent d'un import.
export default function MachinesVirtuelles() {
  const demanderSuppression = useDialogueSuppression();
  const confirmer = useConfirm();
  const noteModifiee = useRef(false);
  const [machines, setMachines] = useState(null);
  const [sources, setSources] = useState([]);
  const [recherche, setRecherche] = useState("");
  const [source, setSource] = useState("");
  const [presence, setPresence] = useState("");
  const [page, setPage] = useState(1);
  const [taille, setTaille] = useState(() => tailleMemorisee() ?? tailleParDefaut());
  const [fiche, setFiche] = useState(null);
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const [vue, setVue] = useState("liste");
  const [conservation, setConservation] = useState("");
  const conservationEnregistree = useRef(0);

  const charger = () => Promise.all([api.get("/vm"), api.get("/vm/sources")])
    .then(([liste, listeSources]) => { setMachines(liste); setSources(listeSources); })
    .catch((e) => { setErr(errorText(e)); setMachines((x) => x ?? []); });
  useEffect(() => {
    charger();
    api.get("/vm/reglages").then((r) => { setConservation(String(r.mois)); conservationEnregistree.current = r.mois; })
      .catch((e) => setErr(errorText(e)));
  }, []);

  const enregistrerConservation = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    const mois = Number(conservation);
    // Raccourcir efface des machines et leurs notes à la purge suivante.
    if (mois < conservationEnregistree.current && !(await confirmer({
      title: t("materiel.vm.baisse_titre"), message: t("materiel.vm.baisse_message", { mois }),
      confirmLabel: t("materiel.vm.baisse_confirmer"), danger: true,
    }))) return;
    try {
      await api.put("/vm/reglages", { mois });
      conservationEnregistree.current = mois;
      setMsg(t("materiel.vm.msg_conservation"));
    } catch (ex) { setErr(errorText(ex)); }
  };

  const apresImport = async ({ compte }) => {
    setVue("liste"); setErr(null); setPage(1);
    setMsg(t("materiel.vm.msg_import", { nouvelles: compte.nouvelles, modifiees: compte.modifiees, disparues: compte.disparues }));
    await charger();
  };

  const filtrees = useMemo(() => {
    const q = fold(recherche.trim());
    return (machines || []).filter((vm) => (!source || vm.source_id === Number(source))
      && (!presence || Boolean(vm.disparue_le) === (presence === "disparues"))
      && (!q || [vm.nom, vm.systeme, vm.hote, vm.grappe].some((v) => fold(v).includes(q))));
  }, [machines, recherche, source, presence]);
  const pag = paginer(filtrees, page, taille);
  const filtrer = (changer) => (e) => { changer(e.target.value); setPage(1); };

  const ouvrir = async (vm) => {
    setErr(null); setMsg(null);
    noteModifiee.current = false;
    try { setFiche(await api.get(`/vm/${vm.id}`)); } catch (e) { setErr(errorText(e)); }
  };

  // Echap et « Fermer » : une note saisie ne se perd jamais sans accord.
  const fermerFiche = async () => {
    if (noteModifiee.current && !(await confirmer({
      title: t("materiel.vm.abandon_titre"), message: t("materiel.vm.abandon_message"),
      confirmLabel: t("materiel.vm.abandon_confirmer"), danger: true,
    }))) return;
    setFiche(null);
  };

  const supprimer = async ({ quoi, element, consequence, chemin, succes }) => {
    setErr(null); setMsg(null);
    if (!(await demanderSuppression({ quoi, elements: [element], consequence }))) return;
    try {
      await api.del(chemin);
      setFiche(null); setSource(""); setMsg(succes);
      await charger();
    } catch (e) { setFiche(null); setErr(errorText(e)); }
  };

  const supprimerSource = (s) => supprimer({
    quoi: t("materiel.vm.supprimer_source"), element: { cle: s.id, libelle: s.nom },
    consequence: tn("materiel.vm.consequence_source", s.nb_vm),
    chemin: `/vm/sources/${s.id}`, succes: t("materiel.vm.msg_source_supprimee"),
  });
  const supprimerVm = (vm) => supprimer({
    quoi: t("materiel.vm.supprimer_vm"), element: { cle: vm.id, libelle: vm.nom, detail: vm.source_nom },
    consequence: t("materiel.vm.consequence_vm"), chemin: `/vm/${vm.id}`, succes: t("materiel.vm.msg_vm_supprimee"),
  });

  const colonnes = [
    { cle: "nom", titre: t("materiel.vm.col_nom") },
    { cle: "genre", titre: t("materiel.vm.col_type"), rendu: (x) => libelleType(x.genre) },
    { cle: "etat", titre: t("materiel.vm.col_etat"), rendu: (x) => <BadgeStatut ton={TONS_ETAT[x.etat]}>{libelleEtat(x.etat)}</BadgeStatut> },
    { cle: "systeme", titre: t("materiel.vm.col_systeme"), rendu: (x) => x.systeme || "-" },
    { cle: "vcpu", titre: t("materiel.vm.col_vcpu"), rendu: (x) => x.vcpu ?? "-" },
    { cle: "ram_mo", titre: t("materiel.vm.col_ram"), rendu: (x) => memoire(x.ram_mo) },
    { cle: "source_nom", titre: t("materiel.vm.col_source") },
    { cle: "disparue_le", titre: t("materiel.vm.filtre_presence"), rendu: (x) => <Presence vm={x} /> },
  ];
  const colonnesSources = [
    { cle: "nom", titre: t("materiel.vm.col_source") },
    { cle: "nb_vm", titre: t("materiel.vm.col_nb") },
    { cle: "nb_disparues", titre: t("materiel.vm.col_disparues") },
    { cle: "actions", titre: t("materiel.vm.col_actions"), classe: "k-actions", rendu: (s) => (
      <Bouton petit variante="danger-discret" aria-label={t("materiel.vm.supprimer_source_aria", { nom: s.nom })}
              onClick={() => supprimerSource(s)}>{t("materiel.vm.supprimer")}</Bouton>
    ) },
  ];

  return (
    <div>
      <div className="k-entete-page"><h1>{t("materiel.vm.titre")}</h1></div>
      <Feedback err={err} msg={msg} />
      <Onglets libelle={t("materiel.vm.onglets")} idPrefix="vm" valeur={vue} onChange={setVue}
               options={[["liste", t("materiel.vm.onglet_liste")], ["import", t("materiel.vm.onglet_import")]]} />
      <div role="tabpanel" id="vm-panneau" aria-labelledby={`vm-tab-${vue}`}>
      {vue === "import" ? <ImportVm onImporte={apresImport} /> : (
      <>
      {sources.length > 0 && (
        <section className="card" aria-labelledby="titre-sources-vm">
          <h2 id="titre-sources-vm">{t("materiel.vm.sources_titre")}</h2>
          <Tableau legende={t("materiel.vm.sources_legende")} legendeMasquee colonnes={colonnesSources} lignes={sources} empilable />
          <form className="k-rangee k-espace-haut" onSubmit={enregistrerConservation}>
            <Champ libelle={t("materiel.vm.conservation")} type="number" min="1" max="120" required value={conservation}
                   aide={t("materiel.vm.conservation_aide")} onChange={(e) => setConservation(e.target.value)} />
            <Bouton type="submit">{t("materiel.vm.conservation_enregistrer")}</Bouton>
          </form>
        </section>
      )}
      <section className="card" aria-labelledby="titre-liste-vm">
        <h2 id="titre-liste-vm">{t("materiel.vm.liste_titre")}</h2>
        {machines === null ? <Loading label={t("materiel.vm.chargement")} />
          : machines.length === 0 ? <Empty title={t("materiel.vm.vide_titre")} hint={t("materiel.vm.vide_aide")} />
          : (
            <>
              <div className="k-rangee">
                <Champ libelle={t("materiel.vm.recherche")} type="search" value={recherche} onChange={filtrer(setRecherche)} />
                <Champ libelle={t("materiel.vm.filtre_source")} element="select" value={source} onChange={filtrer(setSource)}>
                  <option value="">{t("materiel.vm.toutes_sources")}</option>
                  {sources.map((s) => <option key={s.id} value={s.id}>{s.nom}</option>)}
                </Champ>
                <Champ libelle={t("materiel.vm.filtre_presence")} element="select" value={presence} onChange={filtrer(setPresence)}>
                  <option value="">{t("materiel.vm.toutes")}</option>
                  <option value="presentes">{t("materiel.vm.presentes")}</option>
                  <option value="disparues">{t("materiel.vm.disparues")}</option>
                </Champ>
              </div>
              <Tableau legende={t("materiel.vm.liste_legende")} legendeMasquee colonnes={colonnes}
                       lignes={pag.tranche} onOuvrir={ouvrir}
                       vide={t("materiel.vm.aucun_resultat")} empilable />
              <Pagination pag={pag} taille={taille} onPage={setPage}
                          onTaille={(n) => { setTaille(n); memoriserTaille(n); setPage(1); }}
                          objet={t("materiel.vm.objet")} objetPluriel={t("materiel.vm.objet_pluriel")} />
            </>
          )}
      </section>
      </>
      )}
      </div>

      <Feuille ouverte={fiche !== null} onFermer={fermerFiche} titre={fiche?.nom || ""}>
        {fiche && (
          <FicheMachine key={fiche.id} vm={fiche} noteModifiee={noteModifiee} onFermer={fermerFiche} onSupprimer={() => supprimerVm(fiche)}
                        onNoteEnregistree={() => { setFiche(null); setMsg(t("materiel.vm.msg_note")); }} />
        )}
      </Feuille>
    </div>
  );
}

function FicheMachine({ vm, noteModifiee, onFermer, onSupprimer, onNoteEnregistree }) {
  const [note, setNote] = useState(vm.note || "");
  const [erreur, setErreur] = useState(null);
  const [envoi, setEnvoi] = useState(false);

  const enregistrer = async (e) => {
    e.preventDefault();
    if (envoi) return;
    setErreur(null); setEnvoi(true);
    try {
      await api.put(`/vm/${vm.id}/note`, { note });
      onNoteEnregistree();
    } catch (ex) { setErreur(errorText(ex)); } finally { setEnvoi(false); }
  };

  const lignes = [
    ["col_source", vm.source_nom], ["col_type", libelleType(vm.genre)], ["col_etat", libelleEtat(vm.etat)],
    ["col_systeme", vm.systeme], ["col_vcpu", vm.vcpu], ["col_ram", memoire(vm.ram_mo)], ["col_hote", vm.hote],
    ["col_grappe", vm.grappe], ["identifiant", vm.id_externe], ["uuid", vm.uuid_materiel],
    ["creee_le", formaterDateHeure(vm.cree_le)], ["col_vue", formaterDateHeure(vm.vue_le)],
  ];

  return (
    <form className="k-formulaire" onSubmit={enregistrer}>
      <p><Presence vm={vm} /></p>
      <dl className="carte-kikan-dl">
        {lignes.map(([cle, valeur]) => (
          <Fragment key={cle}><dt className="muted">{t(`materiel.vm.${cle}`)}</dt><dd>{valeur ?? "-"}</dd></Fragment>
        ))}
      </dl>
      <Champ libelle={t("materiel.vm.note")} element="textarea" rows={4} maxLength={2000} value={note}
             onChange={(e) => { setNote(e.target.value); noteModifiee.current = e.target.value !== (vm.note || ""); }} aide={t("materiel.vm.note_aide")} erreur={erreur} />
      <div className="k-rangee">
        <Bouton type="submit" variante="principal" disabled={envoi}>{t("materiel.vm.enregistrer")}</Bouton>
        <Bouton onClick={onFermer}>{t("materiel.vm.fermer")}</Bouton>
        {vm.disparue_le && <Bouton variante="danger-discret" onClick={onSupprimer}>{t("materiel.vm.supprimer")}</Bouton>}
      </div>
    </form>
  );
}
