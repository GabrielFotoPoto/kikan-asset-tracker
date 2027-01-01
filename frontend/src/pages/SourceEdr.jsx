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
import { api, errorText, postForm } from "../api.js";
import { useAuth } from "../auth.jsx";
import { fusionnerServeurEtSaisie } from "../baisseConservation.js";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import CarteParametre from "../components/parametres/CarteParametre.jsx";
import { Loading, MessageErreur } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { Donnee } from "../donnee.js";
import {
  BORNES_DERNIER_UTILISATEUR_EDR,
  BORNES_REGLAGES_API_EDR,
  BORNES_REGLAGES_EDR,
  CHAMPS_REGLAGES_API,
  CHAMPS_REGLAGES_CSV,
  COMPTES_IGNORES_DEFAUT_EDR,
  MAX_LONGUEUR_URL_API_EDR,
  NOUVELLE_SOURCE,
  afficherBadgesCompteApi,
  avecVerrouSynchrone,
  champsImportEdr,
  corpsSynchroApiEdr,
  estErreurAlerteChangeeApiEdr,
  derniereLectureSources,
  doitDemarrerSondageApi,
  enregistrerReglagesEdr,
  etatPartieCompteApi,
  executerAvecRechargementSources,
  libelleBadgePartieEdr,
  messageAlerteReductionApi,
  messageErreurActionApiEdr,
  messageFinSynchroApi,
  parserComptesIgnoresEdr,
  peutLancerApercuEdr,
  peutTesterOuSynchroniserApi,
  peutValiderImportEdr,
  sonderEtatApiEdr,
  sourcesAnciennes,
  sourcesDuModeEdr,
  totauxSources,
  MAX_LONGUEUR_MOTIF_OU_EDR,
  MAX_REGLES_OU_EDR,
  correspondanceOuModifiee,
  normaliserCorrespondanceOuEdr,
  typesMaterielAffichablesEdr,
  validerCorrespondanceOuEdr,
  validerReglagesDernierUtilisateurEdr,
  validerReglagesEdr,
  variablesEnvManquantesEdr,
} from "../edrSource.js";
import { formaterDateHeure } from "../format.js";
import { t, tn } from "../i18n.js";
import { empreinte, estModifie } from "../parametrage.js";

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

function sourceParDefaut(listeSources) {
  const csv = (listeSources || []).filter((s) => s.mode === "csv");
  return csv.length === 1 ? String(csv[0].id) : NOUVELLE_SOURCE;
}

// Reglages de la source d'inventaire et de vulnerabilites (EDR, lot E2b).
// Reserve au role informatique ; un echec de chargement n'affiche jamais les valeurs par defaut.
export default function SourceEdr({ setErr, setMsg }) {
  const { user } = useAuth();
  const confirm = useConfirm();
  const ancreRef = useRef(null);
  const champsRefs = useRef({});
  const verrouReglagesRef = useRef(false);
  const verrouOuRef = useRef(false);
  const verrouUserRef = useRef(false);
  const verrouImportRef = useRef(false);
  const verrouApiRef = useRef(false);
  const sondageCtrlRef = useRef(null);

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
  const [fichier, setFichier] = useState(null);
  const [importCfg, setImportCfg] = useState({ source: NOUVELLE_SOURCE, nom: "", confirmer: false });
  const [apercu, setApercu] = useState(null);
  const [errImport, setErrImport] = useState(null);
  const [importOccupe, setImportOccupe] = useState(false);

  const [actionApiOccupe, setActionApiOccupe] = useState(false);
  const [testApiOccupe, setTestApiOccupe] = useState(false);
  const [msgApi, setMsgApi] = useState(null);
  const [errApi, setErrApi] = useState(null);

  const autorise = user?.role === "informatique";
  const charge = etat === "pret" && reglagesServeur !== null && form !== null;

  const arreterSondage = () => {
    if (sondageCtrlRef.current) {
      sondageCtrlRef.current.abort();
      sondageCtrlRef.current = null;
    }
  };

  const demarrerSondageEtatApi = ({ avecMessageFin = false, dernierEssaiAvant = null } = {}) => {
    arreterSondage();
    const ctrl = new AbortController();
    sondageCtrlRef.current = ctrl;
    sonderEtatApiEdr({
      lireEtat: () => api.get("/edr/api/etat"),
      onEtat: (maj) => setEtatApi(maj),
      onTermine: async (maj) => {
        if (sondageCtrlRef.current === ctrl) sondageCtrlRef.current = null;
        try {
          await rechargerSources();
        } catch (ex) {
          setErrRechargementSources(errorText(ex));
        }
        if (avecMessageFin) {
          const retour = messageFinSynchroApi(maj, dernierEssaiAvant);
          if (retour?.type === "ok") {
            setErrApi(null);
            setMsgApi(retour.texte);
          } else if (retour?.type === "erreur") {
            setMsgApi(null);
            setErrApi(retour.texte);
          } else {
            setMsgApi(null);
            setErrApi(null);
          }
        }
      },
      onErreur: () => {
        if (sondageCtrlRef.current === ctrl) sondageCtrlRef.current = null;
        setEtatApi((prev) => (prev ? { ...prev, en_cours: false } : prev));
        setMsgApi(null);
        setErrApi(t("jetons.edr.api_sondage_interrompu"));
      },
      signal: ctrl.signal,
    });
  };

  const chargerTout = async () => {
    arreterSondage();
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
      setImportCfg((cur) => ({ ...cur, source: sourceParDefaut(srcs) }));
      setEtat("pret");
      if (doitDemarrerSondageApi({ etatApi: apiEtat })) {
        demarrerSondageEtatApi({ avecMessageFin: false });
      }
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
    setImportCfg((cur) => {
      if (cur.source !== NOUVELLE_SOURCE && !srcs.some((s) => String(s.id) === String(cur.source))) {
        return { ...cur, source: sourceParDefaut(srcs), confirmer: false };
      }
      return cur;
    });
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

  useEffect(() => {
    if (autorise) chargerTout();
    return () => arreterSondage();
  }, [autorise]);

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
          if (doitDemarrerSondageApi({ etatApi: apiEtat })) {
            demarrerSondageEtatApi({ avecMessageFin: false });
          }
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

  const envoyerImport = (chemin, file, cfg, attendu = null) => {
    const fd = new FormData();
    Object.entries(champsImportEdr(cfg, attendu)).forEach(([k, v]) => fd.append(k, v));
    fd.append("file", file);
    return postForm(chemin, fd);
  };

  const perimerApercu = () => setApercu((vu) => (vu ? { ...vu, empreinte: null } : null));

  const choisirFichier = (file) => {
    setFichier(file);
    setApercu(null);
    setErrImport(null);
    setImportCfg((cur) => ({ ...cur, confirmer: false }));
  };

  const listeDesynchronisee = Boolean(errRechargementSources);

  const lancerApercu = async () => {
    if (!peutLancerApercuEdr(fichier, { occupe: importOccupe, listeDesynchronisee })) return;
    await avecVerrouSynchrone(verrouImportRef, async () => {
      setErrImport(null);
      setErr(null);
      setMsg(null);
      setImportOccupe(true);
      try {
        const vu = await envoyerImport("/edr/import/apercu", fichier, { ...importCfg, confirmer: false });
        setApercu(vu);
        setImportCfg((cur) => ({
          ...cur,
          source: vu.source?.id ? String(vu.source.id) : NOUVELLE_SOURCE,
          nom: vu.source?.id ? "" : (cur.nom || vu.source?.nom || ""),
          confirmer: false,
        }));
      } catch (ex) {
        setErrImport(errorText(ex));
        setApercu(null);
      } finally {
        setImportOccupe(false);
      }
    });
  };

  const validerImport = async () => {
    if (!fichier || !apercu?.empreinte || importOccupe || listeDesynchronisee) return;
    await avecVerrouSynchrone(verrouImportRef, async () => {
      setErrImport(null);
      setErrRechargementSources(null);
      setErr(null);
      setMsg(null);
      setImportOccupe(true);
      try {
        const { resultat: fait, erreurRechargement } = await executerAvecRechargementSources(
          () => envoyerImport("/edr/import", fichier, importCfg, apercu.empreinte),
          rechargerSources,
        );
        setApercu(null);
        setFichier(null);
        setImportCfg((cur) => ({
          source: fait.source?.id ? String(fait.source.id) : cur.source,
          nom: "",
          confirmer: false,
        }));
        setMsg(tn("jetons.edr.msg_import_ok", fait.compte.lues, { nom: fait.source.nom }));
        if (erreurRechargement) setErrRechargementSources(errorText(erreurRechargement));
      } catch (ex) {
        setErrImport(errorText(ex));
        perimerApercu();
      } finally {
        setImportOccupe(false);
      }
    });
  };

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

  const testerConnexionApi = async () => {
    await avecVerrouSynchrone(verrouApiRef, async () => {
      setErrApi(null);
      setMsgApi(null);
      setActionApiOccupe(true);
      setTestApiOccupe(true);
      try {
        const res = await api.post("/edr/api/tester");
        if (res.ok) {
          setMsgApi(t("jetons.edr.api_test_ok", {
            cves: res.etat_cves === "non_lue" ? t("jetons.edr.api_non_lue") : t("jetons.edr.api_lue"),
            logiciels: res.etat_logiciels === "non_lue" ? t("jetons.edr.api_non_lue") : t("jetons.edr.api_lue"),
          }));
        } else {
          setErrApi(t("jetons.edr.api_test_echec", { motif: res.motif || "" }));
        }
      } catch (ex) {
        setErrApi(messageErreurActionApiEdr(ex, "tester"));
      } finally {
        setTestApiOccupe(false);
        setActionApiOccupe(false);
      }
    });
  };

  const lancerSynchroApi = async (confirmerDisparitions = false, alerteVue = null) => {
    const corps = corpsSynchroApiEdr(confirmerDisparitions, alerteVue);
    if (!corps) return;
    await avecVerrouSynchrone(verrouApiRef, async () => {
      setErrApi(null);
      setMsgApi(null);
      setActionApiOccupe(true);
      const dernierEssaiAvant = etatApi?.dernier_essai_le ?? null;
      try {
        await api.post("/edr/api/synchroniser", corps);
        setEtatApi((prev) => (prev ? { ...prev, en_cours: true } : prev));
        demarrerSondageEtatApi({ avecMessageFin: true, dernierEssaiAvant });
      } catch (ex) {
        setErrApi(messageErreurActionApiEdr(ex, "synchroniser"));
        if (estErreurAlerteChangeeApiEdr(ex)) {
          try {
            const maj = await api.get("/edr/api/etat");
            setEtatApi(maj);
          } catch {
            // L'erreur 409 reste affichee meme si le rechargement de l'etat echoue.
          }
        } else if (doitDemarrerSondageApi({ erreur: ex })) {
          setEtatApi((prev) => (prev ? { ...prev, en_cours: true } : prev));
          demarrerSondageEtatApi({ avecMessageFin: false });
        }
      } finally {
        setActionApiOccupe(false);
      }
    });
  };

  const confirmerRemplacementApi = async () => {
    const alerteVue = etatApi?.alerte_reduction;
    if (!alerteVue) return;
    const detail = messageAlerteReductionApi(alerteVue);
    const ok = await confirm({
      title: t("jetons.edr.api_confirm_remplacement_titre"),
      message: t("jetons.edr.api_confirm_remplacement_msg", { detail }),
      confirmLabel: t("jetons.edr.api_confirm_remplacement_btn"),
      danger: true,
    });
    if (!ok) return;
    await lancerSynchroApi(true, alerteVue);
  };

  const modeApi = form.mode === "api";
  const modeEnregistre = reglagesServeur.mode === "api" ? "api" : "csv";
  const reglagesModifies = estModifie(refReglages, form);
  const varsManquantes = variablesEnvManquantesEdr(etatApi);
  const peutActionsApi = peutTesterOuSynchroniserApi(reglagesServeur, etatApi, {
    modifie: reglagesModifies,
    occupe: actionApiOccupe,
  });

  const sourcesCsv = sources.filter((s) => s.mode === "csv");
  const sourcesMode = sourcesDuModeEdr(sources, modeEnregistre);
  const derniereLecture = derniereLectureSources(sourcesMode)
    || (modeEnregistre === "api" ? etatApi?.derniere_lecture_le || null : null);
  const anciennes = sourcesAnciennes(sourcesMode, reglagesServeur.seuil_alerte_heures);
  const totaux = totauxSources(sourcesMode);
  const actives = Math.max(0, totaux.nb_machines - totaux.nb_disparues);
  const c = apercu?.compte;
  const peutApercu = peutLancerApercuEdr(fichier, { occupe: importOccupe, listeDesynchronisee });
  const validePourEnvoi = peutValiderImportEdr(apercu, importCfg, { listeDesynchronisee });

  const statutApiBadge = () => {
    if (etatApi?.en_cours) return { ton: "info", libelle: t("jetons.edr.api_statut_en_cours") };
    if (etatApi?.dernier_statut === "ok") return { ton: "ok", libelle: t("jetons.edr.api_statut_ok") };
    if (etatApi?.dernier_statut === "a_confirmer") return { ton: "attention", libelle: t("jetons.edr.api_statut_a_confirmer") };
    if (etatApi?.dernier_statut === "erreur") return { ton: "danger", libelle: t("jetons.edr.api_statut_erreur") };
    return { ton: "neutre", libelle: t("jetons.edr.api_statut_aucun") };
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

  const colonnesSources = [
    { cle: "nom", titre: t("jetons.edr.col_nom"), classe: "k-edr-col-nom", rendu: (s) => <Donnee>{s.nom}</Donnee> },
    { cle: "derniere_lecture_le", titre: t("jetons.edr.col_derniere_lecture"), rendu: (s) => formaterDateHeure(s.derniere_lecture_le, t("jetons.edr.aucun_import")) },
    { cle: "nb_machines", titre: t("jetons.edr.col_machines"), classe: "k-nombre", rendu: (s) => `${Math.max(0, s.nb_machines - s.nb_disparues)} / ${s.nb_machines}` },
    {
      cle: "nb_cves",
      titre: t("jetons.edr.col_cves"),
      classe: "k-nombre",
      rendu: (s) => (s.mode === "api" && etatApi?.etat_cves === "non_lue" ? t("jetons.edr.api_non_lue") : s.nb_cves),
    },
    {
      cle: "nb_logiciels",
      titre: t("jetons.edr.col_logiciels"),
      classe: "k-nombre",
      rendu: (s) => (s.mode === "api" && etatApi?.etat_logiciels === "non_lue" ? t("jetons.edr.api_non_lue") : s.nb_logiciels),
    },
    {
      cle: "actions",
      titre: t("jetons.edr.col_actions"),
      classe: "k-actions",
      rendu: (s) => (
        <Bouton variante="danger-discret" className="k-edr-btn-supprimer" onClick={() => supprimerSource(s)}>
          {t("jetons.edr.btn_supprimer")}
        </Bouton>
      ),
    },
  ];

  const badgeApi = statutApiBadge();
  const etatCvesCompte = etatPartieCompteApi(etatApi, "cves");
  const etatLogicielsCompte = etatPartieCompteApi(etatApi, "logiciels");
  const cvesTuile = modeEnregistre === "api" && etatApi?.etat_cves === "non_lue"
    ? t("jetons.edr.api_non_lue")
    : totaux.nb_cves;
  const logicielsTuile = modeEnregistre === "api" && etatApi?.etat_logiciels === "non_lue"
    ? t("jetons.edr.api_non_lue")
    : totaux.nb_logiciels;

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
            <span className="k-aide">
              {derniereLecture
                ? t("jetons.edr.derniere_lecture_label", { date: formaterDateHeure(derniereLecture) })
                : t("jetons.edr.aucun_import_bandeau")}
            </span>
          </p>
        </div>
        {anciennes.length > 0 && (
          <p className="k-encadre attention k-espace-haut" role="status">
            {anciennes.length === 1
              ? t("jetons.edr.alerte_import_ancien", {
                nom: anciennes[0].nom,
                date: formaterDateHeure(anciennes[0].derniere_lecture_le),
                seuil: reglagesServeur.seuil_alerte_heures,
              })
              : t("jetons.edr.alerte_imports_anciens", {
                seuil: reglagesServeur.seuil_alerte_heures,
                liste: anciennes
                  .map((s) => t("jetons.edr.alerte_source_item", {
                    nom: s.nom,
                    date: formaterDateHeure(s.derniere_lecture_le),
                  }))
                  .join(", "),
              })}
          </p>
        )}
      </div>

      <CarteParametre
        titre={t("jetons.edr.carte_reglages_titre")}
        aide={t("jetons.edr.carte_reglages_aide")}
        modifie={reglagesModifies}
        onEnregistrer={enregistrerReglages}
        onAnnuler={annulerReglages}
      >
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

      {modeApi ? (
        <CarteParametre
          titre={t("jetons.edr.carte_api_titre")}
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
            <Bouton onClick={testerConnexionApi} disabled={!peutActionsApi}>
              {t("jetons.edr.btn_tester_connexion")}
            </Bouton>
            <Bouton variante="principal" onClick={() => lancerSynchroApi(false)} disabled={!peutActionsApi}>
              {t("jetons.edr.btn_synchroniser")}
            </Bouton>
          </div>

          {testApiOccupe && <p className="muted" role="status">{t("jetons.edr.api_test_en_cours")}</p>}
          {etatApi?.en_cours && <p className="muted" role="status">{t("jetons.edr.api_sync_en_cours")}</p>}
          {msgApi && <p className="k-encadre ok" role="status">{msgApi}</p>}
          {errApi && <p className="k-encadre danger" role="alert">{errApi}</p>}

          {etatApi && (
            <div className="k-edr-apercu" role="region" aria-label={t("jetons.edr.api_etat_titre")}>
              <div className="k-edr-api-etat-entete">
                <h4>{t("jetons.edr.api_etat_titre")}</h4>
                <BadgeStatut ton={badgeApi.ton}>{badgeApi.libelle}</BadgeStatut>
              </div>

              <p className="k-aide k-edr-prop-p">
                {t("jetons.edr.api_derniere_lecture")} :{" "}
                {etatApi.derniere_lecture_le ? formaterDateHeure(etatApi.derniere_lecture_le) : t("jetons.edr.api_statut_aucun")}
              </p>

              {afficherBadgesCompteApi(etatApi) && (
                <>
                  {etatApi.dernier_statut === "a_confirmer" && (
                    <p className="k-aide k-edr-prop-p k-espace-haut">
                      <strong>{t("jetons.edr.api_lecture_recue_non_enregistree")}</strong>
                    </p>
                  )}
                  <div className="k-badges k-espace-haut" role="status">
                    <BadgeStatut ton="info">{tn("jetons.edr.nb_lues", etatApi.compte.lues)}</BadgeStatut>
                    <BadgeStatut ton="ok">{tn("jetons.edr.nb_nouvelles", etatApi.compte.nouvelles)}</BadgeStatut>
                    <BadgeStatut ton="neutre">{tn("jetons.edr.nb_maj", etatApi.compte.mises_a_jour)}</BadgeStatut>
                    <BadgeStatut ton={etatApi.compte.disparues > 0 ? "attention" : "neutre"}>
                      {tn("jetons.edr.nb_disparues", etatApi.compte.disparues)}
                    </BadgeStatut>
                    {etatApi.compte.reapparues > 0 && (
                      <BadgeStatut ton="ok">{tn("jetons.edr.nb_reapparues", etatApi.compte.reapparues)}</BadgeStatut>
                    )}
                    <BadgeStatut ton={etatCvesCompte === "non_lue" ? "neutre" : "info"}>
                      {libelleBadgePartieEdr("cves", etatCvesCompte, etatApi.compte.cves)}
                    </BadgeStatut>
                    {etatApi.compte.cves_ignorees > 0 && (
                      <BadgeStatut ton="attention">{tn("jetons.edr.nb_cves_ignorees", etatApi.compte.cves_ignorees)}</BadgeStatut>
                    )}
                    <BadgeStatut ton="neutre">
                      {libelleBadgePartieEdr("logiciels", etatLogicielsCompte, etatApi.compte.logiciels)}
                    </BadgeStatut>
                    {etatApi.compte.sans_date > 0 && (
                      <BadgeStatut ton="attention">{tn("jetons.edr.nb_sans_date", etatApi.compte.sans_date)}</BadgeStatut>
                    )}
                  </div>
                </>
              )}

              <div className="k-edr-api-details">
                {etatApi.dernier_essai_le && (
                  <p className="k-aide k-edr-prop-p">
                    {t("jetons.edr.api_dernier_essai")} : {formaterDateHeure(etatApi.dernier_essai_le)}
                  </p>
                )}
                {etatApi.prochain_essai_le && (
                  <p className="k-aide k-edr-prop-p">
                    {t("jetons.edr.api_prochain_essai")} : {formaterDateHeure(etatApi.prochain_essai_le)}
                  </p>
                )}
                {etatApi.cves_machine_inconnue !== null && etatApi.cves_machine_inconnue !== undefined && etatCvesCompte !== "non_lue" && (
                  <p className="k-aide k-edr-prop-p">
                    {t("jetons.edr.api_cves_machine_inconnue")} : {etatApi.cves_machine_inconnue}
                  </p>
                )}
                {etatApi.logiciels_machine_inconnue !== null && etatApi.logiciels_machine_inconnue !== undefined && etatLogicielsCompte !== "non_lue" && (
                  <p className="k-aide k-edr-prop-p">
                    {t("jetons.edr.api_logiciels_machine_inconnue")} : {etatApi.logiciels_machine_inconnue}
                  </p>
                )}
                {etatApi.ou_avec_unite !== null && etatApi.ou_avec_unite !== undefined
                  && etatApi.ou_reconnues !== null && etatApi.ou_reconnues !== undefined
                  && etatApi.ou_sans_unite !== null && etatApi.ou_sans_unite !== undefined && (
                  <>
                    <p className="k-edr-bilan-ou" data-testid="edr-bilan-ou">
                      <strong>{t("jetons.edr.api_ou_bilan_titre")}</strong>
                      <span>{tn("jetons.edr.api_ou_avec_unite", etatApi.ou_avec_unite)}</span>
                      <span className="k-edr-bilan-ou-sep">-</span>
                      <span>{tn("jetons.edr.api_ou_reconnues", etatApi.ou_reconnues)}</span>
                      <span className="k-edr-bilan-ou-sep">-</span>
                      <span>{t("jetons.edr.api_ou_sans_unite", { n: etatApi.ou_sans_unite })}</span>
                    </p>
                    {etatApi.ou_avec_unite > 0
                      && etatApi.ou_reconnues === 0
                      && (reglagesServeur?.correspondance_ou?.length || 0) > 0 && (
                      <p className="k-encadre attention k-edr-prop-p" role="status">
                        {t("jetons.edr.api_ou_aucune_reconnue")}
                      </p>
                    )}
                  </>
                )}
                {etatApi.dernier_motif && etatApi.dernier_statut === "erreur" && (
                  <p className="k-encadre danger k-edr-prop-p" role="alert">
                    <strong>{t("jetons.edr.api_motif_echec")} :</strong> {etatApi.dernier_motif}
                  </p>
                )}
              </div>

              {etatApi.dernier_statut === "a_confirmer" && etatApi.alerte_reduction && (
                <div className="k-encadre attention k-edr-api-confirmer" role="alert">
                  <p className="k-edr-prop-p"><strong>{t("jetons.edr.api_a_confirmer_titre")}</strong></p>
                  <p className="k-edr-prop-p">{messageAlerteReductionApi(etatApi.alerte_reduction)}</p>
                  <p className="k-aide k-edr-prop-p">{t("jetons.edr.api_a_confirmer_aide")}</p>
                  <div className="k-rangee">
                    <Bouton variante="danger" onClick={confirmerRemplacementApi} disabled={!peutActionsApi}>
                      {t("jetons.edr.api_btn_confirmer_remplacement")}
                    </Bouton>
                  </div>
                </div>
              )}
            </div>
          )}
        </CarteParametre>
      ) : (
        <CarteParametre
          titre={t("jetons.edr.carte_import_titre")}
          aide={t("jetons.edr.carte_import_aide")}
        >
        <p className="k-aide">{t("jetons.edr.colonnes_aide")}</p>
        <p className="k-aide">{t("jetons.edr.colonnes_ignorees_note")}</p>

        <div className="k-grille-form">
          <Champ
            libelle={t("jetons.edr.champ_source")}
            element="select"
            value={importCfg.source}
            disabled={importOccupe}
            onChange={(e) => {
              setImportCfg((cur) => ({ ...cur, source: e.target.value, nom: "", confirmer: false }));
              perimerApercu();
            }}
          >
            <option value={NOUVELLE_SOURCE}>{t("jetons.edr.nouvelle_source")}</option>
            {sourcesCsv.map((s) => (
              <option key={s.id} value={String(s.id)}>{s.nom}</option>
            ))}
          </Champ>
          {importCfg.source === NOUVELLE_SOURCE && (
            <Champ
              libelle={t("jetons.edr.champ_nom_source")}
              aide={t("jetons.edr.aide_nom_source")}
              maxLength={120}
              value={importCfg.nom}
              disabled={importOccupe}
              onChange={(e) => {
                setImportCfg((cur) => ({ ...cur, nom: e.target.value, confirmer: false }));
                perimerApercu();
              }}
            />
          )}
        </div>

        <div className="k-rangee">
          <label className={`k-btn k-btn-secondaire k-depot${importOccupe ? " k-depot-occupe" : ""}`}>
            <input
              type="file"
              className="visually-hidden"
              disabled={importOccupe}
              accept=".csv,text/csv"
              aria-label={t("jetons.edr.fichier_aria")}
              onChange={(e) => { choisirFichier(e.target.files[0] || null); e.target.value = ""; }}
            />
            {t("jetons.edr.choisir_fichier")}
          </label>
          <a href="/modele-source-edr.csv" download>{t("jetons.edr.telecharger_modele")}</a>
          {fichier && <span className="k-coupe">{fichier.name}</span>}
        </div>

        <div className="k-rangee">
          <Bouton onClick={lancerApercu} disabled={!peutApercu}>
            {t("jetons.edr.btn_apercu")}
          </Bouton>
          <Bouton variante="principal" onClick={validerImport} disabled={!validePourEnvoi || importOccupe}>
            {t("jetons.edr.btn_valider")}
          </Bouton>
        </div>

        {importOccupe && <p className="muted" role="status">{t("jetons.edr.import_en_cours")}</p>}
        {errImport && <p className="k-encadre danger" role="alert">{errImport}</p>}

        {apercu && c && (
          <div className="k-edr-apercu" role="region" aria-label={t("jetons.edr.apercu_titre")}>
            <h4>{t("jetons.edr.apercu_titre")}</h4>
            <div className="k-badges" role="status">
              <BadgeStatut ton="info">{tn("jetons.edr.nb_lues", c.lues)}</BadgeStatut>
              <BadgeStatut ton="ok">{tn("jetons.edr.nb_nouvelles", c.nouvelles)}</BadgeStatut>
              <BadgeStatut ton="neutre">{tn("jetons.edr.nb_maj", c.mises_a_jour)}</BadgeStatut>
              <BadgeStatut ton={c.disparues > 0 ? "attention" : "neutre"}>{tn("jetons.edr.nb_disparues", c.disparues)}</BadgeStatut>
              {c.reapparues > 0 && <BadgeStatut ton="ok">{tn("jetons.edr.nb_reapparues", c.reapparues)}</BadgeStatut>}
              <BadgeStatut ton="info">{tn("jetons.edr.nb_cves", c.cves)}</BadgeStatut>
              {c.cves_ignorees > 0 && <BadgeStatut ton="attention">{tn("jetons.edr.nb_cves_ignorees", c.cves_ignorees)}</BadgeStatut>}
              <BadgeStatut ton="neutre">{tn("jetons.edr.nb_logiciels", c.logiciels)}</BadgeStatut>
              {c.colonnes_ignorees > 0 && <BadgeStatut ton="neutre">{tn("jetons.edr.nb_colonnes_ignorees", c.colonnes_ignorees)}</BadgeStatut>}
              {c.sans_date > 0 && <BadgeStatut ton="attention">{tn("jetons.edr.nb_sans_date", c.sans_date)}</BadgeStatut>}
            </div>

            {apercu.alerte_reduction && (
              <p className="k-encadre attention k-espace-haut" role="alert">
                {apercu.alerte_reduction.code === "fichier_vide"
                  ? tn("jetons.edr.alerte_reduction_vide", apercu.alerte_reduction.disparues, {
                    actives: apercu.alerte_reduction.actives,
                  })
                  : tn("jetons.edr.alerte_reduction_chute", apercu.alerte_reduction.disparues, {
                    actives: apercu.alerte_reduction.actives,
                  })}
              </p>
            )}

            {apercu.confirmation_requise && (
              <label className="k-case k-encadre attention k-espace-haut">
                <input
                  type="checkbox"
                  checked={importCfg.confirmer}
                  onChange={(e) => setImportCfg((cur) => ({ ...cur, confirmer: e.target.checked }))}
                />
                <span>{tn("jetons.edr.confirmer_disparitions", c.disparues)}</span>
              </label>
            )}

            {importCfg.source === NOUVELLE_SOURCE && !importCfg.nom.trim() && (
              <p className="k-aide k-espace-haut">{t("jetons.edr.nom_requis_pour_valider")}</p>
            )}
            {!apercu.empreinte && (
              <p className="k-aide k-espace-haut">{t("jetons.edr.apercu_a_relancer")}</p>
            )}
          </div>
        )}
      </CarteParametre>
      )}

      <CarteParametre titre={t("jetons.edr.carte_etat_titre")}>
        {errRechargementSources && (
          <div className="k-encadre attention k-edr-rechargement" role="alert">
            <span>{t("jetons.edr.erreur_rechargement_sources", { detail: errRechargementSources })}</span>
            <Bouton onClick={reessayerRechargementSources} disabled={rechargementOccupe}>
              {t("jetons.edr.reessayer")}
            </Bouton>
          </div>
        )}
        <div className="k-edr-tuiles">
          <div className="k-edr-tuile">
            <span className="k-edr-tuile-valeur">
              {derniereLecture ? formaterDateHeure(derniereLecture) : t("jetons.edr.aucun_import")}
            </span>
            <span className="k-edr-tuile-libelle">{t("jetons.edr.tuile_derniere_lecture")}</span>
          </div>
          <div className="k-edr-tuile">
            <span className="k-edr-tuile-valeur">{actives}</span>
            <span className="k-edr-tuile-libelle">{t("jetons.edr.tuile_machines_actives")}</span>
          </div>
          <div className="k-edr-tuile">
            <span className="k-edr-tuile-valeur">{totaux.nb_disparues}</span>
            <span className="k-edr-tuile-libelle">{t("jetons.edr.tuile_machines_disparues")}</span>
          </div>
          <div className="k-edr-tuile">
            <span className="k-edr-tuile-valeur">{cvesTuile}</span>
            <span className="k-edr-tuile-libelle">{t("jetons.edr.tuile_cves")}</span>
          </div>
          <div className="k-edr-tuile">
            <span className="k-edr-tuile-valeur">{logicielsTuile}</span>
            <span className="k-edr-tuile-libelle">{t("jetons.edr.tuile_logiciels")}</span>
          </div>
        </div>
        <p className="k-aide">{t("jetons.edr.mention_minimisation")}</p>
        <Tableau
          legende={t("jetons.edr.sources_legende")}
          legendeMasquee
          colonnes={colonnesSources}
          lignes={sources}
          cleLigne={(s) => s.id}
          empilable
          vide={t("jetons.edr.sources_vide")}
        />
      </CarteParametre>
    </>
  );
}
