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
import { api, errorText } from "../api.js";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import DemandesPostes from "./DemandesPostes.jsx";
import ImportPostes from "./ImportPostes.jsx";
import {
  MAX_ALIAS, MAX_CODE, MAX_LIBELLE, codeValide, ecrireAlias, filtrerPostes, lireAlias, messageChangementCode, proposerCode,
} from "../postes.js";

const FORMULAIRE_VIDE = { libelle: "", code: "", codeSaisi: false, alias: "" };

// Parametrage > Postes (lot 0b-2) : liste fermee des postes, reservee au role informatique. On desactive, on ne supprime pas.
export default function ParametresPostes({ setErr, setMsg }) {
  const confirm = useConfirm();
  const [postes, setPostes] = useState(null);
  const [form, setForm] = useState(FORMULAIRE_VIDE);
  const [recherche, setRecherche] = useState("");
  const [avecDesactives, setAvecDesactives] = useState(false);
  const [edition, setEdition] = useState(null);     // { id, libelle, alias }
  const [nouveauCode, setNouveauCode] = useState(null);  // { id, code }

  const charger = () => api.get("/parametres/postes").then(setPostes).catch((e) => setErr(errorText(e)));
  useEffect(() => { charger(); }, []);

  const code = form.codeSaisi ? form.code : proposerCode(form.libelle);

  const ajouter = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    if (!codeValide(code)) { setErr("Code invalide : majuscules, chiffres et - seulement, 30 caractères au plus."); return; }
    try {
      const p = await api.post("/parametres/postes", { libelle: form.libelle, code, alias: lireAlias(form.alias) });
      setForm(FORMULAIRE_VIDE);
      setMsg(`Poste ajouté : ${p.libelle} (${p.code}).`);
      charger();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const enregistrer = async (p, patch) => {
    setErr(null); setMsg(null);
    try {
      const r = await api.put(`/parametres/postes/${p.id}`, { libelle: p.libelle, alias: p.alias, actif: p.actif, ...patch });
      setEdition(null);
      if (patch.actif !== undefined) setMsg(`${r.libelle} ${r.actif ? "réactivé" : "désactivé"}.`);
      else setMsg(`Poste modifié : ${r.libelle}.`);
      charger();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const changerCode = async (p) => {
    setErr(null); setMsg(null);
    const saisi = (nouveauCode.code || "").trim().toUpperCase();
    if (!codeValide(saisi)) { setErr("Code invalide : majuscules, chiffres et - seulement, 30 caractères au plus."); return; }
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
      setMsg(`Code changé : ${r.ancien} -> ${r.nouveau} ; ${r.salaries} salarié(s) mis à jour, ancien code gardé en alias.`);
      charger();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const visibles = filtrerPostes(postes, recherche, avecDesactives);

  return (
    <>
    <div className="card">
      <h2>Référentiel des postes</h2>
      <p className="muted" style={{ marginTop: 0 }}>
        Postes proposés dans la fiche salarié. Liste propre à cette installation : Kikan est livré sans poste.
        Liste fermée : un poste absent de la liste se demande (voir Demandes d'ajout), il n'est jamais créé à la saisie ni par l'API.
        Désactiver un poste le retire des choix sans toucher aux fiches qui le portent.
        Le code sert aux échanges avec les autres outils (API, script AD) : seul le rôle informatique peut le changer ;
        les salariés rattachés suivent et l'ancien code reste reconnu comme alias.
      </p>
      <form className="row" onSubmit={ajouter} style={{ marginBottom: 12, alignItems: "flex-end" }}>
        <label>Libellé
          <input value={form.libelle} maxLength={MAX_LIBELLE} required placeholder="Ex. Agent de silo"
            onChange={(e) => setForm({ ...form, libelle: e.target.value })} />
        </label>
        <label>Code (proposé, modifiable avant création)
          <input value={code} maxLength={MAX_CODE} required aria-invalid={!!code && !codeValide(code)}
            onChange={(e) => setForm({ ...form, code: e.target.value.toUpperCase(), codeSaisi: true })} />
        </label>
        <label>Alias (séparés par des virgules)
          <input value={form.alias} maxLength={(MAX_ALIAS + 2) * 20} placeholder="Ex. Opérateur silo"
            onChange={(e) => setForm({ ...form, alias: e.target.value })} />
        </label>
        <button type="submit">Ajouter</button>
      </form>
      <div className="row" style={{ marginBottom: 8, alignItems: "center" }}>
        <input type="search" value={recherche} placeholder="Rechercher (libellé, code, alias)" aria-label="Rechercher un poste"
          style={{ minWidth: "min(100%, 320px)" }} onChange={(e) => setRecherche(e.target.value)} />
        <label className="check">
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
        <table>
          <thead><tr><th>Code</th><th>Libellé</th><th>Alias</th><th>État</th><th>Salariés</th><th></th></tr></thead>
          <tbody>
            {visibles.map((p) => (
              <tr key={p.id} className={p.actif ? "" : "muted"}>
                <td>
                  {nouveauCode && nouveauCode.id === p.id
                    ? <input value={nouveauCode.code} maxLength={MAX_CODE} aria-label="Nouveau code"
                        onChange={(e) => setNouveauCode({ ...nouveauCode, code: e.target.value.toUpperCase() })} />
                    : <code>{p.code}</code>}
                </td>
                <td>
                  {edition && edition.id === p.id
                    ? <input value={edition.libelle} maxLength={MAX_LIBELLE} aria-label="Libellé"
                        onChange={(e) => setEdition({ ...edition, libelle: e.target.value })} />
                    : p.libelle}
                </td>
                <td>
                  {edition && edition.id === p.id
                    ? <input value={edition.alias} aria-label="Alias (séparés par des virgules)"
                        onChange={(e) => setEdition({ ...edition, alias: e.target.value })} />
                    : ecrireAlias(p.alias) || "-"}
                </td>
                <td>{p.actif ? "actif" : "désactivé"}</td>
                <td>{p.salaries}</td>
                <td>
                  <div className="row">
                    {edition && edition.id === p.id ? (
                      <>
                        <button onClick={() => enregistrer(p, { libelle: edition.libelle, alias: lireAlias(edition.alias) })}>Enregistrer</button>
                        <button className="ghost" onClick={() => setEdition(null)}>Annuler</button>
                      </>
                    ) : nouveauCode && nouveauCode.id === p.id ? (
                      <>
                        <button onClick={() => changerCode(p)}>Changer le code...</button>
                        <button className="ghost" onClick={() => setNouveauCode(null)}>Annuler</button>
                      </>
                    ) : (
                      <>
                        <button className="ghost" onClick={() => { setNouveauCode(null); setEdition({ id: p.id, libelle: p.libelle, alias: ecrireAlias(p.alias) }); }}>Modifier</button>
                        <button className="ghost" onClick={() => { setEdition(null); setNouveauCode({ id: p.id, code: p.code }); }}>Changer le code</button>
                        <button className="ghost" onClick={() => enregistrer(p, { actif: !p.actif })}>{p.actif ? "Désactiver" : "Réactiver"}</button>
                      </>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {postes && postes.length > 0 && visibles.length === 0 && <p className="muted">Aucun poste ne correspond à la recherche.</p>}
    </div>
    <DemandesPostes setErr={setErr} setMsg={setMsg} onPosteCree={charger} />
    <ImportPostes setErr={setErr} setMsg={setMsg} onImporte={charger} />
    </>
  );
}
