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
import { Link } from "react-router-dom";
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
  appliquerPropositionsActuelles,
  calculerVusParKikanSeulement,
  cleProposition,
  cocherAbsentesAffichees,
  extraireBilanConflit409,
  filtrerEvolutions,
  filtrerNouvelles,
  validerAcceptation,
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

// Ecran « Changements EDR » (PR 3/10) sous Parc > Materiel, reserve au role informatique.
// Vues : « A valider » (nouvelles machines avec acceptation par lot <= 200 + evolutions sans bouton Accepter en PR 3)
// et « Vus par Kikan seulement ».
export default function ChangementsEdr() {
  const confirm = useConfirm();
  const { recharger: rechargerCompteurs } = useCompteurs();
  const verrouAction = useRef(false);

  const [vue, setVue] = useState("valider"); // "valider" | "ecarts"
  const [donnees, setDonnees] = useState(null);
  const [types, setTypes] = useState([]);
  const [entites, setEntites] = useState([]);
  const [chargement, setChargement] = useState(true);
  const [erreur, setErreur] = useState(null);
  const [message, setMessage] = useState(null);
  const [conflit409, setConflit409] = useState(false);

  // Filtres (vue A valider)
  const [filtreGenre, setFiltreGenre] = useState("");
  const [filtreCat, setFiltreCat] = useState("");
  const [recherche, setRecherche] = useState("");

  // Selection nouvelles machines
  const [selection, setSelection] = useState(() => new Set());
  const [typesParCle, setTypesParCle] = useState({});
  const [typeDefaut, setTypeDefaut] = useState("");
  const [entiteDefaut, setEntiteDefaut] = useState("");
  const [bilan, setBilan] = useState(null);
  const [occupe, setOccupe] = useState(false);

  // Decisions (ignorees / reportees)
  const [voirDecisions, setVoirDecisions] = useState(false);
  const [decisions, setDecisions] = useState([]);
  const [chargementDecisions, setChargementDecisions] = useState(false);

  // Vue « Vus par Kikan seulement »
  const [kikanData, setKikanData] = useState(null);
  const [chargementKikan, setChargementKikan] = useState(false);

  const charger = useCallback(async () => {
    setChargement(true);
    setErreur(null);
    try {
      const [ch, ts, ents] = await Promise.all([
        api.get("/edr/changements"),
        api.get("/assets/catalogue/types").catch(() => []),
        api.get("/entites").catch(() => []),
      ]);
      setDonnees(ch);
      setTypes(Array.isArray(ts) ? ts : []);
      setEntites(Array.isArray(ents) ? ents : []);
      const clesValides = new Set((ch?.propositions || []).filter((p) => p.genre === "nouvelle_machine").map(cleProposition));
      setSelection((cur) => new Set([...cur].filter((k) => clesValides.has(k))));
    } catch (ex) {
      setErreur(errorText(ex));
    } finally {
      setChargement(false);
    }
  }, []);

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
    setErreur(null);
    try {
      const [reglages, assets, typesComplets] = await Promise.all([
        api.get("/edr/reglages"),
        api.get("/assets"),
        api.get("/parametres/types"),
      ]);
      const idsSuivis = new Set(reglages?.types_materiel_suivis_ids || []);
      const nomsSuivis = (Array.isArray(typesComplets) ? typesComplets : [])
        .filter((tp) => idsSuivis.has(tp.id))
        .map((tp) => tp.nom);
      setKikanData({
        assets: Array.isArray(assets) ? assets : [],
        typesSuivisNoms: nomsSuivis,
      });
    } catch (ex) {
      setErreur(errorText(ex));
    } finally {
      setChargementKikan(false);
    }
  }, []);

  useEffect(() => { charger(); }, [charger]);

  useEffect(() => {
    if (vue === "ecarts" && donnees?.source_active && !kikanData && !chargementKikan) {
      chargerKikanSeulement();
    }
  }, [vue, donnees?.source_active, kikanData, chargementKikan, chargerKikanSeulement]);

  useEffect(() => {
    if (voirDecisions && donnees?.source_active) {
      chargerDecisions();
    }
  }, [voirDecisions, donnees?.source_active, chargerDecisions]);

  const propositions = donnees?.propositions || [];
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
      donnees.propositions,
      kikanData.typesSuivisNoms,
    );
  }, [kikanData, donnees]);

  const basculerLigne = (p) => {
    const cle = cleProposition(p);
    setSelection((cur) => {
      const suivant = new Set(cur);
      if (suivant.has(cle)) suivant.delete(cle);
      else if (suivant.size < MAX_LIGNES_ACCEPTATION) suivant.add(cle);
      return suivant;
    });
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
    setConflit409(false);
    if (!verif.ok) {
      if (verif.code === "entite") setErreur(t("materiel.edr.err_entite"));
      else if (verif.code === "types") setErreur(t("materiel.edr.err_types", { noms: verif.manquants.join(", ") }));
      else if (verif.code === "plafond") setErreur(t("materiel.edr.err_plafond", { max: MAX_LIGNES_ACCEPTATION }));
      return;
    }

    const entiteObj = entites.find((e) => String(e.id) === String(entiteDefaut));
    const ok = await confirm({
      title: tn("materiel.edr.confirm_titre", choisies.length),
      message: t("materiel.edr.confirm_message", { entite: entiteObj?.nom || "-" }),
      confirmLabel: t("materiel.edr.confirm_bouton"),
      details: (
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
      ),
    });
    if (!ok) return;

    await avecVerrouSynchrone(verrouAction, async () => {
      setOccupe(true);
      try {
        const res = await api.post("/edr/changements/accepter", verif.payload);
        setBilan(res);
        setSelection(new Set());
        rechargerCompteurs(true);
        await charger();
      } catch (ex) {
        const bilan409 = extraireBilanConflit409(ex);
        if (bilan409) {
          setConflit409(true);
          setBilan(bilan409.nb_crees > 0 ? bilan409 : null);
          setDonnees((cur) => (cur ? {
            ...cur,
            propositions: appliquerPropositionsActuelles(cur.propositions, bilan409.resultats),
          } : cur));
          rechargerCompteurs(true);
          if (bilan409.nb_crees > 0) {
            await charger();
          }
        } else {
          setErreur(errorText(ex));
        }
      } finally {
        setOccupe(false);
      }
    });
  };

  const deciderLigne = async (p, action) => {
    await avecVerrouSynchrone(verrouAction, async () => {
      setOccupe(true);
      setErreur(null);
      setMessage(null);
      setConflit409(false);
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
        rechargerCompteurs(true);
        await charger();
        if (voirDecisions) await chargerDecisions();
      } catch (ex) {
        setErreur(errorText(ex));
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
        rechargerCompteurs(true);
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

  const nbTotal = donnees?.total_propositions || 0;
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

  // PR 3/10 : nom_change, serie_changee, rattachement, serie_double et plus_vue s'affichent SANS bouton Accepter.
  const colonnesEvolutions = [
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
      rendu: (p) => (
        <div>
          <Donnee>{p.nom_hote}</Donnee>
          {p.asset_id && (
            <div>
              <Link to={`/materiel?asset=${p.asset_id}`} className="k-lien-discret">
                {t("materiel.edr.voir_fiche")}
              </Link>
            </div>
          )}
        </div>
      ),
    },
    {
      cle: "avant",
      titre: t("materiel.edr.col_avant"),
      rendu: (p) => <Donnee>{p.avant || "-"}</Donnee>,
    },
    {
      cle: "vu_edr",
      titre: t("materiel.edr.col_vu_edr"),
      rendu: (p) => (
        <div>
          <Donnee>{p.apres || "-"}</Donnee>
          {p.genre === "plus_vue" && p.derniere_vue_le && (
            <div className="muted chiffres">{formaterDateHeure(p.derniere_vue_le)}</div>
          )}
        </div>
      ),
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

  const colonnesBilan = [
    {
      cle: "machine",
      titre: t("materiel.edr.col_machine"),
      rendu: (r) => <Donnee>{r.identifiant_interne || r.id_edr}</Donnee>,
    },
    {
      cle: "resultat",
      titre: t("materiel.edr.col_resultat"),
      rendu: (r) => (
        <BadgeStatut ton={r.statut === "cree" ? "ok" : "danger"}>
          {r.statut === "cree" ? t("materiel.edr.statut_cree") : t("materiel.edr.statut_conflit")}
        </BadgeStatut>
      ),
    },
    {
      cle: "detail",
      titre: t("materiel.edr.col_detail"),
      rendu: (r) => <Donnee>{r.message || "-"}</Donnee>,
    },
  ];

  const colonnesDecisions = [
    {
      cle: "ligne",
      titre: t("materiel.edr.col_ligne"),
      rendu: (d) => (
        <span>
          {t(`materiel.edr.genre_singulier.${d.genre}`)} - <Donnee>{d.id_edr}</Donnee>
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
      rendu: (item) => (
        item.jamais_vue
          ? <BadgeStatut ton="danger">{t("materiel.edr.jamais_vue")}</BadgeStatut>
          : <span className="chiffres">{formaterDateHeure(item.derniere_vue_le)}</span>
      ),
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
          <strong>{t("materiel.edr.conflit_409_titre")}</strong>{" "}
          {t("materiel.edr.conflit_409_texte")}
        </div>
      )}

      {erreur && <div className="card k-edr-avert" role="alert">{erreur}</div>}
      {message && <div className="card" role="status">{message}</div>}

      {vue === "valider" && bilan && (
        <section className="card">
          <p role="status">
            <strong>
              {t("materiel.edr.bilan_resume", {
                creees: tn("materiel.edr.nb_creees", bilan.nb_crees),
                conflits: tn("materiel.edr.nb_conflits", bilan.nb_conflits),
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
            <Bouton onClick={() => setBilan(null)}>{t("materiel.edr.revenir_liste")}</Bouton>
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
          ) : kikanData && kikanData.typesSuivisNoms.length === 0 ? (
            <div className="card">
              <p>{t("materiel.edr.kikan_aucun_type")}</p>
              <Link to={LIEN_SOURCE_EDR} className="k-btn k-btn-secondaire">
                {t("materiel.edr.ouvrir_parametrage")}
              </Link>
            </div>
          ) : (
            <Tableau
              legende={t("materiel.edr.kikan_legende")}
              legendeMasquee
              colonnes={colonnesKikan}
              lignes={ecartsKikan}
              cleLigne={(item) => item.asset.id}
              vide={t("materiel.edr.kikan_vide")}
              empilable
            />
          )}
        </section>
      )}
    </div>
  );
}
