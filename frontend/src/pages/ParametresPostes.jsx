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
import { api, champErreur, errorText } from "../api.js";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { useFocusErreur } from "../components/State.jsx";
import { GroupeReglages } from "../components/Reglages.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import DemandesPostes from "./DemandesPostes.jsx";
import ImportPostes from "./ImportPostes.jsx";
import { compter } from "../format.js";
import {
  MAX_ALIAS, MAX_CODE, MAX_LIBELLE, codeValide, ecrireAlias, filtrerPostes, lireAlias, messageChangementCode, proposerCode,
} from "../postes.js";

const FORMULAIRE_VIDE = { libelle: "", code: "", codeSaisi: false, alias: "" };
const CODE_INVALIDE = "Code invalide : majuscules, chiffres et - seulement, 30 caractères au plus.";

// Parametrage > Postes (lot 0b-2) : liste fermee des postes, reservee au role informatique. On desactive, on ne supprime pas.
// Modifier un poste et changer son code se font dans une feuille (charte Clarte).
export default function ParametresPostes({ setErr, setMsg }) {
  const confirm = useConfirm();
  const [postes, setPostes] = useState(null);
  const [form, setForm] = useState(FORMULAIRE_VIDE);
  const [recherche, setRecherche] = useState("");
  const [avecDesactives, setAvecDesactives] = useState(false);
  const [edition, setEdition] = useState(null);         // { poste, libelle, alias }
  const [nouveauCode, setNouveauCode] = useState(null); // { poste, code }
  const [errFeuille, setErrFeuille] = useState(null);
  const [champErr, setChampErr] = useState(null);
  useFocusErreur(errFeuille, champErr);

  const charger = () => api.get("/parametres/postes").then(setPostes).catch((e) => setErr(errorText(e)));
  useEffect(() => { charger(); }, []);

  const code = form.codeSaisi ? form.code : proposerCode(form.libelle);

  const ajouter = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    if (!codeValide(code)) { setErr(CODE_INVALIDE); return; }
    try {
      const p = await api.post("/parametres/postes", { libelle: form.libelle, code, alias: lireAlias(form.alias) });
      setForm(FORMULAIRE_VIDE);
      setMsg(`Poste ajouté : ${p.libelle} (${p.code}).`);
      charger();
    } catch (ex) { setErr(errorText(ex)); }
  };

  // Renvoie { texte, champ } en cas d'erreur, ou null si l'enregistrement a reussi.
  const enregistrer = async (p, patch) => {
    setErr(null); setMsg(null);
    try {
      const r = await api.put(`/parametres/postes/${p.id}`, { libelle: p.libelle, alias: p.alias, actif: p.actif, ...patch });
      if (patch.actif !== undefined) setMsg(`${r.libelle} ${r.actif ? "réactivé" : "désactivé"}.`);
      else setMsg(`Poste modifié : ${r.libelle}.`);
      charger();
      return null;
    } catch (ex) { return { texte: errorText(ex), champ: champErreur(ex) }; }
  };

  const basculerActif = async (p) => {
    const erreur = await enregistrer(p, { actif: !p.actif });
    if (erreur) setErr(erreur.texte);
  };

  const ouvrirEdition = (p) => { setErrFeuille(null); setNouveauCode(null); setEdition({ poste: p, libelle: p.libelle, alias: ecrireAlias(p.alias) }); };
  const ouvrirCode = (p) => { setErrFeuille(null); setEdition(null); setNouveauCode({ poste: p, code: p.code }); };

  const validerEdition = async (e) => {
    e.preventDefault();
    const erreur = await enregistrer(edition.poste, { libelle: edition.libelle, alias: lireAlias(edition.alias) });
    if (erreur) { setErrFeuille(erreur.texte); setChampErr(erreur.champ); } else setEdition(null);
  };

  const changerCode = async (e) => {
    e.preventDefault();
    const p = nouveauCode.poste;
    setErr(null); setMsg(null); setErrFeuille(null);
    const saisi = (nouveauCode.code || "").trim().toUpperCase();
    if (!codeValide(saisi)) { setErrFeuille(CODE_INVALIDE); setChampErr(null); return; }
    try {
      const apercu = await api.put(`/parametres/postes/${p.id}/code`, { code: saisi, apercu: true });
      const ok = await confirm({
        title: `Changer le code du poste ${p.libelle}`,
        message: messageChangementCode(apercu),
        confirmLabel: "Changer le code",
        danger: true,
      });
      if (!ok) return;
      const r = await api.put(`/parametres/postes/${p.id}/code`, { code: saisi, salaries: apercu.salaries });
      setNouveauCode(null);
      setMsg(`Code changé : ${r.ancien} -> ${r.nouveau} ; ${compter(r.salaries, "salarié")} mis à jour, ancien code gardé en alias.`);
      charger();
    } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); }
  };

  const visibles = filtrerPostes(postes, recherche, avecDesactives);
  const colonnes = [
    { cle: "code", titre: "Code", rendu: (p) => <span className="k-id">{p.code}</span> },
    { cle: "libelle", titre: "Libellé" },
    { cle: "alias", titre: "Alias", rendu: (p) => ecrireAlias(p.alias) || "-" },
    { cle: "actif", titre: "État", rendu: (p) => <BadgeStatut ton={p.actif ? "ok" : "neutre"}>{p.actif ? "actif" : "désactivé"}</BadgeStatut> },
    { cle: "salaries", titre: "Salariés", classe: "k-nombre" },
    { cle: "actions", titre: "Actions", classe: "k-actions", rendu: (p) => (
      <div className="k-rangee">
        <Bouton petit aria-label={`Modifier le poste ${p.code}`} onClick={() => ouvrirEdition(p)}>Modifier…</Bouton>
        <Bouton petit aria-label={`Changer le code du poste ${p.code}`} onClick={() => ouvrirCode(p)}>Changer le code…</Bouton>
        <Bouton petit aria-label={`${p.actif ? "Désactiver" : "Réactiver"} le poste ${p.code}`} onClick={() => basculerActif(p)}>{p.actif ? "Désactiver" : "Réactiver"}</Bouton>
      </div>
    ) },
  ];
  const erreurFeuille = errFeuille && <p className="k-msg-erreur" role="alert">{`! ${errFeuille}`}</p>;

  return (
    <>
      <GroupeReglages titre="Référentiel des postes"
        aide={<>
          Postes proposés dans la fiche salarié. Liste propre à cette installation : Kikan est livré sans poste.
          Liste fermée : un poste absent de la liste se demande (voir Demandes d'ajout), il n'est jamais créé à la saisie ni par l'API.
          Désactiver un poste le retire des choix sans toucher aux fiches qui le portent.
          Le code sert aux échanges avec les autres outils (API, script AD) : seul le rôle informatique peut le changer ;
          les salariés rattachés suivent et l'ancien code reste reconnu comme alias.
        </>}>
        <form className="k-ligne-ajout" onSubmit={ajouter}>
          <Champ libelle="Libellé" value={form.libelle} maxLength={MAX_LIBELLE} required placeholder="Ex. Agent de silo"
                 onChange={(e) => setForm({ ...form, libelle: e.target.value })} />
          <Champ libelle="Code (proposé, modifiable avant création)" value={code} maxLength={MAX_CODE} required
                 erreur={code && !codeValide(code) ? "Majuscules, chiffres et - seulement." : undefined}
                 onChange={(e) => setForm({ ...form, code: e.target.value.toUpperCase(), codeSaisi: true })} />
          <Champ libelle="Alias (séparés par des virgules)" value={form.alias} maxLength={(MAX_ALIAS + 2) * 20} placeholder="Ex. Opérateur silo"
                 onChange={(e) => setForm({ ...form, alias: e.target.value })} />
          <Bouton type="submit" variante="principal">Ajouter</Bouton>
        </form>
        <div className="k-filtres k-espace-haut">
          <Champ className="k-filtre-large" libelle="Rechercher un poste" type="search" value={recherche} placeholder="Libellé, code, alias"
                 onChange={(e) => setRecherche(e.target.value)} />
          <label className="k-case k-filtre-case">
            <input type="checkbox" checked={avecDesactives} onChange={(e) => setAvecDesactives(e.target.checked)} />
            <span>Afficher les postes désactivés</span>
          </label>
        </div>
        {postes && postes.length === 0 ? (
          <p className="muted">
            Aucun poste paramétré. Ajoutez les postes de votre organisation ci-dessus, ou importez une liste (CSV, plus bas).
            Tant que la liste est vide, le champ Poste de la fiche salarié affiche « Aucun poste paramétré ».
          </p>
        ) : (
          <Tableau legende="Postes" legendeMasquee colonnes={colonnes} lignes={visibles} empilable
                   vide={postes ? "Aucun poste ne correspond à la recherche." : "Chargement…"} />
        )}
      </GroupeReglages>

      <Feuille ouverte={!!edition} onFermer={() => setEdition(null)} titre={edition ? `Modifier le poste ${edition.poste.code}` : ""}>
        {edition && (
          <form className="k-formulaire" onSubmit={validerEdition}>
            <Champ libelle="Libellé" value={edition.libelle} maxLength={MAX_LIBELLE} required onChange={(e) => setEdition({ ...edition, libelle: e.target.value })} />
            <Champ libelle="Alias (séparés par des virgules)" value={edition.alias} onChange={(e) => setEdition({ ...edition, alias: e.target.value })} />
            {erreurFeuille}
            <div className="k-rangee fin">
              <Bouton onClick={() => setEdition(null)}>Annuler</Bouton>
              <Bouton type="submit" variante="principal" raccourci="Ctrl Entrée">Enregistrer</Bouton>
            </div>
          </form>
        )}
      </Feuille>

      <Feuille ouverte={!!nouveauCode} onFermer={() => setNouveauCode(null)} titre={nouveauCode ? `Changer le code du poste ${nouveauCode.poste.libelle}` : ""}>
        {nouveauCode && (
          <form className="k-formulaire" onSubmit={changerCode}>
            <Champ libelle="Nouveau code" value={nouveauCode.code} maxLength={MAX_CODE} required
                   aide={`Code actuel : ${nouveauCode.poste.code}. Les salariés rattachés suivent ; l'ancien code reste reconnu comme alias.`}
                   onChange={(e) => setNouveauCode({ ...nouveauCode, code: e.target.value.toUpperCase() })} />
            {erreurFeuille}
            <div className="k-rangee fin">
              <Bouton onClick={() => setNouveauCode(null)}>Annuler</Bouton>
              <Bouton type="submit" variante="principal">Changer le code…</Bouton>
            </div>
          </form>
        )}
      </Feuille>

      <DemandesPostes setErr={setErr} setMsg={setMsg} onPosteCree={charger} />
      <ImportPostes setErr={setErr} setMsg={setMsg} onImporte={charger} />
    </>
  );
}
