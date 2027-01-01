/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Gemini).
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

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, errorText } from "../api.js";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Segmente from "../components/charte/Segmente.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { useCompteurs } from "../compteurs.jsx";
import { Donnee } from "../donnee.js";
import {
  CATEGORIES_FILTRE,
  GENRES_CHANGEMENT,
  MAX_LIGNES_ACCEPTATION,
  MAX_LIGNES_MARQUE_MODELE,
  aCodeErreurKikan,
  appliquerPropositionsActuelles,
  calculerVusParKikanSeulement,
  cleProposition,
  cleResumeBilan,
  cocherAbsentesAffichees,
  construirePaquetsAcceptation,
  doitChargerKikanSeulement,
  estConflitChangement,
  estGenreAcceptable,
  estGenreChoixFiche,
  extraireBilanConflit409,
  fichesKikanPourProposition,
  filtrerEvolutions,
  filtrerNouvelles,
  fusionnerBilansAcceptation,
  identifiantInterneFiche,
  libelleMachineDecision,
  preRemplirTypesProposes,
  retirerLignesTraiteesSelection,
  validerAcceptation,
  validerAcceptationEvolution,
  validerAcceptationNoms,
} from "../edrChangements.js";
import { avecVerrouSynchrone } from "../edrSource.js";
import { formaterDateHeure } from "../format.js";
import { t, tn } from "../i18n.js";

const LIEN_SOURCE_EDR = "/parametres?theme=jetons&onglet=integrations#source-edr";

const TON_ETAT = {
  absente: "ok",
  sans_serie: "neutre",
  serveur: "neutre",
  vm: "neutre",
  a_classer: "attention",
};

// Ecran « Changements EDR » (PR 3 et PR 4/10) sous Parc > Materiel, reserve au role informatique.
// Vues : « A valider » (nouvelles machines par lot <= 200, noms changes unitaire/lot, serie/rattachement/conflit unitaire)
// et « Vus par Kikan seulement ».
export default function ChangementsEdr() {
  const navigate = useNavigate();
  const confirm = useConfirm();
  const { definirChangementsEdr } = useCompteurs();
  const verrouAction = useRef(false);

  const [vue, setVue] = useState("valider"); // "valider" | "ecarts"
  const [donnees, setDonnees] = useState(null);
  const [types, setTypes] = useState([]);
  const [entites, setEntites] = useState([]);
  const [assets, setAssets] = useState([]);
  const [chargement, setChargement] = useState(true);
  const [erreur, setErreur] = useState(null);
  const [message, setMessage] = useState(null);
  const [conflit409, setConflit409] = useState(null); // null | "changement" | "generique"

  // Filtres (vue A valider)
  const [filtreGenre, setFiltreGenre] = useState("");
  const [filtreCat, setFiltreCat] = useState("");
  const [recherche, setRecherche] = useState("");

  // Selection nouvelles machines et evolutions (noms changes en lot, choix de fiche sur conflit)
  const [selection, setSelection] = useState(() => new Set());
  const [selectionNoms, setSelectionNoms] = useState(() => new Set());
  const [ficheParCle, setFicheParCle] = useState({});
  const [typesParCle, setTypesParCle] = useState({});
  const [typeDefaut, setTypeDefaut] = useState("");
  const [entiteDefaut, setEntiteDefaut] = useState("");
  const [bilan, setBilan] = useState(null);
  const [nomsBilan, setNomsBilan] = useState({});
  const [progression, setProgression] = useState(null);
  const [occupe, setOccupe] = useState(false);

  // Decisions (ignorees / reportees)
  const [voirDecisions, setVoirDecisions] = useState(false);
  const [decisions, setDecisions] = useState([]);
  const [chargementDecisions, setChargementDecisions] = useState(false);

  // Vue « Vus par Kikan seulement »
  const [kikanData, setKikanData] = useState(null);
  const [chargementKikan, setChargementKikan] = useState(false);
  const [erreurKikan, setErreurKikan] = useState(null);

  const charger = useCallback(async () => {
    setChargement(true);
    setErreur(null);
    try {
      const [ch, ts, ents, lstAssets] = await Promise.all([
        api.get("/edr/changements?inclure_masquees=true"),
        api.get("/assets/catalogue/types").catch(() => []),
        api.get("/entites").catch(() => []),
        api.get("/assets").catch(() => []),
      ]);
      setDonnees(ch);
      setTypes(Array.isArray(ts) ? ts : []);
      setEntites(Array.isArray(ents) ? ents : []);
      setAssets(Array.isArray(lstAssets) ? lstAssets : []);
      const visibles = (ch?.propositions || []).filter((p) => !p.masquee);
      definirChangementsEdr(ch?.source_active ? visibles.length : 0);
      const clesValides = new Set(visibles.filter((p) => p.genre === "nouvelle_machine").map(cleProposition));
      setSelection((cur) => new Set([...cur].filter((k) => clesValides.has(k))));
      const typesListe = Array.isArray(ts) ? ts : [];
      setTypesParCle((cur) => preRemplirTypesProposes(visibles, cur, typesListe));
      const clesNomsValides = new Set(visibles.filter((p) => p.genre === "nom_change").map(cleProposition));
      setSelectionNoms((cur) => new Set([...cur].filter((k) => clesNomsValides.has(k))));
      const clesChoixValides = new Set(visibles.filter(estGenreChoixFiche).map(cleProposition));
      setFicheParCle((cur) => Object.fromEntries(Object.entries(cur).filter(([k]) => clesChoixValides.has(k))));
    } catch (ex) {
      setErreur(errorText(ex));
    } finally {
      setChargement(false);
    }
  }, [definirChangementsEdr]);

  const chargerDecisions = useCallback(async () => {
    setChargementDecisions(true);
    try {
      const res = await api.get("/edr/changements/decisions");
      setDecisions(Array.isArray(res) ? res : []);
    } catch (ex) {
      setErreur(errorText(ex));
    } finally {
      setChargementDecisions(false);
    }
  }, []);

  const chargerKikanSeulement = useCallback(async () => {
    setChargementKikan(true);
    setErreurKikan(null);
    try {
      const [reglages, lstAssets, typesComplets] = await Promise.all([
        api.get("/edr/reglages"),
        api.get("/assets"),
        api.get("/parametres/types"),
      ]);
      const idsSuivis = new Set(reglages?.types_materiel_suivis_ids || []);
      const nomsSuivis = (Array.isArray(typesComplets) ? typesComplets : [])
        .filter((tp) => idsSuivis.has(tp.id))
        .map((tp) => tp.nom);
      const assetsValides = Array.isArray(lstAssets) ? lstAssets : [];
      setAssets(assetsValides);
      setKikanData({
        assets: assetsValides,
        typesSuivisNoms: nomsSuivis,
      });
    } catch (ex) {
      setErreurKikan(errorText(ex));
    } finally {
      setChargementKikan(false);
    }
  }, []);

  useEffect(() => { charger(); }, [charger]);

  useEffect(() => {
    if (doitChargerKikanSeulement({
      vue,
      sourceActive: donnees?.source_active,
      kikanData,
      chargementKikan,
      erreurKikan,
    })) {
      chargerKikanSeulement();
    }
  }, [vue, donnees?.source_active, kikanData, chargementKikan, erreurKikan, chargerKikanSeulement]);

  useEffect(() => {
    if (voirDecisions && donnees?.source_active) {
      chargerDecisions();
    }
  }, [voirDecisions, donnees?.source_active, chargerDecisions]);

  const toutesPropositions = useMemo(() => donnees?.propositions || [], [donnees]);
  const propositions = useMemo(() => toutesPropositions.filter((p) => !p.masquee), [toutesPropositions]);
  const assetsParId = useMemo(() => new Map((assets || []).map((a) => [a.id, a])), [assets]);
  const nouvellesVisibles = useMemo(
    () => filtrerNouvelles(propositions, { categorie: filtreCat, recherche }),
    [propositions, filtreCat, recherche],
  );
  const evolutionsVisibles = useMemo(
    () => filtrerEvolutions(propositions, filtreGenre),
    [propositions, filtreGenre],
  );
  const ecartsKikan = useMemo(() => {
    if (!kikanData || !donnees) return [];
    return calculerVusParKikanSeulement(
      kikanData.assets,
      donnees.rattachees,
      toutesPropositions,
      kikanData.typesSuivisNoms,
    );
  }, [kikanData, donnees, toutesPropositions]);

  const basculerLigne = (p) => {
    const cle = cleProposition(p);
    setSelection((cur) => {
      const suivant = new Set(cur);
      if (suivant.has(cle)) suivant.delete(cle);
      else if (suivant.size < MAX_LIGNES_ACCEPTATION) suivant.add(cle);
      return suivant;
    });
  };

  const basculerNom = (p) => {
    const cle = cleProposition(p);
    setSelectionNoms((cur) => {
      const suivant = new Set(cur);
      if (suivant.has(cle)) suivant.delete(cle);
      else if (suivant.size < MAX_LIGNES_ACCEPTATION) suivant.add(cle);
      return suivant;
    });
  };

  const libelleFiche = (assetId) => {
    if (assetId == null) return "-";
    const a = assetsParId.get(Number(assetId));
    return a?.identifiant_interne || t("materiel.numero_id", { id: assetId });
  };

  const executerAcceptation = async (payload, noms, { modeBilan = "toujours", nettoyerNoms = false } = {}) => {
    await avecVerrouSynchrone(verrouAction, async () => {
      setOccupe(true);
      setErreur(null);
      setMessage(null);
      setConflit409(null);
      try {
        const res = await api.post("/edr/changements/accepter", payload);
        if (nettoyerNoms) setSelectionNoms(new Set());
        if (modeBilan === "toujours") {
          setNomsBilan(noms);
          setBilan({ ...res, geste: "evolutions" });
        } else {
          const premier = res?.resultats?.[0];
          if (premier?.genre === "nom_change" && premier.identifiant_interne) {
            setMessage(t("materiel.edr.msg_nom_accepte", { identifiant: premier.identifiant_interne }));
          } else {
            setMessage(t("materiel.edr.msg_changement_accepte"));
          }
        }
        await charger();
      } catch (ex) {
        const bilan409 = extraireBilanConflit409(ex);
        if (bilan409) {
          setNomsBilan(noms);
          setConflit409(estConflitChangement(bilan409) ? "changement" : "generique");
          setBilan({ ...bilan409, geste: "evolutions" });
          setSelection((cur) => retirerLignesTraiteesSelection(cur, bilan409.resultats));
          setSelectionNoms((cur) => retirerLignesTraiteesSelection(cur, bilan409.resultats));
          setDonnees((cur) => (cur ? {
            ...cur,
            propositions: appliquerPropositionsActuelles(cur.propositions, bilan409.resultats),
          } : cur));
          await charger();
        } else {
          const msg = errorText(ex);
          if (ex?.status === 422) {
            await charger();
          }
          setErreur(msg);
        }
      } finally {
        setOccupe(false);
      }
    });
  };

  const accepterEvolution = async (p) => {
    const cle = cleProposition(p);
    const assetChoisi = estGenreChoixFiche(p) ? ficheParCle[cle] : p.asset_id;
    const verif = validerAcceptationEvolution(p, { assetIdChoisi: assetChoisi });
    setErreur(null);
    setMessage(null);
    setConflit409(null);
    if (!verif.ok) return;

    const ficheNom = libelleFiche(assetChoisi);
    let title = "";
    let msg = "";
    if (p.genre === "nom_change") {
      const identifiantActuel = identifiantInterneFiche(p, assetsParId);
      const avantAffiche = identifiantActuel || t("materiel.edr.sans_identifiant_texte");
      const apresAffiche = p.apres || p.nom_hote || "-";
      title = t("materiel.edr.confirm_nom_titre");
      msg = p.avant && p.avant !== identifiantActuel
        ? t("materiel.edr.confirm_nom_message_avec_ref", {
            fiche: ficheNom,
            avant: avantAffiche,
            apres: apresAffiche,
            ref: p.avant,
          })
        : t("materiel.edr.confirm_nom_message", {
            fiche: ficheNom,
            avant: avantAffiche,
            apres: apresAffiche,
          });
    } else if (p.genre === "serie_changee") {
      title = t("materiel.edr.confirm_serie_titre");
      msg = t("materiel.edr.confirm_serie_message", {
        fiche: ficheNom,
        avant: p.avant || t("materiel.edr.sans_serie_texte"),
        apres: p.apres || "-",
      });
    } else if (p.genre === "rattachement") {
      title = t("materiel.edr.confirm_rattachement_titre");
      msg = t("materiel.edr.confirm_rattachement_message", {
        nom: p.nom_hote || p.id_edr,
        fiche: ficheNom,
      });
    } else if (p.genre === "serie_double") {
      title = t("materiel.edr.confirm_conflit_titre");
      msg = t("materiel.edr.confirm_conflit_message", {
        nom: p.nom_hote || p.id_edr,
        serie: p.apres || "-",
        fiche: ficheNom,
      });
    }
    const ok = await confirm({
      title,
      message: msg,
      confirmLabel: t("materiel.edr.confirm_accepter_bouton"),
    });
    if (!ok) return;

    const noms = { [cle]: p.nom_hote || ficheNom };
    await executerAcceptation(verif.payload, noms, { modeBilan: "conflit" });
  };

  const accepterNomsSelection = async () => {
    const choisies = propositions.filter(
      (p) => p.genre === "nom_change" && selectionNoms.has(cleProposition(p)),
    );
    const verif = validerAcceptationNoms(choisies);
    setErreur(null);
    setMessage(null);
    setConflit409(null);
    if (!verif.ok) {
      if (verif.code === "plafond") setErreur(t("materiel.edr.err_plafond", { max: MAX_LIGNES_ACCEPTATION }));
      return;
    }

    const ok = await confirm({
      title: tn("materiel.edr.confirm_noms_titre", choisies.length),
      message: t("materiel.edr.confirm_noms_message"),
      confirmLabel: t("materiel.edr.confirm_accepter_bouton"),
      details: (
        <ul className="k-edr-liste-confirm" tabIndex={0} role="region" aria-label={t("materiel.edr.evolutions_legende")}>
          {choisies.map((p) => {
            const actuel = identifiantInterneFiche(p, assetsParId);
            const avantAffiche = actuel || t("materiel.edr.sans_identifiant_texte");
            const afficherRef = p.avant && p.avant !== actuel;
            return (
              <li key={cleProposition(p)}>
                <Donnee>{libelleFiche(p.asset_id)}</Donnee> : <Donnee>{avantAffiche}</Donnee> -&gt; <Donnee>{p.apres || p.nom_hote}</Donnee>
                {afficherRef ? <> ({t("materiel.edr.ref_edr_avant", { nom: p.avant })})</> : null}
              </li>
            );
          })}
        </ul>
      ),
    });
    if (!ok) return;

    const noms = Object.fromEntries(choisies.map((p) => [cleProposition(p), p.apres || p.nom_hote]));
    await executerAcceptation(verif.payload, noms, { modeBilan: "toujours", nettoyerNoms: true });
  };

  const accepterSelection = async () => {
    const choisies = propositions.filter(
      (p) => p.genre === "nouvelle_machine" && selection.has(cleProposition(p)),
    );
    const verif = validerAcceptation(choisies, {
      typesParCle,
      typeDefaut,
      entiteIdDefaut: entiteDefaut ? Number(entiteDefaut) : null,
    });
    setErreur(null);
    setMessage(null);
    setConflit409(null);
    if (!verif.ok) {
      if (verif.code === "entite") setErreur(t("materiel.edr.err_entite"));
      else if (verif.code === "types") setErreur(t("materiel.edr.err_types", { noms: verif.manquants.join(", ") }));
      else if (verif.code === "plafond") setErreur(t("materiel.edr.err_plafond", { max: MAX_LIGNES_ACCEPTATION }));
      return;
    }

    const entiteObj = entites.find((e) => String(e.id) === String(entiteDefaut));
    const choixMarqueRef = { current: false };
    const optionMarqueDispo = donnees?.mode_actif === "api";
    const ok = await confirm({
      title: tn("materiel.edr.confirm_titre", choisies.length),
      message: t("materiel.edr.confirm_message", { entite: entiteObj?.nom || "-" }),
      confirmLabel: t("materiel.edr.confirm_bouton"),
      details: (
        <>
          <ul className="k-edr-liste-confirm" tabIndex={0} role="region" aria-label={t("materiel.edr.nouvelles_legende")}>
            {choisies.map((m) => {
              const cle = cleProposition(m);
              const typ = typesParCle[cle] || typeDefaut;
              return (
                <li key={cle}>
                  <Donnee>{m.nom_hote}</Donnee> - <Donnee>{typ}</Donnee>
                </li>
              );
            })}
          </ul>
          {optionMarqueDispo && (
            <label className="k-edr-option-confirm">
              <input
                type="checkbox"
                className="k-coche"
                defaultChecked={false}
                onChange={(e) => { choixMarqueRef.current = e.target.checked; }}
              />
              <span>
                {t("materiel.edr.opt_marque_modele")}{" "}
                <span className="muted">({t("materiel.edr.opt_marque_modele_aide", { taille: MAX_LIGNES_MARQUE_MODELE })})</span>
              </span>
            </label>
          )}
        </>
      ),
    });
    if (!ok) return;

    const completerMarqueModele = Boolean(optionMarqueDispo && choixMarqueRef.current);
    const paquets = construirePaquetsAcceptation(verif.payload, { completerMarqueModele });
    const noms = Object.fromEntries(choisies.map((m) => [cleProposition(m), m.nom_hote]));
    await avecVerrouSynchrone(verrouAction, async () => {
      setOccupe(true);
      const bilansReussis = [];
      let totalCrees = 0;
      let typeConflit = null;
      let erreurPartielle = null;
      try {
        for (let idx = 0; idx < paquets.length; idx += 1) {
          if (completerMarqueModele || paquets.length > 1) {
            setProgression({
              courant: idx + 1,
              total: paquets.length,
              crees: totalCrees,
              totalLignes: choisies.length,
            });
          }
          try {
            const res = await api.post("/edr/changements/accepter", paquets[idx]);
            if (!Array.isArray(res?.resultats)) {
              throw new Error("");
            }
            bilansReussis.push(res);
            totalCrees += Number(res?.nb_crees || 0);
            setSelection((cur) => retirerLignesTraiteesSelection(cur, res?.resultats));
          } catch (ex) {
            const bilan409 = extraireBilanConflit409(ex);
            if (bilan409) {
              bilansReussis.push(bilan409);
              totalCrees += Number(bilan409.nb_crees || 0);
              typeConflit = typeConflit === "generique" ? "generique" : (estConflitChangement(bilan409) ? "changement" : "generique");
              setSelection((cur) => retirerLignesTraiteesSelection(cur, bilan409.resultats));
              setDonnees((cur) => (cur ? {
                ...cur,
                propositions: appliquerPropositionsActuelles(cur.propositions, bilan409.resultats),
              } : cur));
            } else {
              const codeKikan = aCodeErreurKikan(ex);
              const msg = errorText(ex);
              if (codeKikan) {
                const nonTraitees = paquets.slice(idx).reduce((acc, pq) => acc + pq.lignes.length, 0);
                erreurPartielle = bilansReussis.length > 0
                  ? t("materiel.edr.echec_paquet_partiel", {
                      courant: idx + 1,
                      total: paquets.length,
                      deja_crees: tn("materiel.edr.nb_creees", totalCrees),
                      non_traitees: tn("materiel.edr.nb_non_traitees", nonTraitees),
                      motif: msg,
                    })
                  : msg;
              } else {
                erreurPartielle = bilansReussis.length > 0
                  ? t("materiel.edr.echec_paquet_incertain_partiel", {
                      courant: idx + 1,
                      total: paquets.length,
                      deja_crees: tn("materiel.edr.nb_creees", totalCrees),
                    })
                  : t("materiel.edr.echec_paquet_incertain");
              }
              break;
            }
          }
        }

        if (bilansReussis.length > 0) {
          const fusion = fusionnerBilansAcceptation(bilansReussis);
          setNomsBilan(noms);
          setBilan({ ...fusion, geste: "nouvelles" });
          if (typeConflit) setConflit409(typeConflit);
          if (!erreurPartielle && !typeConflit) setSelection(new Set());
          await charger();
        } else if (erreurPartielle) {
          await charger();
        }
        if (erreurPartielle) {
          setErreur(erreurPartielle);
        }
      } finally {
        setProgression(null);
        setOccupe(false);
      }
    });
  };

  const deciderLigne = async (p, action) => {
    await avecVerrouSynchrone(verrouAction, async () => {
      setOccupe(true);
      setErreur(null);
      setMessage(null);
      setConflit409(null);
      try {
        const chemin = action === "ignorer" ? "/edr/changements/ignorer" : "/edr/changements/plus-tard";
        await api.post(chemin, {
          lignes: [
            {
              source_id: p.source_id,
              id_edr: p.id_edr,
              genre: p.genre,
              empreinte: p.empreinte,
            },
          ],
        });
        const cle = cleProposition(p);
        setSelection((cur) => {
          const suivant = new Set(cur);
          suivant.delete(cle);
          return suivant;
        });
        setMessage(action === "ignorer" ? t("materiel.edr.msg_ignoree") : t("materiel.edr.msg_reportee"));
        await charger();
        if (voirDecisions) await chargerDecisions();
      } catch (ex) {
        const msg = errorText(ex);
        if (ex?.status === 409) {
          await charger();
          if (voirDecisions) await chargerDecisions();
        }
        setErreur(msg);
      } finally {
        setOccupe(false);
      }
    });
  };

  const retablirDecision = async (id) => {
    await avecVerrouSynchrone(verrouAction, async () => {
      setOccupe(true);
      setErreur(null);
      setMessage(null);
      try {
        await api.post("/edr/changements/decisions/retablir", { ids: [id] });
        setMessage(t("materiel.edr.msg_retablie"));
        await Promise.all([charger(), chargerDecisions()]);
      } catch (ex) {
        setErreur(errorText(ex));
      } finally {
        setOccupe(false);
      }
    });
  };

  if (chargement && !donnees) return <Loading label={t("materiel.edr.chargement")} />;

  const titre = <h1>{t("materiel.edr.titre")}</h1>;

  if (erreur && !donnees) {
    return (
      <div>
        {titre}
        <div className="card k-edr-avert" role="alert">{erreur}</div>
      </div>
    );
  }

  if (donnees && !donnees.source_active) {
    return (
      <div>
        {titre}
        <section className="card">
          <h2>{t("materiel.edr.desactivee_titre")}</h2>
          <p>{t("materiel.edr.desactivee_texte")}</p>
          <Link to={LIEN_SOURCE_EDR} className="k-btn k-btn-principal">
            {t("materiel.edr.ouvrir_parametrage")}
          </Link>
        </section>
      </div>
    );
  }

  const nbTotal = propositions.length;
  const nbMasquees = donnees?.nb_masquees || 0;
  const vuesOptions = [
    ["valider", nbTotal > 0 ? t("materiel.edr.vue_a_valider_nb", { n: nbTotal }) : t("materiel.edr.vue_a_valider")],
    ["ecarts", t("materiel.edr.vue_kikan_seulement")],
  ];

  const colonnesNouvelles = [
    {
      cle: "selection",
      titre: <span className="visually-hidden">{t("materiel.edr.col_selection")}</span>,
      classe: "k-edr-prop-col-case",
      rendu: (p) => {
        const cle = cleProposition(p);
        const coche = selection.has(cle);
        const desactive = occupe || (!coche && selection.size >= MAX_LIGNES_ACCEPTATION);
        return (
          <input
            type="checkbox"
            className="k-coche"
            checked={coche}
            disabled={desactive}
            aria-label={t("materiel.edr.selectionner_nom", { nom: p.nom_hote })}
            onChange={() => basculerLigne(p)}
          />
        );
      },
    },
    {
      cle: "machine",
      titre: t("materiel.edr.col_machine"),
      rendu: (p) => {
        const sys = [p.os_nom, p.os_version].filter(Boolean).join(" ");
        return (
          <div>
            <strong><Donnee>{p.nom_hote}</Donnee></strong>
            <div className="muted">
              <Donnee>{p.numero_serie || t("materiel.edr.sans_serie_texte")}</Donnee>
              {sys ? <> - <Donnee>{sys}</Donnee></> : null}
            </div>
          </div>
        );
      },
    },
    {
      cle: "etat",
      titre: t("materiel.edr.col_etat"),
      rendu: (p) => (
        <div>
          <BadgeStatut ton={TON_ETAT[p.etat] || "neutre"}>
            {t(`materiel.edr.etat.${p.etat || "absente"}`)}
          </BadgeStatut>
          {p.etat === "sans_serie" && (
            <div className="muted">{t("materiel.edr.doublon_sans_serie")}</div>
          )}
        </div>
      ),
    },
    {
      cle: "type",
      titre: t("materiel.edr.col_type_kikan"),
      rendu: (p) => {
        const cle = cleProposition(p);
        return (
          <select
            className="k-saisie k-edr-type-select"
            value={typesParCle[cle] || ""}
            disabled={occupe}
            aria-label={t("materiel.edr.type_pour_nom", { nom: p.nom_hote })}
            onChange={(e) => setTypesParCle((cur) => ({ ...cur, [cle]: e.target.value }))}
          >
            <option value="">{t("materiel.edr.type_a_choisir")}</option>
            {types.map((tp) => <option key={tp} value={tp}>{tp}</option>)}
          </select>
        );
      },
    },
    {
      cle: "gestes",
      titre: t("materiel.edr.col_gestes"),
      rendu: (p) => (
        <div className="k-edr-gestes">
          <Bouton disabled={occupe} onClick={() => deciderLigne(p, "ignorer")}>
            {t("materiel.edr.ignorer")}
          </Bouton>
          <Bouton disabled={occupe} onClick={() => deciderLigne(p, "plus_tard")}>
            {t("materiel.edr.plus_tard")}
          </Bouton>
        </div>
      ),
    },
  ];

  // PR 4/10 : nom_change (unitaire ou lot), serie_changee, rattachement et serie_double (unitaire + choix sans defaut).
  // plus_vue reste un simple signalement sans bouton Accepter.
  const aDesNomsChanges = evolutionsVisibles.some((p) => p.genre === "nom_change");
  const colonnesEvolutions = [
    ...(aDesNomsChanges
      ? [
          {
            cle: "selection",
            titre: <span className="visually-hidden">{t("materiel.edr.col_selection")}</span>,
            classe: "k-edr-prop-col-case",
            rendu: (p) => {
              if (p.genre !== "nom_change") return null;
              const cle = cleProposition(p);
              const coche = selectionNoms.has(cle);
              const desactive = occupe || (!coche && selectionNoms.size >= MAX_LIGNES_ACCEPTATION);
              return (
                <input
                  type="checkbox"
                  className="k-coche"
                  checked={coche}
                  disabled={desactive}
                  aria-label={t("materiel.edr.selectionner_nom", { nom: p.apres || p.nom_hote })}
                  onChange={() => basculerNom(p)}
                />
              );
            },
          },
        ]
      : []),
    {
      cle: "changement",
      titre: t("materiel.edr.col_changement"),
      rendu: (p) => (
        <div>
          <BadgeStatut ton={p.genre === "plus_vue" ? "neutre" : "info"}>
            {t(`materiel.edr.genre_singulier.${p.genre}`)}
          </BadgeStatut>
          <div className="muted">
            {p.groupable ? t("materiel.edr.groupable") : t("materiel.edr.un_par_un")}
          </div>
        </div>
      ),
    },
    {
      cle: "fiche",
      titre: t("materiel.edr.col_fiche"),
      rendu: (p) => {
        const fiches = fichesKikanPourProposition(p, assetsParId);
        if (estGenreChoixFiche(p)) {
          if (fiches.length === 0) {
            return <span className="muted">{t("materiel.edr.aucune_fiche_candidate")}</span>;
          }
          const cle = cleProposition(p);
          return (
            <select
              className="k-saisie k-edr-type-select"
              value={ficheParCle[cle] || ""}
              disabled={occupe}
              aria-label={t("materiel.edr.choisir_fiche_pour", { nom: p.nom_hote || p.id_edr })}
              onChange={(e) => setFicheParCle((cur) => ({ ...cur, [cle]: e.target.value }))}
            >
              <option value="">{t("materiel.edr.type_a_choisir")}</option>
              {fiches.map((f) => {
                const a = assetsParId.get(f.id);
                const etiquette = a?.numero_serie
                  ? `${f.nom || t("materiel.numero_id", { id: f.id })} (${a.numero_serie})`
                  : (f.nom || t("materiel.numero_id", { id: f.id }));
                return <option key={f.id} value={f.id}>{etiquette}</option>;
              })}
            </select>
          );
        }
        if (fiches.length === 0) return "-";
        const statutLibelle = p.genre === "utilisateur_different"
          ? (p.asset_statut === "affecte"
            ? t("materiel.edr.statut_affecte")
            : t("materiel.edr.statut_stock"))
          : null;
        return (
          <div>
            {fiches.map((f) => (
              <div key={f.id}>
                <Link to={`/materiel?asset=${f.id}`}>
                  <Donnee>{f.nom || t("materiel.numero_id", { id: f.id })}</Donnee>
                </Link>
              </div>
            ))}
            {statutLibelle && <div className="muted">{statutLibelle}</div>}
          </div>
        );
      },
    },
    {
      cle: "avant",
      titre: t("materiel.edr.col_avant"),
      rendu: (p) => {
        if (p.genre === "utilisateur_different") {
          return p.attributaire_actuel_nom
            ? <Donnee>{p.attributaire_actuel_nom}</Donnee>
            : <span className="muted">{t("materiel.edr.aucun_attributaire")}</span>;
        }
        if (p.genre === "plus_vue") {
          const dt = p.avant || p.derniere_vue_le;
          return dt
            ? <span className="chiffres">{t("materiel.edr.derniere_vue_le", { date: formaterDateHeure(dt) })}</span>
            : "-";
        }
        if (p.genre === "serie_changee") {
          return <Donnee>{p.avant || t("materiel.edr.sans_serie_texte")}</Donnee>;
        }
        if (p.genre === "rattachement" && p.asset_id != null) {
          const a = assetsParId.get(p.asset_id);
          return <Donnee>{a?.numero_serie || t("materiel.edr.sans_serie_texte")}</Donnee>;
        }
        if (p.genre === "serie_double") {
          const fiches = fichesKikanPourProposition(p, assetsParId);
          if (fiches.length === 0) return "-";
          return (
            <div>
              {fiches.map((f) => (
                <div key={f.id}>
                  <Link to={`/materiel?asset=${f.id}`}>
                    <Donnee>{f.nom || t("materiel.numero_id", { id: f.id })}</Donnee>
                  </Link>
                </div>
              ))}
            </div>
          );
        }
        if (p.genre === "nom_change") {
          const actuel = identifiantInterneFiche(p, assetsParId);
          const afficherRef = p.avant && p.avant !== actuel;
          return (
            <div>
              <Donnee>{actuel || t("materiel.edr.sans_identifiant_texte")}</Donnee>
              {afficherRef && <div className="muted"><Donnee>{t("materiel.edr.ref_edr_avant", { nom: p.avant })}</Donnee></div>}
            </div>
          );
        }
        return <Donnee>{p.avant || "-"}</Donnee>;
      },
    },
    {
      cle: "vu_edr",
      titre: t("materiel.edr.col_vu_edr"),
      rendu: (p) => {
        if (p.genre === "utilisateur_different") {
          return (
            <div>
              <Donnee>{p.utilisateur_reconnu_nom || "-"}</Donnee>
              {p.jours_observation != null && (
                <div className="muted">
                  <span className="chiffres">{tn("materiel.edr.vu_depuis_jours", p.jours_observation)}</span>
                </div>
              )}
            </div>
          );
        }
        if (p.genre === "plus_vue") {
          return (
            <div>
              {p.jours_absence != null
                ? <span className="chiffres">{tn("materiel.edr.plus_vue_depuis", p.jours_absence)}</span>
                : "-"}
              {p.nom_hote && <div className="muted"><Donnee>{p.nom_hote}</Donnee></div>}
            </div>
          );
        }
        const principal = p.apres || p.nom_hote || "-";
        const afficherNomEnSousLigne = p.nom_hote && p.apres && p.apres !== p.nom_hote;
        return (
          <div>
            <Donnee>{principal}</Donnee>
            {afficherNomEnSousLigne && <div className="muted"><Donnee>{p.nom_hote}</Donnee></div>}
          </div>
        );
      },
    },
    {
      cle: "gestes",
      titre: t("materiel.edr.col_gestes"),
      rendu: (p) => {
        const cle = cleProposition(p);
        const choixRequis = estGenreChoixFiche(p);
        const sansCandidat = choixRequis && (p.candidats_asset_ids || []).length === 0;
        const peutAccepter = estGenreAcceptable(p.genre) && !sansCandidat;
        const accepterDesactive = occupe || (choixRequis && !ficheParCle[cle]);
        const estUserDiff = p.genre === "utilisateur_different" && p.asset_id != null && p.utilisateur_reconnu_id != null;
        const ouvrirParcoursUser = () => {
          if (p.attributaire_actuel_id != null) {
            navigate("/renouveler", {
              state: { prefillEchange: { userId: p.attributaire_actuel_id, assetId: p.asset_id } },
            });
          } else {
            navigate("/remises", {
              state: { prefillRemise: { userId: p.utilisateur_reconnu_id, assetId: p.asset_id } },
            });
          }
        };
        return (
          <div className="k-edr-gestes">
            {estUserDiff && (
              <Bouton variante="principal" disabled={occupe} onClick={ouvrirParcoursUser}>
                {p.attributaire_actuel_id != null
                  ? t("materiel.edr.preparer_echange")
                  : t("materiel.edr.preparer_remise")}
              </Bouton>
            )}
            {peutAccepter && (
              <Bouton variante="principal" disabled={accepterDesactive} onClick={() => accepterEvolution(p)}>
                {t("materiel.edr.accepter")}
              </Bouton>
            )}
            <Bouton disabled={occupe} onClick={() => deciderLigne(p, "ignorer")}>
              {t("materiel.edr.ignorer")}
            </Bouton>
            <Bouton disabled={occupe} onClick={() => deciderLigne(p, "plus_tard")}>
              {t("materiel.edr.plus_tard")}
            </Bouton>
          </div>
        );
      },
    },
  ];

  const colonnesBilan = [
    {
      cle: "machine",
      titre: t("materiel.edr.col_machine"),
      rendu: (r) => {
        const cle = `${r.source_id}:${r.id_edr}:${r.genre}`;
        return <Donnee>{r.identifiant_interne || r.proposition_actuelle?.nom_hote || nomsBilan[cle] || r.id_edr}</Donnee>;
      },
    },
    {
      cle: "resultat",
      titre: t("materiel.edr.col_resultat"),
      rendu: (r) => (
        <BadgeStatut ton={r.statut === "conflit" ? "danger" : "ok"}>
          {r.statut === "cree"
            ? t("materiel.edr.statut_cree")
            : r.statut === "applique"
              ? t("materiel.edr.statut_applique")
              : t("materiel.edr.statut_conflit")}
        </BadgeStatut>
      ),
    },
    {
      cle: "detail",
      titre: t("materiel.edr.col_detail"),
      rendu: (r) => {
        if (r.message) return <Donnee>{r.message}</Donnee>;
        if (r.statut === "cree" && (r.marque || r.modele)) {
          return <Donnee>{[r.marque, r.modele].filter(Boolean).join(" ")}</Donnee>;
        }
        if (r.statut === "applique" && r.genre === "nom_change" && r.identifiant_interne) {
          return <Donnee>{t("materiel.edr.bilan_identifiant_ecrit", { identifiant: r.identifiant_interne })}</Donnee>;
        }
        return <Donnee>-</Donnee>;
      },
    },
  ];

  const colonnesDecisions = [
    {
      cle: "ligne",
      titre: t("materiel.edr.col_ligne"),
      rendu: (d) => (
        <span>
          {t(`materiel.edr.genre_singulier.${d.genre}`)} - <Donnee>{libelleMachineDecision(d, toutesPropositions)}</Donnee>
        </span>
      ),
    },
    {
      cle: "decision",
      titre: t("materiel.edr.col_decision"),
      rendu: (d) => (
        <span>
          {d.decision === "ignore"
            ? t("materiel.edr.decision_ignoree")
            : t("materiel.edr.decision_reportee", { date: formaterDateHeure(d.jusqu_au) })}
          {!d.active && <> ({t("materiel.edr.decision_expiree")})</>}
        </span>
      ),
    },
    {
      cle: "action",
      titre: t("materiel.edr.col_action"),
      rendu: (d) => (
        <Bouton disabled={occupe} onClick={() => retablirDecision(d.id)}>
          {t("materiel.edr.retablir")}
        </Bouton>
      ),
    },
  ];

  const colonnesKikan = [
    {
      cle: "materiel",
      titre: t("materiel.edr.col_materiel"),
      rendu: ({ asset }) => (
        <div>
          <Link to={`/materiel?asset=${asset.id}`}>
            <strong><Donnee>{asset.identifiant_interne || t("materiel.numero_id", { id: asset.id })}</Donnee></strong>
          </Link>
          {asset.numero_serie && <div className="muted k-id"><Donnee>{asset.numero_serie}</Donnee></div>}
        </div>
      ),
    },
    {
      cle: "type",
      titre: t("materiel.col.type"),
      rendu: ({ asset }) => <Donnee>{asset.type || "-"}</Donnee>,
    },
    {
      cle: "statut",
      titre: t("materiel.edr.col_statut"),
      rendu: ({ asset }) => <BadgeStatut domaine="materiel" code={asset.statut} />,
    },
    {
      cle: "derniere_vue",
      titre: t("materiel.edr.col_derniere_vue"),
      rendu: (item) => {
        if (item.etat_vue === "plus_vue" && item.derniere_vue_le) {
          return <span className="chiffres">{formaterDateHeure(item.derniere_vue_le)}</span>;
        }
        if (item.etat_vue === "rattachement_a_confirmer") {
          return <BadgeStatut ton="info">{t("materiel.edr.rattachement_a_confirmer")}</BadgeStatut>;
        }
        return <BadgeStatut ton="danger">{t("materiel.edr.absente_source")}</BadgeStatut>;
      },
    },
  ];

  return (
    <div>
      {titre}
      <Segmente
        libelle={t("materiel.edr.vues_libelle")}
        options={vuesOptions}
        valeur={vue}
        onChange={setVue}
        className="k-vues"
      />

      {donnees?.source_injoignable ? (
        <div className="card k-edr-avert" role="alert">
          <strong>{t("materiel.edr.injoignable_titre")}</strong>{" "}
          {donnees.derniere_lecture_le
            ? t("materiel.edr.injoignable_date", { date: formaterDateHeure(donnees.derniere_lecture_le) })
            : donnees.avertissement}
        </div>
      ) : (
        <p className="muted">
          {donnees?.derniere_lecture_le
            ? t("materiel.edr.derniere_lecture", { date: formaterDateHeure(donnees.derniere_lecture_le) })
            : t("materiel.edr.aucune_lecture")}
        </p>
      )}

      {conflit409 && (
        <div className="card k-edr-avert" role="alert">
          <strong>
            {conflit409 === "changement"
              ? t("materiel.edr.conflit_409_titre")
              : t("materiel.edr.conflit_409_generique_titre")}
          </strong>{" "}
          {conflit409 === "changement"
            ? t("materiel.edr.conflit_409_texte")
            : t("materiel.edr.conflit_409_generique_texte")}
        </div>
      )}

      {progression && (
        <div className="card" role="status" aria-live="polite">
          <p>
            {t("materiel.edr.progression_paquet", {
              courant: progression.courant,
              total: progression.total,
              crees: progression.crees,
              total_lignes: progression.totalLignes,
            })}
          </p>
          <progress value={progression.courant} max={progression.total} />
        </div>
      )}

      {erreur && <div className="card k-edr-avert" role="alert">{erreur}</div>}
      {message && <div className="card" role="status">{message}</div>}

      {vue === "valider" && bilan && (
        <section className="card">
          <p role="status">
            <strong>
              {cleResumeBilan(bilan.geste) === "materiel.edr.bilan_resume_appliquees"
                ? t("materiel.edr.bilan_resume_appliquees", {
                    appliquees: tn("materiel.edr.nb_appliquees", bilan.nb_appliques || 0),
                    conflits: tn("materiel.edr.nb_conflits", bilan.nb_conflits || 0),
                  })
                : t("materiel.edr.bilan_resume", {
                    creees: tn("materiel.edr.nb_creees", bilan.nb_crees || 0),
                    conflits: tn("materiel.edr.nb_conflits", bilan.nb_conflits || 0),
                  })}
            </strong>
          </p>
          <Tableau
            legende={t("materiel.edr.bilan_legende")}
            legendeMasquee
            colonnes={colonnesBilan}
            lignes={bilan.resultats}
            cleLigne={(r, i) => `${r.source_id}:${r.id_edr}:${i}`}
            empilable
          />
          <p>
            <Bouton onClick={() => { setBilan(null); setConflit409(null); }}>{t("materiel.edr.revenir_liste")}</Bouton>
          </p>
        </section>
      )}

      {vue === "valider" && !bilan && nbTotal === 0 && nbMasquees === 0 && (
        <section className="card">
          <h2>{t("materiel.edr.vide_titre")}</h2>
          <p>{t("materiel.edr.vide_texte")}</p>
          <Link to={LIEN_SOURCE_EDR} className="k-btn k-btn-principal">
            {t("materiel.edr.ouvrir_reglage")}
          </Link>
        </section>
      )}

      {vue === "valider" && !bilan && (nbTotal > 0 || nbMasquees > 0) && (
        <>
          <div className="card">
            <div className="k-edr-filtres">
              <label className="k-champ">
                <span className="k-libelle">{t("materiel.edr.filtre_genre")}</span>
                <select
                  className="k-saisie"
                  value={filtreGenre}
                  onChange={(e) => setFiltreGenre(e.target.value)}
                >
                  <option value="">{t("materiel.edr.filtre_tous")}</option>
                  {GENRES_CHANGEMENT.map((g) => (
                    <option key={g} value={g}>{t(`materiel.edr.genre.${g}`)}</option>
                  ))}
                </select>
              </label>

              <label className="k-champ">
                <span className="k-libelle">{t("materiel.edr.filtre_categorie")}</span>
                <select
                  className="k-saisie"
                  value={filtreCat}
                  onChange={(e) => setFiltreCat(e.target.value)}
                >
                  <option value="">{t("materiel.edr.filtre_toutes")}</option>
                  {CATEGORIES_FILTRE.map((c) => (
                    <option key={c} value={c}>{t(`materiel.edr.categorie.${c}`)}</option>
                  ))}
                </select>
              </label>

              <label className="k-champ">
                <span className="k-libelle">{t("materiel.edr.filtre_recherche")}</span>
                <input
                  className="k-saisie"
                  type="search"
                  value={recherche}
                  placeholder={t("materiel.edr.filtre_recherche_placeholder")}
                  onChange={(e) => setRecherche(e.target.value)}
                />
              </label>
            </div>
          </div>

          {(!filtreGenre || filtreGenre === "nouvelle_machine") && (
            <section>
              <h2>{t("materiel.edr.nouvelles_titre")}</h2>
              <div className="card">
                <div className="row">
                  <strong role="status">{tn("materiel.edr.selection_nb", selection.size)}</strong>
                  <Bouton
                    disabled={occupe}
                    onClick={() => setSelection((cur) => cocherAbsentesAffichees(cur, nouvellesVisibles))}
                  >
                    {t("materiel.edr.cocher_absentes")}
                  </Bouton>
                  <Bouton disabled={occupe || selection.size === 0} onClick={() => setSelection(new Set())}>
                    {t("materiel.edr.tout_decocher")}
                  </Bouton>
                </div>
                <div className="k-edr-filtres">
                  <label className="k-champ">
                    <span className="k-libelle">{t("materiel.edr.type_selection")}</span>
                    <select
                      className="k-saisie"
                      value={typeDefaut}
                      disabled={occupe}
                      onChange={(e) => setTypeDefaut(e.target.value)}
                    >
                      <option value="">{t("materiel.edr.type_garder")}</option>
                      {types.map((tp) => <option key={tp} value={tp}>{tp}</option>)}
                    </select>
                  </label>
                  <label className="k-champ">
                    <span className="k-libelle">{t("materiel.edr.entite")}</span>
                    <select
                      className="k-saisie"
                      value={entiteDefaut}
                      disabled={occupe}
                      onChange={(e) => setEntiteDefaut(e.target.value)}
                    >
                      <option value="">{t("materiel.edr.type_a_choisir")}</option>
                      {entites.map((ent) => <option key={ent.id} value={ent.id}>{ent.nom}</option>)}
                    </select>
                  </label>
                  <Bouton
                    variante="principal"
                    disabled={occupe || selection.size === 0}
                    onClick={accepterSelection}
                  >
                    {t("materiel.edr.accepter_selection")}
                  </Bouton>
                </div>
                <p className="muted">{t("materiel.edr.plafond_selection", { max: MAX_LIGNES_ACCEPTATION })}</p>
              </div>
              <Tableau
                legende={t("materiel.edr.nouvelles_legende")}
                legendeMasquee
                colonnes={colonnesNouvelles}
                lignes={nouvellesVisibles}
                cleLigne={cleProposition}
                vide={t("materiel.edr.aucune_ligne")}
                empilable
              />
            </section>
          )}

          {filtreGenre !== "nouvelle_machine" && (
            <section>
              <h2>{t("materiel.edr.evolutions_titre")}</h2>
              {aDesNomsChanges && (
                <div className="card">
                  <div className="row">
                    <strong role="status">{tn("materiel.edr.selection_noms_nb", selectionNoms.size)}</strong>
                    <Bouton disabled={occupe || selectionNoms.size === 0} onClick={() => setSelectionNoms(new Set())}>
                      {t("materiel.edr.tout_decocher")}
                    </Bouton>
                    <Bouton
                      variante="principal"
                      disabled={occupe || selectionNoms.size === 0}
                      onClick={accepterNomsSelection}
                    >
                      {t("materiel.edr.accepter_noms_selection")}
                    </Bouton>
                  </div>
                </div>
              )}
              <Tableau
                legende={t("materiel.edr.evolutions_legende")}
                legendeMasquee
                colonnes={colonnesEvolutions}
                lignes={evolutionsVisibles}
                cleLigne={cleProposition}
                vide={t("materiel.edr.aucune_ligne")}
                empilable
              />
            </section>
          )}

          <p>
            <Bouton onClick={() => setVoirDecisions((v) => !v)}>
              {voirDecisions
                ? t("materiel.edr.cacher_masquees", { n: nbMasquees })
                : t("materiel.edr.voir_masquees", { n: nbMasquees })}
            </Bouton>
          </p>

          {voirDecisions && (
            chargementDecisions ? (
              <Loading label={t("materiel.edr.chargement")} />
            ) : (
              <Tableau
                legende={t("materiel.edr.masquees_legende")}
                legendeMasquee
                colonnes={colonnesDecisions}
                lignes={decisions}
                cleLigne={(d) => d.id}
                vide={t("materiel.edr.aucune_ligne")}
                empilable
              />
            )
          )}
        </>
      )}

      {vue === "ecarts" && (
        <section>
          <p className="muted">
            {t("materiel.edr.kikan_intro", { jours: donnees?.seuil_obsolescence_jours ?? 30 })}
          </p>
          {chargementKikan ? (
            <Loading label={t("materiel.edr.chargement")} />
          ) : erreurKikan ? (
            <div className="card k-edr-avert" role="alert">
              <p>{erreurKikan}</p>
              <p>
                <Bouton onClick={chargerKikanSeulement}>{t("materiel.edr.reessayer")}</Bouton>
              </p>
            </div>
          ) : kikanData && kikanData.typesSuivisNoms.length === 0 ? (
            <div className="card">
              <p>{t("materiel.edr.kikan_aucun_type")}</p>
              <Link to={LIEN_SOURCE_EDR} className="k-btn k-btn-secondaire">
                {t("materiel.edr.ouvrir_parametrage")}
              </Link>
            </div>
          ) : kikanData ? (
            <Tableau
              legende={t("materiel.edr.kikan_legende")}
              legendeMasquee
              colonnes={colonnesKikan}
              lignes={ecartsKikan}
              cleLigne={(item) => item.asset.id}
              vide={t("materiel.edr.kikan_vide")}
              empilable
            />
          ) : null}
        </section>
      )}
    </div>
  );
}
