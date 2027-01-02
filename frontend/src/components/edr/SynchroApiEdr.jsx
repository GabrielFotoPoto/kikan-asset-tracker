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
import { api, errorText } from "../../api.js";
import { useConfirm } from "../ConfirmDialog.jsx";
import CarteParametre from "../parametres/CarteParametre.jsx";
import BadgeStatut from "../charte/BadgeStatut.jsx";
import Bouton from "../charte/Bouton.jsx";
import {
  afficherBadgesCompteApi,
  avecVerrouSynchrone,
  corpsSynchroApiEdr,
  doitDemarrerSondageApi,
  estErreurAlerteChangeeApiEdr,
  etatPartieCompteApi,
  libelleBadgePartieEdr,
  messageAlerteReductionApi,
  messageErreurActionApiEdr,
  messageFinSynchroApi,
  peutTesterOuSynchroniserApi,
  sonderEtatApiEdr,
  variablesEnvManquantesEdr,
} from "../../edrSource.js";
import { formaterDateHeure } from "../../format.js";
import { t, tn } from "../../i18n.js";

// Carte de synchronisation API EDR (test de connexion optionnel, lancement, sondage, resultat,
// bilan des unites d'organisation et confirmation de remplacement).
export default function SynchroApiEdr({
  reglagesServeur,
  etatApi,
  onEtatApiChange,
  onRechargerSources,
  onErreurRechargementSources,
  reglagesModifies = false,
  avecTestConnexion = false,
}) {
  const confirm = useConfirm();
  const verrouApiRef = useRef(false);
  const sondageCtrlRef = useRef(null);

  const [actionApiOccupe, setActionApiOccupe] = useState(false);
  const [testApiOccupe, setTestApiOccupe] = useState(false);
  const [msgApi, setMsgApi] = useState(null);
  const [errApi, setErrApi] = useState(null);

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
      onEtat: (maj) => onEtatApiChange(maj),
      onTermine: async (maj) => {
        if (sondageCtrlRef.current === ctrl) sondageCtrlRef.current = null;
        try {
          await onRechargerSources?.();
        } catch (ex) {
          onErreurRechargementSources?.(errorText(ex));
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
        onEtatApiChange((prev) => (prev ? { ...prev, en_cours: false } : prev));
        setMsgApi(null);
        setErrApi(t("jetons.edr.api_sondage_interrompu"));
      },
      signal: ctrl.signal,
    });
  };

  useEffect(() => {
    if (!sondageCtrlRef.current && doitDemarrerSondageApi({ etatApi })) {
      demarrerSondageEtatApi({ avecMessageFin: false });
    }
  }, [etatApi?.en_cours]);

  useEffect(() => () => arreterSondage(), []);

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
        onEtatApiChange((prev) => (prev ? { ...prev, en_cours: true } : prev));
        demarrerSondageEtatApi({ avecMessageFin: true, dernierEssaiAvant });
      } catch (ex) {
        setErrApi(messageErreurActionApiEdr(ex, "synchroniser"));
        if (estErreurAlerteChangeeApiEdr(ex)) {
          try {
            const maj = await api.get("/edr/api/etat");
            onEtatApiChange(maj);
          } catch {
            // L'erreur 409 reste affichee meme si le rechargement de l'etat echoue.
          }
        } else if (doitDemarrerSondageApi({ erreur: ex })) {
          onEtatApiChange((prev) => (prev ? { ...prev, en_cours: true } : prev));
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

  const varsManquantes = variablesEnvManquantesEdr(etatApi);
  const peutActionsApi = peutTesterOuSynchroniserApi(reglagesServeur, etatApi, {
    modifie: reglagesModifies,
    occupe: actionApiOccupe,
  });

  const statutApiBadge = () => {
    if (etatApi?.en_cours) return { ton: "info", libelle: t("jetons.edr.api_statut_en_cours") };
    if (etatApi?.dernier_statut === "ok") return { ton: "ok", libelle: t("jetons.edr.api_statut_ok") };
    if (etatApi?.dernier_statut === "a_confirmer") return { ton: "attention", libelle: t("jetons.edr.api_statut_a_confirmer") };
    if (etatApi?.dernier_statut === "erreur") return { ton: "danger", libelle: t("jetons.edr.api_statut_erreur") };
    return { ton: "neutre", libelle: t("jetons.edr.api_statut_aucun") };
  };

  const badgeApi = statutApiBadge();
  const etatCvesCompte = etatPartieCompteApi(etatApi, "cves");
  const etatLogicielsCompte = etatPartieCompteApi(etatApi, "logiciels");

  return (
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
        {avecTestConnexion && (
          <Bouton onClick={testerConnexionApi} disabled={!peutActionsApi}>
            {t("jetons.edr.btn_tester_connexion")}
          </Bouton>
        )}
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
  );
}
