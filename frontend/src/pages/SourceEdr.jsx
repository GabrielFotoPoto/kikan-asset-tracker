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

import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorText } from "../api.js";
import { useAuth } from "../auth.jsx";
import { fusionnerServeurEtSaisie } from "../baisseConservation.js";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import TableSourcesEdr from "../components/edr/TableSourcesEdr.jsx";
import CarteParametre, { useSuivreLienParametrage } from "../components/parametres/CarteParametre.jsx";
import { Loading, MessageErreur } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import {
  BORNES_DERNIER_UTILISATEUR_EDR,
  BORNES_REGLAGES_API_EDR,
  BORNES_REGLAGES_EDR,
  CHAMPS_REGLAGES_API,
  CHAMPS_REGLAGES_CSV,
  COMPTES_IGNORES_DEFAUT_EDR,
  MAX_LONGUEUR_MOTIF_OU_EDR,
  MAX_LONGUEUR_URL_API_EDR,
  MAX_REGLES_OU_EDR,
  avecVerrouSynchrone,
  correspondanceOuModifiee,
  doitDemarrerSondageApi,
  enregistrerReglagesEdr,
  executerAvecRechargementSources,
  messageErreurActionApiEdr,
  normaliserCorrespondanceOuEdr,
  peutTesterOuSynchroniserApi,
  sonderEtatApiEdr,
  typesMaterielAffichablesEdr,
  validerCorrespondanceOuEdr,
  validerReglagesDernierUtilisateurEdr,
  validerReglagesEdr,
  variablesEnvManquantesEdr,
} from "../edrSource.js";
import { t, tn } from "../i18n.js";
import { empreinte, estModifie } from "../parametrage.js";

const LIEN_IMPORT_EDR = "/import?source=edr";

function formDepuisReglages(r) {
  return {
    actif: Boolean(r.actif),
    mode: r.mode === "api" ? "api" : "csv",
    url_api: String(r.url_api || ""),
    frequence_heures: String(r.frequence_heures ?? BORNES_REGLAGES_API_EDR.frequence_heures.defaut),
    delai_nouvel_essai_minutes: String(r.delai_nouvel_essai_minutes ?? BORNES_REGLAGES_API_EDR.delai_nouvel_essai_minutes.defaut),
    duree_max_minutes: String(r.duree_max_minutes ?? BORNES_REGLAGES_API_EDR.duree_max_minutes.defaut),
    lire_cves: r.lire_cves !== false,
    lire_logiciels: r.lire_logiciels !== false,
    seuil_obsolescence_jours: String(r.seuil_obsolescence_jours),
    seuil_alerte_heures: String(r.seuil_alerte_heures),
    conservation_jours: String(r.conservation_jours),
    conservation_sans_lecture_jours: String(r.conservation_sans_lecture_jours),
    max_cves_par_machine: String(r.max_cves_par_machine ?? BORNES_REGLAGES_EDR.max_cves_par_machine.defaut),
    max_cves_total: String(r.max_cves_total ?? BORNES_REGLAGES_EDR.max_cves_total.defaut),
    max_logiciels_par_machine: String(r.max_logiciels_par_machine ?? BORNES_REGLAGES_EDR.max_logiciels_par_machine.defaut),
    types_materiel_suivis_ids: [...(r.types_materiel_suivis_ids || [])].map(Number).sort((a, b) => a - b),
  };
}

function formUserDepuisReglages(r) {
  const motifs = Array.isArray(r?.comptes_ignores) ? r.comptes_ignores : [...COMPTES_IGNORES_DEFAUT_EDR];
  return {
    suivre_dernier_utilisateur: Boolean(r?.suivre_dernier_utilisateur),
    seuil_dernier_utilisateur_jours: String(
      r?.seuil_dernier_utilisateur_jours ?? BORNES_DERNIER_UTILISATEUR_EDR.seuil_dernier_utilisateur_jours.defaut,
    ),
    conservation_dernier_utilisateur_jours: String(
      r?.conservation_dernier_utilisateur_jours ?? BORNES_DERNIER_UTILISATEUR_EDR.conservation_dernier_utilisateur_jours.defaut,
    ),
    comptes_ignores_texte: motifs.join(", "),
  };
}

// Reglages de la source d'inventaire et de vulnerabilites (EDR, lot E2b).
// Reserve au role informatique ; un echec de chargement n'affiche jamais les valeurs par defaut.
export default function SourceEdr({ setErr, setMsg }) {
  const { user } = useAuth();
  const confirm = useConfirm();
  const suivreLien = useSuivreLienParametrage();
  const ancreRef = useRef(null);
  const champsRefs = useRef({});
  const verrouReglagesRef = useRef(false);
  const verrouOuRef = useRef(false);
  const verrouUserRef = useRef(false);
  const verrouTestApiRef = useRef(false);
  const sondageCtrlRef = useRef(null);

  const [testApiOccupe, setTestApiOccupe] = useState(false);
  const [msgTestApi, setMsgTestApi] = useState(null);
  const [errTestApi, setErrTestApi] = useState(null);

  const [etat, setEtat] = useState("chargement"); // "chargement" | "pret" | "erreur"
  const [errChargement, setErrChargement] = useState(null);
  const [reglagesServeur, setReglagesServeur] = useState(null);
  const [etatApi, setEtatApi] = useState(null);
  const [typesMateriel, setTypesMateriel] = useState([]);
  const [form, setForm] = useState(null);
  const [refReglages, setRefReglages] = useState(null);
  const [erreursChamps, setErreursChamps] = useState({});
  const [lignesOu, setLignesOu] = useState([]);
  const [erreursOu, setErreursOu] = useState({});
  const [ouOccupe, setOuOccupe] = useState(false);
  const [ouMsg, setOuMsg] = useState(null);
  const [ouErr, setOuErr] = useState(null);
  const [formUser, setFormUser] = useState(() => formUserDepuisReglages(null));
  const [refUser, setRefUser] = useState(() => empreinte(formUserDepuisReglages(null)));
  const [infoSalariesConfirmee, setInfoSalariesConfirmee] = useState(false);
  const [afficherErreursUser, setAfficherErreursUser] = useState(false);
  const [userOccupe, setUserOccupe] = useState(false);
  const [userMsg, setUserMsg] = useState(null);
  const [userErr, setUserErr] = useState(null);

  const [sources, setSources] = useState([]);
  const [errRechargementSources, setErrRechargementSources] = useState(null);
  const [rechargementOccupe, setRechargementOccupe] = useState(false);

  const autorise = user?.role === "informatique";
  const charge = etat === "pret" && reglagesServeur !== null && form !== null;

  const chargerTout = async () => {
    setEtat("chargement");
    setErrChargement(null);
    try {
      const [reg, srcs, types, apiEtat] = await Promise.all([
        api.get("/edr/reglages"),
        api.get("/edr/sources"),
        api.get("/parametres/types"),
        api.get("/edr/api/etat"),
      ]);
      const f = formDepuisReglages(reg);
      setReglagesServeur(reg);
      setEtatApi(apiEtat);
      setTypesMateriel(Array.isArray(types) ? types : []);
      setForm(f);
      setRefReglages(empreinte(f));
      setErreursChamps({});
      setLignesOu(normaliserCorrespondanceOuEdr(reg.correspondance_ou));
      setErreursOu({});
      setOuMsg(null);
      setOuErr(null);
      const fu = formUserDepuisReglages(reg);
      setFormUser(fu);
      setRefUser(empreinte(fu));
      setInfoSalariesConfirmee(false);
      setAfficherErreursUser(false);
      setUserMsg(null);
      setUserErr(null);
      setSources(srcs);
      setErrRechargementSources(null);
      setEtat("pret");
    } catch (ex) {
      setErrChargement(errorText(ex));
      setEtat("erreur");
    }
  };

  // Recharge uniquement la liste des sources apres un import ou une suppression : ne touche jamais
  // au brouillon des reglages en cours de saisie.
  const rechargerSources = async () => {
    const srcs = await api.get("/edr/sources");
    setSources(srcs);
    setErrRechargementSources(null);
  };

  const reessayerRechargementSources = async () => {
    if (rechargementOccupe) return;
    setRechargementOccupe(true);
    try {
      await rechargerSources();
    } catch (ex) {
      setErrRechargementSources(errorText(ex));
    } finally {
      setRechargementOccupe(false);
    }
  };

  const arreterSondage = () => {
    if (sondageCtrlRef.current) {
      sondageCtrlRef.current.abort();
      sondageCtrlRef.current = null;
    }
  };

  const demarrerSondageEtatApi = () => {
    arreterSondage();
    const ctrl = new AbortController();
    sondageCtrlRef.current = ctrl;
    sonderEtatApiEdr({
      lireEtat: () => api.get("/edr/api/etat"),
      onEtat: (maj) => setEtatApi(maj),
      onTermine: async () => {
        if (sondageCtrlRef.current === ctrl) sondageCtrlRef.current = null;
        try {
          await rechargerSources();
        } catch (ex) {
          setErrRechargementSources(errorText(ex));
        }
      },
      onErreur: () => {
        if (sondageCtrlRef.current === ctrl) sondageCtrlRef.current = null;
        setEtatApi((prev) => (prev ? { ...prev, en_cours: false } : prev));
        setMsgTestApi(null);
        setErrTestApi(t("jetons.edr.api_sondage_interrompu"));
      },
      signal: ctrl.signal,
    });
  };

  useEffect(() => {
    if (autorise) chargerTout();
  }, [autorise]);

  useEffect(() => {
    if (!sondageCtrlRef.current && doitDemarrerSondageApi({ etatApi })) {
      demarrerSondageEtatApi();
    }
  }, [etatApi?.en_cours]);

  useEffect(() => () => arreterSondage(), []);

  useEffect(() => {
    if (charge && window.location.hash === "#source-edr") {
      ancreRef.current?.scrollIntoView({ behavior: "auto", block: "start" });
    }
  }, [charge]);

  if (!autorise) return null;

  if (etat === "chargement") {
    return (
      <div id="source-edr" ref={ancreRef} className="k-pleine">
        <Loading label={t("jetons.edr.chargement")} />
      </div>
    );
  }

  if (etat === "erreur") {
    return (
      <div id="source-edr" ref={ancreRef} className="k-pleine">
        <CarteParametre titre={t("jetons.edr.titre")}>
          <MessageErreur>{errChargement || t("jetons.edr.erreur_chargement")}</MessageErreur>
          <div className="k-rangee">
            <Bouton onClick={chargerTout}>{t("jetons.edr.reessayer")}</Bouton>
          </div>
        </CarteParametre>
      </div>
    );
  }

  const saisirChamp = (cle) => (e) => {
    const val = e.target.value;
    setForm((prev) => ({ ...prev, [cle]: val }));
    if (erreursChamps[cle]) {
      setErreursChamps((prev) => {
        const next = { ...prev };
        delete next[cle];
        return next;
      });
    }
  };

  const enregistrerReglages = async (e) => {
    e.preventDefault();
    if (!charge) return;
    await avecVerrouSynchrone(verrouReglagesRef, async () => {
      setErr(null);
      setMsg(null);
      const check = validerReglagesEdr(form);
      if (!check.valide) {
        setErreursChamps(check.erreurs);
        const ordre = form.mode === "api"
          ? ["url_api", ...CHAMPS_REGLAGES_API, ...CHAMPS_REGLAGES_CSV]
          : CHAMPS_REGLAGES_CSV;
        const premier = ordre.find((c) => check.erreurs[c]);
        if (premier) champsRefs.current[premier]?.focus();
        return;
      }
      try {
        const res = await enregistrerReglagesEdr({
          enregistre: reglagesServeur,
          saisie: check.valeurs,
          lireServeur: () => api.get("/edr/reglages"),
          confirmerBaisse: ({ message }) => confirm({
            title: t("jetons.edr.confirm_baisse_conservation_titre"),
            message,
            confirmLabel: t("jetons.edr.confirm_baisse_conservation_btn"),
            danger: true,
          }),
          envoyer: (corps) => api.put("/edr/reglages", corps),
        });
        if (!res.enregistre) {
          if (res.annule && res.maj) {
            const fFrais = formDepuisReglages(res.maj);
            const fAvant = refReglages ? JSON.parse(refReglages) : formDepuisReglages(reglagesServeur);
            setReglagesServeur(res.maj);
            setRefReglages(empreinte(fFrais));
            setForm(fusionnerServeurEtSaisie(fAvant, form, fFrais));
          } else if (res.sansChangement) {
            setMsg(t("jetons.edr.msg_reglages_enregistres"));
          }
          return;
        }
        const f = formDepuisReglages(res.maj);
        setReglagesServeur(res.maj);
        setForm(f);
        setRefReglages(empreinte(f));
        setErreursChamps({});
        setMsg(t("jetons.edr.msg_reglages_enregistres"));
        try {
          const apiEtat = await api.get("/edr/api/etat");
          setEtatApi(apiEtat);
        } catch {
          // Etat API rafraichi au prochain chargement ou clic.
        }
      } catch (ex) {
        setErr(errorText(ex));
      }
    });
  };

  const annulerReglages = () => {
    if (!refReglages) return;
    setForm(JSON.parse(refReglages));
    setErreursChamps({});
  };

  const listeDesynchronisee = Boolean(errRechargementSources);

  const supprimerSource = async (src) => {
    const ok = await confirm({
      title: t("jetons.edr.confirm_supp_titre", { nom: src.nom }),
      message: tn("jetons.edr.confirm_supp_msg", src.nb_machines, {
        nom: src.nom,
        cves: tn("jetons.edr.nb_cves", src.nb_cves),
        logiciels: tn("jetons.edr.nb_logiciels", src.nb_logiciels),
      }),
      confirmLabel: t("jetons.edr.confirm_supp_btn"),
      danger: true,
    });
    if (!ok) return;
    setErrRechargementSources(null);
    setErr(null);
    setMsg(null);
    try {
      const { erreurRechargement } = await executerAvecRechargementSources(
        () => api.del(`/edr/sources/${src.id}`),
        rechargerSources,
      );
      setMsg(t("jetons.edr.msg_source_supprimee", { nom: src.nom }));
      if (erreurRechargement) setErrRechargementSources(errorText(erreurRechargement));
    } catch (ex) {
      setErr(errorText(ex));
    }
  };

  const modeApi = form.mode === "api";
  const modeEnregistre = reglagesServeur.mode === "api" ? "api" : "csv";
  const reglagesModifies = estModifie(refReglages, form);
  const varsManquantes = variablesEnvManquantesEdr(etatApi);
  const peutTesterApi = peutTesterOuSynchroniserApi(reglagesServeur, etatApi, {
    modifie: reglagesModifies,
    occupe: testApiOccupe,
  });

  const testerConnexionApi = async () => {
    await avecVerrouSynchrone(verrouTestApiRef, async () => {
      setErrTestApi(null);
      setMsgTestApi(null);
      setTestApiOccupe(true);
      try {
        const res = await api.post("/edr/api/tester");
        if (res.ok) {
          setMsgTestApi(t("jetons.edr.api_test_ok", {
            cves: res.etat_cves === "non_lue" ? t("jetons.edr.api_non_lue") : t("jetons.edr.api_lue"),
            logiciels: res.etat_logiciels === "non_lue" ? t("jetons.edr.api_non_lue") : t("jetons.edr.api_lue"),
          }));
        } else {
          setErrTestApi(t("jetons.edr.api_test_echec", { motif: res.motif || "" }));
        }
      } catch (ex) {
        setErrTestApi(messageErreurActionApiEdr(ex, "tester"));
        if (doitDemarrerSondageApi({ erreur: ex })) {
          setEtatApi((prev) => (prev ? { ...prev, en_cours: true } : prev));
          demarrerSondageEtatApi();
        }
      } finally {
        setTestApiOccupe(false);
      }
    });
  };

  const basculerTypeSuivi = (typeId) => {
    setForm((prev) => {
      const courant = new Set(prev.types_materiel_suivis_ids || []);
      if (courant.has(typeId)) courant.delete(typeId);
      else courant.add(typeId);
      return { ...prev, types_materiel_suivis_ids: Array.from(courant).sort((a, b) => a - b) };
    });
  };

  const typesVisibles = typesMaterielAffichablesEdr(typesMateriel, form.types_materiel_suivis_ids);
  const typesSelectionnes = new Set(form.types_materiel_suivis_ids || []);
  const ouModifie = correspondanceOuModifiee(reglagesServeur?.correspondance_ou, lignesOu);

  const ajouterRegleOu = () => {
    if (lignesOu.length >= MAX_REGLES_OU_EDR) return;
    setLignesOu((cur) => [...cur, { ou: "", type_id: null }]);
    setOuMsg(null);
    setOuErr(null);
  };

  const modifierRegleOu = (idx, champ, valeur) => {
    setLignesOu((cur) => cur.map((l, i) => (i === idx ? { ...l, [champ]: valeur } : l)));
    setErreursOu((cur) => {
      const cle = champ === "ou" ? idx : `type_${idx}`;
      if (!(cle in cur)) return cur;
      const copie = { ...cur };
      delete copie[cle];
      return copie;
    });
    setOuMsg(null);
    setOuErr(null);
  };

  const supprimerRegleOu = (idx) => {
    setLignesOu((cur) => cur.filter((_, i) => i !== idx));
    setErreursOu({});
    setOuMsg(null);
    setOuErr(null);
  };

  const annulerCorrespondanceOu = () => {
    setLignesOu(normaliserCorrespondanceOuEdr(reglagesServeur?.correspondance_ou));
    setErreursOu({});
    setOuMsg(null);
    setOuErr(null);
  };

  const enregistrerCorrespondanceOu = async (e) => {
    e?.preventDefault();
    setOuMsg(null);
    setOuErr(null);
    const { valide, erreurs, valeurs } = validerCorrespondanceOuEdr(lignesOu);
    if (!valide) {
      setErreursOu(erreurs);
      return;
    }
    setErreursOu({});
    await avecVerrouSynchrone(verrouOuRef, async () => {
      setOuOccupe(true);
      try {
        const res = await api.put("/edr/reglages", { correspondance_ou: valeurs });
        setReglagesServeur(res);
        setLignesOu(normaliserCorrespondanceOuEdr(res.correspondance_ou));
        setOuMsg(t("jetons.edr.ou_msg_enregistre"));
        setMsg?.(t("jetons.edr.ou_msg_enregistre"));
      } catch (ex) {
        setOuErr(errorText(ex));
      } finally {
        setOuOccupe(false);
      }
    });
  };

  return (
    <>
      <div id="source-edr" ref={ancreRef} className="k-pleine">
        <div className="k-encadre neutre k-encadre-liste k-edr-rappel">
          <p className="k-edr-rappel-intro">
            <strong>{t("jetons.edr.rappel_titre")}</strong>{" "}
            {t("jetons.edr.rappel_texte")}
          </p>
          <p className="k-edr-mention">
            <BadgeStatut ton="attention">{t("jetons.edr.mention_securite")}</BadgeStatut>
          </p>
        </div>
      </div>

      <CarteParametre
        titre={t("jetons.edr.carte_reglages_titre")}
        aide={t("jetons.edr.carte_reglages_aide")}
        modifie={reglagesModifies}
        onEnregistrer={enregistrerReglages}
        onAnnuler={annulerReglages}
      >
        <div className="k-encadre neutre k-espace-bas">
          <p className="k-edr-prop-p">
            {t("jetons.edr.bandeau_lien_import_avant")}
            <Link to={LIEN_IMPORT_EDR} onClick={(e) => suivreLien?.(e, LIEN_IMPORT_EDR)}>
              {t("jetons.edr.bandeau_lien_import")}
            </Link>.
          </p>
        </div>
        <div className="k-edr-activation">
          <label className="k-case">
            <input
              type="checkbox"
              checked={Boolean(form.actif)}
              onChange={(e) => setForm((prev) => ({ ...prev, actif: e.target.checked }))}
            />
            <span><strong>{t("jetons.edr.champ_actif")}</strong></span>
          </label>
          <p className="k-aide k-edr-prop-p">{t("jetons.edr.aide_actif")}</p>
        </div>

        <div className="k-grille-form">
          <Champ
            libelle={t("jetons.edr.champ_mode")}
            aide={t("jetons.edr.aide_mode")}
            element="select"
            value={form.mode}
            onChange={(e) => {
              setForm((prev) => ({ ...prev, mode: e.target.value }));
              setErreursChamps({});
            }}
          >
            <option value="csv">{t("jetons.edr.mode_csv")}</option>
            <option value="api">{t("jetons.edr.mode_api")}</option>
          </Champ>

          {modeApi && (
            <Champ
              ref={(el) => { champsRefs.current.url_api = el; }}
              libelle={t("jetons.edr.champ_url_api")}
              aide={t("jetons.edr.aide_url_api")}
              erreur={erreursChamps.url_api}
              type="url"
              maxLength={MAX_LONGUEUR_URL_API_EDR}
              placeholder={t("jetons.edr.placeholder_url_api")}
              value={form.url_api}
              onChange={saisirChamp("url_api")}
            />
          )}
        </div>

        <div className="k-grille-form">
          {modeApi && CHAMPS_REGLAGES_API.map((cle) => {
            const { defaut, min, max } = BORNES_REGLAGES_API_EDR[cle];
            return (
              <Champ
                key={cle}
                ref={(el) => { champsRefs.current[cle] = el; }}
                libelle={t(`jetons.edr.champ_${cle}`)}
                aide={t(`jetons.edr.aide_${cle}`, { defaut, min, max })}
                erreur={erreursChamps[cle]}
                type="text"
                inputMode="numeric"
                value={form[cle]}
                onChange={saisirChamp(cle)}
              />
            );
          })}
          {CHAMPS_REGLAGES_CSV.map((cle) => {
            const { defaut, min, max } = BORNES_REGLAGES_EDR[cle];
            return (
              <Champ
                key={cle}
                ref={(el) => { champsRefs.current[cle] = el; }}
                libelle={t(`jetons.edr.champ_${cle}`)}
                aide={t(`jetons.edr.aide_${cle}`, { defaut, min, max })}
                erreur={erreursChamps[cle]}
                type="text"
                inputMode="numeric"
                value={form[cle]}
                onChange={saisirChamp(cle)}
              />
            );
          })}
        </div>

        {modeApi && (
          <fieldset className="k-edr-types">
            <legend>{t("jetons.edr.champ_parties_lues")}</legend>
            <p className="k-aide k-edr-prop-p">{t("jetons.edr.aide_parties_lues")}</p>
            <div className="k-edr-types-grille">
              <label className="k-case">
                <input
                  type="checkbox"
                  checked={Boolean(form.lire_cves)}
                  onChange={(e) => setForm((prev) => ({ ...prev, lire_cves: e.target.checked }))}
                />
                <span>{t("jetons.edr.champ_lire_cves")}</span>
              </label>
              <label className="k-case">
                <input
                  type="checkbox"
                  checked={Boolean(form.lire_logiciels)}
                  onChange={(e) => setForm((prev) => ({ ...prev, lire_logiciels: e.target.checked }))}
                />
                <span>{t("jetons.edr.champ_lire_logiciels")}</span>
              </label>
            </div>
          </fieldset>
        )}

        <fieldset className="k-edr-types">
          <legend>{t("jetons.edr.champ_types_suivis")}</legend>
          <p className="k-aide k-edr-prop-p">{t("jetons.edr.aide_types_suivis")}</p>
          {typesVisibles.length === 0 ? (
            <p className="k-aide">{t("jetons.edr.types_suivis_vide")}</p>
          ) : (
            <div className="k-edr-types-grille">
              {typesVisibles.map((tp) => (
                <label key={tp.id} className="k-case">
                  <input
                    type="checkbox"
                    checked={typesSelectionnes.has(tp.id)}
                    onChange={() => basculerTypeSuivi(tp.id)}
                  />
                  <span>
                    {tp.nom}
                    {!tp.actif && ` (${t("jetons.edr.type_desactive")})`}
                  </span>
                </label>
              ))}
            </div>
          )}
        </fieldset>
      </CarteParametre>

      <CarteParametre
        titre={t("jetons.edr.carte_ou_titre")}
        aide={t("jetons.edr.carte_ou_aide")}
        modifie={ouModifie}
        occupe={ouOccupe}
        onEnregistrer={enregistrerCorrespondanceOu}
        onAnnuler={annulerCorrespondanceOu}
        message={ouMsg}
        erreur={ouErr}
      >
        <div className="k-encadre">
          <strong>{t("jetons.edr.ou_confidentialite_titre")}</strong> {t("jetons.edr.ou_confidentialite_texte")}
        </div>

        {erreursOu._global && <p className="k-champ-erreur" role="alert">{erreursOu._global}</p>}

        {lignesOu.length === 0 ? (
          <div className="k-edr-ou-vide">{t("jetons.edr.ou_vide")}</div>
        ) : (
          <div className="k-edr-ou-defile">
            <table className="k-edr-ou-tableau">
              <caption className="visually-hidden">{t("jetons.edr.carte_ou_titre")}</caption>
              <thead>
                <tr>
                  <th>{t("jetons.edr.ou_col_ou")}</th>
                  <th>{t("jetons.edr.ou_col_type")}</th>
                  <th className="k-edr-ou-cell-actions">{t("jetons.edr.ou_col_actions")}</th>
                </tr>
              </thead>
              <tbody>
                {lignesOu.map((ligne, idx) => {
                  const typeCourant = typesMateriel.find((tp) => Number(tp.id) === Number(ligne.type_id));
                  const typeInactif = Boolean(typeCourant && !typeCourant.actif);
                  const optionsTypes = typesMateriel.filter(
                    (tp) => tp.actif || Number(tp.id) === Number(ligne.type_id),
                  );
                  return (
                    <tr key={idx}>
                      <td className="k-edr-ou-cell-ou">
                        <input
                          type="text"
                          className={`k-saisie k-edr-ou-mono${erreursOu[idx] ? " erreur" : ""}`}
                          maxLength={MAX_LONGUEUR_MOTIF_OU_EDR}
                          placeholder={t("jetons.edr.ou_placeholder")}
                          aria-label={t("jetons.edr.ou_aria_ou", { n: idx + 1 })}
                          value={ligne.ou}
                          disabled={ouOccupe}
                          onChange={(e) => modifierRegleOu(idx, "ou", e.target.value)}
                        />
                        {erreursOu[idx] && <p className="k-champ-erreur" role="alert">{erreursOu[idx]}</p>}
                      </td>
                      <td className="k-edr-ou-cell-type">
                        <select
                          className={`k-saisie${erreursOu[`type_${idx}`] ? " erreur" : ""}`}
                          aria-label={t("jetons.edr.ou_aria_type", { n: idx + 1 })}
                          value={ligne.type_id ?? ""}
                          disabled={ouOccupe}
                          onChange={(e) => modifierRegleOu(idx, "type_id", e.target.value ? Number(e.target.value) : null)}
                        >
                          <option value="">{t("jetons.edr.ou_choisir_type")}</option>
                          {optionsTypes.map((tp) => (
                            <option key={tp.id} value={tp.id}>
                              {tp.nom}
                              {!tp.actif ? ` (${t("jetons.edr.type_desactive")})` : ""}
                            </option>
                          ))}
                        </select>
                        {typeInactif && (
                          <div className="k-espace-haut">
                            <BadgeStatut ton="attention">{t("jetons.edr.ou_type_inactif_badge")}</BadgeStatut>
                          </div>
                        )}
                        {erreursOu[`type_${idx}`] && (
                          <p className="k-champ-erreur" role="alert">{erreursOu[`type_${idx}`]}</p>
                        )}
                      </td>
                      <td className="k-edr-ou-cell-actions">
                        <Bouton
                          variante="danger-discret"
                          disabled={ouOccupe}
                          onClick={() => supprimerRegleOu(idx)}
                        >
                          {t("jetons.edr.ou_btn_supprimer")}
                        </Bouton>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        <div className="k-edr-ou-barre">
          <Bouton
            onClick={ajouterRegleOu}
            disabled={ouOccupe || lignesOu.length >= MAX_REGLES_OU_EDR}
          >
            {t("jetons.edr.ou_btn_ajouter")}
          </Bouton>
          <span className="k-aide">
            {t("jetons.edr.ou_compteur", { n: lignesOu.length, max: MAX_REGLES_OU_EDR })}
          </span>
        </div>

        <p className="k-aide k-espace-haut">{t("jetons.edr.ou_aide_effacement")}</p>
      </CarteParametre>

      {(() => {
        const actifServeurUser = Boolean(reglagesServeur?.suivre_dernier_utilisateur);
        const userModifie = estModifie(refUser, formUser);
        const activeMaintenant = !actifServeurUser && formUser.suivre_dernier_utilisateur;
        const coupeMaintenant = actifServeurUser && !formUser.suivre_dernier_utilisateur;
        const verifUser = validerReglagesDernierUtilisateurEdr(formUser, {
          actifServeur: actifServeurUser,
          infoConfirmee: infoSalariesConfirmee,
        });
        const errsUser = afficherErreursUser ? verifUser.erreurs : {};
        const etatCarteUser = afficherErreursUser && !verifUser.valide
          ? "erreur"
          : (userModifie ? "modifie" : "enregistre");

        const annulerUser = () => {
          const fu = formUserDepuisReglages(reglagesServeur);
          setFormUser(fu);
          setRefUser(empreinte(fu));
          setInfoSalariesConfirmee(false);
          setAfficherErreursUser(false);
          setUserErr(null);
          setUserMsg(null);
        };

        const enregistrerUser = async (e) => {
          e?.preventDefault?.();
          setAfficherErreursUser(true);
          setUserErr(null);
          setUserMsg(null);
          if (!verifUser.valide) return;
          await avecVerrouSynchrone(verrouUserRef, async () => {
            setUserOccupe(true);
            try {
              const corps = {
                suivre_dernier_utilisateur: Boolean(formUser.suivre_dernier_utilisateur),
                seuil_dernier_utilisateur_jours: Number(formUser.seuil_dernier_utilisateur_jours),
                conservation_dernier_utilisateur_jours: Number(formUser.conservation_dernier_utilisateur_jours),
                comptes_ignores: verifUser.motifs,
              };
              if (activeMaintenant) {
                corps.confirmer_info_salaries_dernier_utilisateur = true;
              }
              const maj = await api.put("/edr/reglages", corps);
              setReglagesServeur(maj);
              const fu = formUserDepuisReglages(maj);
              setFormUser(fu);
              setRefUser(empreinte(fu));
              setInfoSalariesConfirmee(false);
              setAfficherErreursUser(false);
              setUserMsg(t("jetons.edr.user_msg_enregistre"));
              if (setMsg) setMsg(t("jetons.edr.user_msg_enregistre"));
            } catch (ex) {
              const txt = errorText(ex);
              setUserErr(txt);
              if (setErr) setErr(txt);
            } finally {
              setUserOccupe(false);
            }
          });
        };

        return (
          <CarteParametre
            titre={t("jetons.edr.carte_user_titre")}
            aide={t("jetons.edr.carte_user_intro")}
            modifie={userModifie}
            onAnnuler={annulerUser}
            onEnregistrer={enregistrerUser}
          >
            {userErr && <p className="k-encadre danger" role="alert">{userErr}</p>}
            {userMsg && <p className="k-encadre ok" role="status">{userMsg}</p>}

            <p className="k-encadre">
              <strong>{t("jetons.edr.user_rgpd_titre")}</strong> {t("jetons.edr.user_rgpd_texte")}
            </p>

            <div className="k-espace-haut">
              <label className="k-case">
                <input
                  type="checkbox"
                  id="edr-user-actif"
                  checked={formUser.suivre_dernier_utilisateur}
                  disabled={userOccupe}
                  onChange={(e) => {
                    const checked = e.target.checked;
                    setFormUser((cur) => ({ ...cur, suivre_dernier_utilisateur: checked }));
                    if (!checked) setInfoSalariesConfirmee(false);
                    setUserMsg(null);
                    setUserErr(null);
                  }}
                />
                <span>{t("jetons.edr.user_activer")}</span>
              </label>
              {!formUser.suivre_dernier_utilisateur && (
                <p className="k-aide">{t("jetons.edr.user_aide_coupee")}</p>
              )}
            </div>

            {activeMaintenant && (
              <div className="k-encadre attention k-espace-haut">
                <strong>{t("jetons.edr.user_rappel_titre")}</strong> {t("jetons.edr.user_rappel_texte")}
                <label className="k-case k-espace-haut">
                  <input
                    type="checkbox"
                    id="edr-user-confirmer-info"
                    checked={infoSalariesConfirmee}
                    disabled={userOccupe}
                    onChange={(e) => setInfoSalariesConfirmee(e.target.checked)}
                  />
                  <span>{t("jetons.edr.user_confirmer_info")}</span>
                </label>
                {errsUser.info_salaries && (
                  <p className="k-champ-erreur" role="alert">{t("jetons.edr.user_erreur_info")}</p>
                )}
              </div>
            )}

            {coupeMaintenant && (
              <div className="k-encadre danger k-espace-haut">
                <strong>{t("jetons.edr.user_coupure_titre")}</strong> {t("jetons.edr.user_coupure_texte")}
              </div>
            )}

            <div className="k-grille-form k-espace-haut">
              <Champ
                id="edr-user-seuil"
                libelle={t("jetons.edr.user_champ_seuil")}
                aide={t("jetons.edr.user_aide_seuil")}
                erreur={errsUser.seuil_dernier_utilisateur_jours ? t("jetons.edr.user_erreur_seuil") : null}
                type="number"
                min={BORNES_DERNIER_UTILISATEUR_EDR.seuil_dernier_utilisateur_jours.min}
                max={BORNES_DERNIER_UTILISATEUR_EDR.seuil_dernier_utilisateur_jours.max}
                value={formUser.seuil_dernier_utilisateur_jours}
                disabled={userOccupe}
                onChange={(e) => {
                  setFormUser((cur) => ({ ...cur, seuil_dernier_utilisateur_jours: e.target.value }));
                  setAfficherErreursUser(true);
                }}
              />

              <Champ
                id="edr-user-conservation"
                libelle={t("jetons.edr.user_champ_conservation")}
                aide={t("jetons.edr.user_aide_conservation")}
                erreur={errsUser.conservation_dernier_utilisateur_jours ? t("jetons.edr.user_erreur_conservation") : null}
                type="number"
                min={BORNES_DERNIER_UTILISATEUR_EDR.conservation_dernier_utilisateur_jours.min}
                max={BORNES_DERNIER_UTILISATEUR_EDR.conservation_dernier_utilisateur_jours.max}
                value={formUser.conservation_dernier_utilisateur_jours}
                disabled={userOccupe}
                onChange={(e) => {
                  setFormUser((cur) => ({ ...cur, conservation_dernier_utilisateur_jours: e.target.value }));
                  setAfficherErreursUser(true);
                }}
              />
            </div>

            <div className="k-espace-haut">
              <Champ
                id="edr-user-ignores"
                element="textarea"
                rows={3}
                libelle={t("jetons.edr.user_champ_ignores")}
                aide={t("jetons.edr.user_aide_ignores")}
                erreur={
                  errsUser.comptes_ignores === "trop_nombreux"
                    ? t("jetons.edr.user_erreur_ignores_max")
                    : (errsUser.comptes_ignores ? t("jetons.edr.user_erreur_ignores_invalide") : null)
                }
                value={formUser.comptes_ignores_texte}
                disabled={userOccupe}
                onChange={(e) => {
                  setFormUser((cur) => ({ ...cur, comptes_ignores_texte: e.target.value }));
                  setAfficherErreursUser(true);
                }}
              />
            </div>
          </CarteParametre>
        );
      })()}

      {modeApi && (
        <CarteParametre
          titre={t("jetons.edr.carte_connexion_api_titre")}
          aide={t("jetons.edr.carte_api_aide")}
        >
          <div className="k-edr-api-config" role="region" aria-label={t("jetons.edr.api_config_titre")}>
            <div className="k-edr-api-config-ligne">
              <span>{t("jetons.edr.api_config_hote")}</span>
              <BadgeStatut ton={etatApi?.hote_autorise_configure ? "ok" : "danger"}>
                {etatApi?.hote_autorise_configure ? t("jetons.edr.api_config_oui") : t("jetons.edr.api_config_non")}
              </BadgeStatut>
            </div>
            <div className="k-edr-api-config-ligne">
              <span>{t("jetons.edr.api_config_secrets")}</span>
              <BadgeStatut ton={etatApi?.secrets_configures ? "ok" : "danger"}>
                {etatApi?.secrets_configures ? t("jetons.edr.api_config_oui") : t("jetons.edr.api_config_non")}
              </BadgeStatut>
            </div>
          </div>

          {varsManquantes.length > 0 && (
            <p className="k-encadre attention" role="alert">
              {t("jetons.edr.api_config_manquante", { vars: varsManquantes.join(", ") })}
            </p>
          )}

          {varsManquantes.length === 0 && reglagesModifies && (
            <p className="k-aide" role="status">{t("jetons.edr.api_enregistrer_avant_action")}</p>
          )}

          {varsManquantes.length === 0 && !reglagesModifies && (!reglagesServeur.actif || !reglagesServeur.url_api) && (
            <p className="k-aide" role="status">{t("jetons.edr.api_config_inactif_ou_url")}</p>
          )}

          <div className="k-rangee">
            <Bouton onClick={testerConnexionApi} disabled={!peutTesterApi}>
              {t("jetons.edr.btn_tester_connexion")}
            </Bouton>
          </div>

          {etatApi?.en_cours && <p className="muted" role="status">{t("jetons.edr.api_sync_en_cours")}</p>}
          {testApiOccupe && <p className="muted" role="status">{t("jetons.edr.api_test_en_cours")}</p>}
          {msgTestApi && <p className="k-encadre ok" role="status">{msgTestApi}</p>}
          {errTestApi && <p className="k-encadre danger" role="alert">{errTestApi}</p>}
        </CarteParametre>
      )}

      <TableSourcesEdr
        titre={t("jetons.edr.carte_sources_titre")}
        sansTuiles
        sources={sources}
        mode={modeEnregistre}
        etatApi={etatApi}
        errRechargementSources={errRechargementSources}
        rechargementOccupe={rechargementOccupe}
        onReessayerRechargement={reessayerRechargementSources}
        onSupprimerSource={supprimerSource}
      />
    </>
  );
}
