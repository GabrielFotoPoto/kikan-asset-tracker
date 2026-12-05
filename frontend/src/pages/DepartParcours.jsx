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
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, errorText } from "../api.js";
import { useAuth } from "../auth.jsx";
import { EncartProchaineAction, EnteteParcours, EtapesParcours, JournalParcours, PastilleParcours } from "../components/EtapesParcours.jsx";
import { ErrorState, Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { descriptionMateriel, recapConstat } from "../cycle.js";
import { compter, pluriel } from "../format.js";
import { MOTIFS_NON_RESTITUTION, formaterQuand, libelleMotif, surtitreDepart } from "../parcours.js";

// Parcours de depart d'un salarie (SPEC.md 6.3bis) : parcours calcule par GET /parcours/depart/{id}.
// Voies d'exception, chacune dans une feuille : constat de non-restitution (informatique) et cloture sans materiel
// (RH ou informatique). La feuille piege le focus, se ferme par Echap et rend le focus au declencheur.
const ACTIONS_DEPART = {
  depart: "Déclarer le départ",
  restitution: "Restituer et signer",
  sorti: "Clôturer le départ…",
};

function Identifiants({ a }) {
  if (!a.numero_serie && !a.identifiant_interne) return "-";
  return (
    <span className="k-badges">
      {a.numero_serie && <span className="k-id">{a.numero_serie}</span>}
      {a.identifiant_interne && <span className="k-id muted">{a.identifiant_interne}</span>}
    </span>
  );
}

const COLONNES_A_RECUPERER = [
  { cle: "materiel", titre: "Matériel", rendu: descriptionMateriel },
  { cle: "identifiants", titre: "N° de série, id interne", rendu: (a) => <Identifiants a={a} /> },
];

const COLONNES_NON_RESTITUES = [
  { cle: "materiel", titre: "Matériel", rendu: (a) => <>{descriptionMateriel(a)}{a.numero_serie && <div className="k-id muted">{a.numero_serie}</div>}</> },
  { cle: "motif", titre: "Motif", rendu: (a) => libelleMotif(a.motif) },
  { cle: "constate", titre: "Constaté le", rendu: (a) => <span className="chiffres">{formaterQuand(a.constate_le) || "-"}</span> },
  { cle: "statut", titre: "Statut", rendu: () => <BadgeStatut domaine="materiel" code="non_restitue" /> },
];

export default function DepartParcours() {
  const { id } = useParams();
  const { user } = useAuth();
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [err, setErr] = useState(null);

  // Constat de non-restitution (informatique)
  const [constatOpen, setConstatOpen] = useState(false);
  const [selAssets, setSelAssets] = useState(new Set());
  const [motif, setMotif] = useState("");
  const [confirmeConstat, setConfirmeConstat] = useState(false);
  const [busyConstat, setBusyConstat] = useState(false);
  const [errConstat, setErrConstat] = useState(null);

  // Cloture sans materiel (RH ou informatique)
  const [clotureOpen, setClotureOpen] = useState(false);
  const [busyCloture, setBusyCloture] = useState(false);
  const [errCloture, setErrCloture] = useState(null);

  const load = () => {
    setErr(null);
    api.get(`/parcours/depart/${id}`).then(setData).catch((e) => setErr(errorText(e)));
  };
  useEffect(() => { setData(null); load(); }, [id]);

  if (err) return <div><h1>Parcours de départ</h1><ErrorState message={err} onRetry={load} /></div>;
  if (!data) return <div><h1>Parcours de départ</h1><Loading label="Chargement du parcours" /></div>;

  const s = data.salarie;
  const mats = data.materiel_a_recuperer || [];
  const nr = data.materiels_non_restitues || [];
  const peutConstater = user.role === "informatique" && s.statut === "en_depart" && mats.length > 0;

  const ouvrirConstat = () => {
    setSelAssets(new Set());
    setMotif("");
    setConfirmeConstat(false);
    setErrConstat(null);
    setConstatOpen(true);
  };
  const fermerConstat = () => { if (!busyConstat) setConstatOpen(false); };

  const ouvrirCloture = () => { setErrCloture(null); setClotureOpen(true); };
  const fermerCloture = () => { if (!busyCloture) setClotureOpen(false); };

  const toggleAsset = (aid) => {
    const next = new Set(selAssets);
    if (next.has(aid)) next.delete(aid);
    else next.add(aid);
    setSelAssets(next);
  };

  const validerConstat = async (e) => {
    e.preventDefault();
    if (selAssets.size === 0 || !confirmeConstat || busyConstat) return;
    setBusyConstat(true);
    setErrConstat(null);
    try {
      await api.post("/lifecycle/non-restitue", { user_id: Number(id), asset_ids: Array.from(selAssets), motif });
      setConstatOpen(false);
      load();
    } catch (ex) {
      setErrConstat(errorText(ex));
    } finally {
      setBusyConstat(false);
    }
  };

  const validerCloture = async (e) => {
    e.preventDefault();
    if (busyCloture) return;
    setBusyCloture(true);
    setErrCloture(null);
    try {
      await api.post(`/lifecycle/depart/${id}/cloturer`);
      setClotureOpen(false);
      load();
    } catch (ex) {
      setErrCloture(errorText(ex));
    } finally {
      setBusyCloture(false);
    }
  };

  const surtitre = surtitreDepart(s);

  return (
    <div>
      <EnteteParcours
        surtitre={surtitre}
        titre={`Départ de ${s.prenom} ${s.nom}`}
        etapes={data.etapes}
        badges={(
          <>
            <BadgeStatut domaine="salarie" code={s.statut} />
            <PastilleParcours etapes={data.etapes} etapeCourante={data.etape_courante} reserves={data.reserves} action={data.prochaine_action} />
          </>
        )}
      />

      <EncartProchaineAction
        action={data.prochaine_action}
        role={user.role}
        libellesBouton={ACTIONS_DEPART}
        onNaviguer={navigate}
        onAction={(actId) => { if (actId === "cloturer_depart") ouvrirCloture(); }}
        reserves={data.reserves}
        texteTermine="matériel restitué et salarié sorti."
      />

      <div className="k-parcours">
        <EtapesParcours etapes={data.etapes} etapeCourante={data.etape_courante} />
        <div>
          <section className="card" aria-labelledby="titre-a-recuperer">
            <div className="k-entete-liste">
              <h2 id="titre-a-recuperer">Matériel à récupérer ({mats.length})</h2>
              {peutConstater && <Bouton petit onClick={ouvrirConstat}>Constater une non-restitution…</Bouton>}
            </div>
            <Tableau legende="Matériel à récupérer" legendeMasquee colonnes={COLONNES_A_RECUPERER} lignes={mats}
                     vide="Aucun matériel actuellement détenu par ce salarié." empilable />
            <p className="muted">
              {data.acces_restants > 0 ? (
                <>
                  <strong>{compter(data.acces_restants, "accès applicatif")} {pluriel(data.acces_restants, "actif")}</strong> à retirer (étape informative) -{" "}
                  <Link to="/acces">ouvrir Accès applicatifs</Link>.
                </>
              ) : (
                "Aucun accès applicatif actif."
              )}
            </p>
          </section>

          {user.role === "informatique" && nr.length > 0 && (
            <section className="card" aria-labelledby="titre-non-restitues">
              <h2 id="titre-non-restitues">Matériel non restitué ({nr.length})</h2>
              <Tableau legende="Matériel non restitué" legendeMasquee colonnes={COLONNES_NON_RESTITUES} lignes={nr} empilable />
            </section>
          )}

          <JournalParcours journal={data.journal} />
        </div>
      </div>

      <Feuille ouverte={clotureOpen} onFermer={fermerCloture} titre={`Clôturer le départ de ${s.prenom} ${s.nom} ?`}>
        <form className="k-formulaire" onSubmit={validerCloture}>
          <p>Ce salarié ne détient plus aucun matériel. La clôture passera définitivement son statut à Sorti.</p>
          {errCloture && <p className="k-msg-erreur" role="alert">{`! ${errCloture}`}</p>}
          <div className="k-rangee fin">
            <Bouton onClick={fermerCloture} disabled={busyCloture}>Annuler</Bouton>
            <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" disabled={busyCloture} aria-busy={busyCloture}>
              {busyCloture ? "Clôture en cours…" : "Clôturer le départ"}
            </Bouton>
          </div>
        </form>
      </Feuille>

      {peutConstater && (
        <Feuille ouverte={constatOpen} onFermer={fermerConstat} titre="Constater une non-restitution">
          <form className="k-formulaire" onSubmit={validerConstat}>
            <p className="muted">
              Action exceptionnelle, réservée à l'informatique, pour un salarié parti avec du matériel qui ne sera pas récupéré.
              Le matériel passe au statut Non restitué et sort des renouvellements.
            </p>
            <fieldset className="k-groupe-cases">
              <legend>Matériel non restitué</legend>
              {mats.map((a) => (
                <label key={a.id} className="k-case">
                  <input type="checkbox" checked={selAssets.has(a.id)} onChange={() => toggleAsset(a.id)} />
                  <span>
                    {descriptionMateriel(a)}
                    {a.numero_serie && <> <span className="k-id muted">{a.numero_serie}</span></>}
                    {a.identifiant_interne && <> <span className="k-id muted">{a.identifiant_interne}</span></>}
                  </span>
                </label>
              ))}
            </fieldset>
            <Champ libelle="Motif de non-restitution" element="select" required value={motif} onChange={(e) => setMotif(e.target.value)}>
              <option value="">Choisir…</option>
              {MOTIFS_NON_RESTITUTION.map((m) => <option key={m.code} value={m.code}>{m.label}</option>)}
            </Champ>
            <p className="k-encadre attention">
              <span><strong>Récapitulatif :</strong> {compter(selAssets.size, "matériel")} {pluriel(selAssets.size, "sélectionné")}. {recapConstat(selAssets.size, mats.length)}</span>
            </p>
            <label className="k-case">
              <input type="checkbox" checked={confirmeConstat} onChange={(e) => setConfirmeConstat(e.target.checked)} />
              <span>Je confirme le constat d'impossibilité de restitution pour {pluriel(selAssets.size, "ce matériel", "ces matériels")}. Cette action est irréversible et consignée au journal d'audit.</span>
            </label>
            {errConstat && <p className="k-msg-erreur" role="alert">{`! ${errConstat}`}</p>}
            <div className="k-rangee fin">
              <Bouton onClick={fermerConstat} disabled={busyConstat}>Annuler</Bouton>
              <Bouton variante="principal" type="submit" raccourci="Ctrl Entrée" aria-busy={busyConstat}
                      disabled={selAssets.size === 0 || !confirmeConstat || busyConstat}>
                {busyConstat ? "Enregistrement en cours…" : "Valider le constat"}
              </Bouton>
            </div>
          </form>
        </Feuille>
      )}
    </div>
  );
}
