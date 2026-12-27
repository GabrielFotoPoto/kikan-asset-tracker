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

import { useEffect, useRef, useState } from "react";
import { api, errorText } from "../api.js";
import { useAuth } from "../auth.jsx";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { GroupeReglages } from "../components/Reglages.jsx";
import { Loading } from "../components/State.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import PastilleEtat, { IconeEtat } from "../components/charte/PastilleEtat.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import {
  BORNES_DUREES_JETONS_ASSISTANT,
  CLES_DUREES_JETONS_ASSISTANT,
  DEFAUTS_DUREES_JETONS_ASSISTANT,
  construirePayloadDurees,
  estModifieDureesJetonsAssistant,
  normaliserDureesJetonsAssistant,
  validerDureesJetonsAssistant,
} from "../dureesJetonsAssistant.js";
import { formaterDate, formaterDateHeure } from "../format.js";
import { t, tn } from "../i18n.js";
import {
  adressesDepuisTexte, aideAdresses, aideSensUnique, bilanConversion, cleMode, confirmationMode,
  confirmationReseau, confirmationUsage, conversionSansDroit, hebergementJeton, libelleReseau, libelleRoles,
  modeJeton, nbDroitsAttribuables, rolesDelegantsPermis, usageJeton,
} from "../jetons.js";
import { etatJeton, tonMode, tonUsage } from "../parametrage.js";
import {
  enregistrerAvecReprise, rechargerApresSucces,
} from "../saisieErreur.js";
import AssistantNouveauJeton from "./AssistantNouveauJeton.jsx";
import CartesPermissionsJeton from "./CartesPermissionsJeton.jsx";

const fmtDate = (d) => formaterDateHeure(d, t("jetons.liste.jamais"));

// Section Jetons d'acces a l'API de Parametrage > Integrations (reservee au role informatique).
export default function ParametresJetons({ setErr, setMsg }) {
  const { user } = useAuth();
  const [tokens, setTokens] = useState([]);
  const [entites, setEntites] = useState([]);
  const [durees, setDurees] = useState(DEFAUTS_DUREES_JETONS_ASSISTANT);
  const [brouillonDurees, setBrouillonDurees] = useState(DEFAUTS_DUREES_JETONS_ASSISTANT);
  const [dureesChargees, setDureesChargees] = useState(false);
  const [erreurChargementDurees, setErreurChargementDurees] = useState(null);
  const [erreursDurees, setErreursDurees] = useState({});
  const [sauveDurees, setSauveDurees] = useState(false);
  const saisieDurees = useRef({});
  const dureesChargeesRef = useRef(false);
  const [assistantOuvert, setAssistantOuvert] = useState(false);
  const [detailJeton, setDetailJeton] = useState(null);
  const confirm = useConfirm();

  const autorise = user?.role === "informatique";

  const chargerDurees = async () => {
    try {
      const d = await api.get("/parametres/durees-jetons-assistant");
      const norm = normaliserDureesJetonsAssistant(d);
      setDurees(norm);
      setBrouillonDurees({ ...norm, ...saisieDurees.current });
      setDureesChargees(true);
      dureesChargeesRef.current = true;
      setErreurChargementDurees(null);
      if (Object.keys(saisieDurees.current).length === 0) {
        setErreursDurees({});
      }
    } catch (ex) {
      const texte = errorText(ex);
      setErreurChargementDurees(texte);
      setErr(texte);
      if (!dureesChargeesRef.current) {
        setDureesChargees(false);
      }
    }
  };

  const chargerJetonsEtEntites = async () => {
    const [t, e] = await Promise.all([
      api.get("/integrations/tokens"),
      api.get("/entites"),
    ]);
    setTokens(t);
    setEntites(e);
  };

  const load = async () => {
    const [resJetons] = await Promise.allSettled([
      chargerJetonsEtEntites(),
      chargerDurees(),
    ]);
    if (resJetons.status === "rejected") {
      throw resJetons.reason;
    }
  };

  useEffect(() => {
    if (autorise) load().catch((e) => setErr(errorText(e)));
  }, [autorise]);

  if (!autorise) return null;

  const enregistrerDurees = async (ev) => {
    ev.preventDefault();
    if (!dureesChargees) return;
    setErr(null); setMsg(null);
    const verif = validerDureesJetonsAssistant(brouillonDurees);
    setErreursDurees(verif.erreurs);
    if (!verif.valide) return;
    const payload = construirePayloadDurees(brouillonDurees, durees);
    if (!payload || Object.keys(payload).length === 0) return;
    setSauveDurees(true);
    try {
      const maj = normaliserDureesJetonsAssistant(await api.put("/parametres/durees-jetons-assistant", payload));
      saisieDurees.current = {};
      setDurees(maj);
      setBrouillonDurees(maj);
      setErreursDurees({});
      setErreurChargementDurees(null);
      setMsg(t("jetons.durees.msg_enregistre"));
    } catch (ex) {
      setErr(errorText(ex));
    } finally {
      setSauveDurees(false);
    }
  };

  const dureesModifiees = estModifieDureesJetonsAssistant(durees, brouillonDurees);
  const maxJetonCourant = Number.isInteger(Number(brouillonDurees.jeton_duree_max_jours))
    && Number(brouillonDurees.jeton_duree_max_jours) >= 1
    && Number(brouillonDurees.jeton_duree_max_jours) <= 365
    ? Number(brouillonDurees.jeton_duree_max_jours)
    : durees.jeton_duree_max_jours;

  const revoke = async (jeton) => {
    const ok = await confirm({
      title: t("jetons.liste.confirm_revoquer_titre", { nom: jeton.nom }),
      message: t("jetons.liste.confirm_revoquer_msg"),
      confirmLabel: t("jetons.liste.confirm_revoquer_btn"),
      danger: true,
    });
    if (!ok) return;
    setErr(null); setMsg(null);
    try {
      await api.post(`/integrations/tokens/${jeton.id}/revoquer`, {});
      setMsg(t("jetons.liste.msg_revoque", { nom: jeton.nom }));
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const changeMode = async (jeton) => {
    const versStrict = !jeton.mode_strict;
    if (!(await confirm(confirmationMode(jeton.nom, versStrict)))) return;
    setErr(null); setMsg(null);
    try {
      await api.put(`/integrations/tokens/${jeton.id}/mode`, { mode_strict: versStrict });
      setMsg(t("jetons.liste.msg_mode", { nom: jeton.nom, mode: cleMode(versStrict) }));
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const exigerValidation = async (jeton) => {
    const bilan = bilanConversion(jeton.droits);
    if (!bilan.possible) { setMsg(null); setErr(conversionSansDroit()); return; }
    const rolesPermis = rolesDelegantsPermis(jeton.droits);
    const defaut = rolesPermis.some(([r]) => r === "rh") ? ["rh"] : [rolesPermis[0][0]];
    const choix = { roles: defaut };
    let erreur = null;
    await enregistrerAvecReprise({
      confirmer: async () => {
        const ok = await confirm({
          ...confirmationUsage(jeton.nom, !jeton.mode_strict, bilan.perdus),
          erreur,
          details: (
            <fieldset className="k-groupe-cases">
              <legend>{t("jetons.liste.roles_delegants_legend")}</legend>
              {rolesPermis.map(([r, l]) => (
                <label key={r} className="k-case">
                  <input
                    type="checkbox"
                    defaultChecked={choix.roles.includes(r)}
                    onChange={(e) => {
                      choix.roles = e.target.checked ? [...choix.roles, r] : choix.roles.filter((x) => x !== r);
                    }}
                  />
                  {l}
                </label>
              ))}
            </fieldset>
          ),
        });
        if (!ok) return false;
        if (!choix.roles.length) {
          setMsg(null); setErr(t("jetons.err.roles"));
          return false;
        }
        return true;
      },
      enregistrer: () => {
        setErr(null); setMsg(null);
        return api.put(`/integrations/tokens/${jeton.id}/usage`, { usage: "assistant", roles_delegants: choix.roles });
      },
      surSucces: async () => {
        setMsg(t("jetons.liste.msg_usage", { nom: jeton.nom }));
        await rechargerApresSucces(load, (ex) => setErr(errorText(ex)));
      },
      surEchec: (ex, reprise) => {
        const message = errorText(ex);
        setErr(message);
        if (reprise) {
          erreur = message;
          return;
        }
      },
    });
  };

  // Sens unique : si le jeton est deja local, le choix « Externe » n'existe pas dans la fenetre.
  const restreindreReseau = async (jeton) => {
    const choix = { hebergement: jeton.hebergement, ips: (jeton.ips_autorisees || []).join(", ") };
    const hebergementsPermis = jeton.hebergement === "local" ? ["local"] : ["local", "externe"];
    let erreur = null;
    await enregistrerAvecReprise({
      confirmer: () => confirm({
        ...confirmationReseau(jeton.nom),
        erreur,
        details: (
          <div className="k-pile">
            {hebergementsPermis.length > 1 ? (
              <fieldset className="k-groupe-cases">
                <legend>{t("jetons.liste.hebergement_legend")}</legend>
                {hebergementsPermis.map((h) => {
                  const info = hebergementJeton(h);
                  return (
                    <label key={h} className="k-case">
                      <input
                        type="radio"
                        name={`hebergement-${jeton.id}`}
                        defaultChecked={choix.hebergement === h}
                        onChange={() => { choix.hebergement = h; }}
                      />
                      <span><strong>{info.titre}</strong> : {info.aide}</span>
                    </label>
                  );
                })}
              </fieldset>
            ) : (
              <p className="k-aide">
                <strong>{t("jetons.liste.hebergement_local_titre")}</strong>{t("jetons.liste.hebergement_local_suite")}
              </p>
            )}
            <label className="k-champ">{t("jetons.liste.adresses_autorisees")}
              <textarea rows={2} defaultValue={choix.ips} onChange={(e) => { choix.ips = e.target.value; }} />
            </label>
            <p className="k-aide">{aideAdresses()}</p>
          </div>
        ),
      }),
      enregistrer: () => {
        setErr(null); setMsg(null);
        return api.put(`/integrations/tokens/${jeton.id}/hebergement`, {
          hebergement: choix.hebergement,
          ips_autorisees: adressesDepuisTexte(choix.ips),
        });
      },
      surSucces: async () => {
        setMsg(t("jetons.liste.msg_reseau", { nom: jeton.nom }));
        await rechargerApresSucces(load, (ex) => setErr(errorText(ex)));
      },
      surEchec: (ex, reprise) => {
        const message = errorText(ex);
        setErr(message);
        if (reprise) {
          erreur = message;
          return;
        }
      },
    });
  };

  const scope = (jeton) => (
    jeton.portee_globale
      ? t("jetons.liste.toute_organisation")
      : jeton.entites.map((id) => entites.find((e) => e.id === id)?.nom || "?").join(", ")
  );

  const colonnes = [
    {
      cle: "nom",
      titre: t("jetons.liste.col_jeton"),
      rendu: (jeton) => (
        <div className="k-pile k-serre">
          <strong>{jeton.nom}</strong>
          <span className="k-aide">
            <span className="k-id">{jeton.prefixe}…</span> · <span className="k-id">{jeton.source}</span>
          </span>
          <div className="k-rangee">
            <span title={usageJeton(jeton.usage === "assistant" ? "assistant" : "outil").aide}>
              <BadgeStatut ton={tonUsage(jeton.usage)}>{jeton.usage === "assistant" ? t("jetons.liste.usage_assistant") : t("jetons.liste.usage_outil")}</BadgeStatut>
            </span>
            {jeton.usage === "assistant" && (
              <span className="k-aide">{t("jetons.liste.delegue_par", { roles: libelleRoles(jeton.roles_delegants) })}</span>
            )}
          </div>
        </div>
      ),
    },
    {
      cle: "droits",
      titre: t("jetons.liste.col_droits"),
      rendu: (jeton) => {
        const maxDroits = nbDroitsAttribuables(jeton.usage, jeton.usage === "assistant" ? jeton.roles_delegants : null);
        return (
          <div className="k-pile k-serre">
            <span>{t("jetons.liste.droits_sur", { nb: jeton.droits.length, max: maxDroits })}</span>
            <Bouton petit variante="discret" aria-label={t("jetons.liste.aria_voir_droits", { nom: jeton.nom })}
                    onClick={() => setDetailJeton(jeton)}>
              {t("jetons.liste.voir_droits")}
            </Bouton>
          </div>
        );
      },
    },
    { cle: "perimetre", titre: t("jetons.liste.col_perimetre"), rendu: scope },
    {
      cle: "reseau",
      titre: t("jetons.liste.col_reseau"),
      rendu: (jeton) => (
        <div className="k-pile k-serre">
          <span className="k-id k-coupe-mots">{libelleReseau(jeton)}</span>
          <span title={modeJeton(jeton.mode_strict ? "strict" : "souple").aide}>
            <BadgeStatut ton={tonMode(jeton.mode_strict)}>{cleMode(jeton.mode_strict)}</BadgeStatut>
          </span>
        </div>
      ),
    },
    {
      cle: "validite",
      titre: t("jetons.liste.col_validite"),
      rendu: (jeton) => {
        const e = etatJeton(jeton);
        return (
          <div className="k-pile k-serre">
            <div><BadgeStatut ton={e.ton}>{e.libelle}</BadgeStatut></div>
            <span>{t("jetons.liste.expire_le", { date: formaterDate(jeton.expire_le) })}</span>
            <span className="k-aide">
              {t("jetons.liste.derniere_utilisation", {
                date: fmtDate(jeton.derniere_utilisation),
                count: jeton.utilisations ? ` (${jeton.utilisations})` : "",
              })}
            </span>
          </div>
        );
      },
    },
    {
      cle: "actions",
      titre: t("jetons.liste.col_actions"),
      classe: "k-actions",
      rendu: (jeton) => {
        if (!jeton.actif) return null;
        const peutChangerMode = !(jeton.usage === "assistant" && jeton.mode_strict);
        const peutExigerValidation = jeton.usage === "outil" && bilanConversion(jeton.droits).possible;
        return (
          <div className="k-pile k-serre">
            {peutChangerMode && (
              <Bouton petit onClick={() => changeMode(jeton)}>
                {jeton.mode_strict ? t("jetons.liste.passer_souple") : t("jetons.liste.passer_strict")}
              </Bouton>
            )}
            {peutExigerValidation && (
              <Bouton petit onClick={() => exigerValidation(jeton)}>{t("jetons.liste.exiger_validation")}</Bouton>
            )}
            <Bouton petit onClick={() => restreindreReseau(jeton)}>{t("jetons.liste.restreindre")}</Bouton>
            <Bouton petit variante="danger-discret" aria-label={t("jetons.liste.aria_revoquer", { nom: jeton.nom })}
                    onClick={() => revoke(jeton)}>
              {t("jetons.liste.revoquer")}
            </Bouton>
          </div>
        );
      },
    },
  ];

  return (
    <>
      <GroupeReglages
        titre={t("jetons.durees.titre")}
        aide={t("jetons.durees.aide")}>
        {!dureesChargees ? (
          erreurChargementDurees ? (
            <div className="k-pile" role="alert">
              <p className="k-encadre danger">{t("jetons.durees.err_chargement", { erreur: erreurChargementDurees })}</p>
              <div className="k-rangee">
                <Bouton onClick={() => { setErr(null); chargerDurees(); }}>
                  {t("jetons.durees.reessayer")}
                </Bouton>
              </div>
            </div>
          ) : (
            <Loading label={t("commun.chargement")} />
          )
        ) : (
          <form className="k-pile" onSubmit={enregistrerDurees} noValidate>
            {erreurChargementDurees && (
              <p className="k-encadre danger" role="alert">
                {t("jetons.durees.err_chargement", { erreur: erreurChargementDurees })}
              </p>
            )}
            <div className="k-grille-form">
              {CLES_DUREES_JETONS_ASSISTANT.map((cle) => {
                const b = BORNES_DUREES_JETONS_ASSISTANT[cle];
                const maxAffiche = cle === "jeton_duree_defaut_jours" ? maxJetonCourant : b.max;
                return (
                  <Champ
                    key={cle}
                    id={`duree-${cle}`}
                    type="number"
                    min={b.min}
                    max={maxAffiche}
                    step={1}
                    libelle={t(`jetons.durees.${cle}`, { max: maxAffiche })}
                    aide={t(`jetons.durees.${cle}_aide`)}
                    erreur={erreursDurees[cle]}
                    value={brouillonDurees[cle]}
                    onChange={(e) => {
                      saisieDurees.current = { ...saisieDurees.current, [cle]: e.target.value };
                      const prochain = { ...brouillonDurees, [cle]: e.target.value };
                      setBrouillonDurees(prochain);
                      if (Object.keys(erreursDurees).length > 0) {
                        setErreursDurees(validerDureesJetonsAssistant(prochain).erreurs);
                      }
                    }}
                  />
                );
              })}
            </div>
            <div className="k-rangee">
              <Bouton type="submit" variante="principal" disabled={!dureesChargees || sauveDurees || !dureesModifiees}>
                {t("jetons.durees.enregistrer")}
              </Bouton>
              <Bouton
                disabled={!dureesChargees || sauveDurees || !dureesModifiees}
                onClick={() => { saisieDurees.current = {}; setBrouillonDurees(durees); setErreursDurees({}); }}>
                {t("jetons.durees.reinitialiser")}
              </Bouton>
            </div>
          </form>
        )}
      </GroupeReglages>

      <GroupeReglages
        titre={t("jetons.liste.titre_groupe")}
        aide={(
          <>
            {t("jetons.liste.aide_groupe_1")}<code>/api/v1</code>{tn("jetons.liste.aide_groupe_2", durees.jeton_duree_max_jours)}
          </>
        )}>
        <div className="k-entete-jetons">
          <p className="k-bandeau-etat">
            <PastilleEtat genre="confirm">{t("jetons.liste.bandeau_confirm")}</PastilleEtat>
            <span>{t("jetons.liste.bandeau_texte")}</span>
          </p>
          <Bouton variante="principal" onClick={() => { setErr(null); setMsg(null); setAssistantOuvert(true); }}>
            <IconeEtat nom="plus" />{t("jetons.liste.nouveau_btn")}
          </Bouton>
        </div>
      </GroupeReglages>

      <GroupeReglages titre={t("jetons.liste.titre_existants")}>
        {tokens.length > 0 && (
          <p className="k-aide">
            {t("jetons.liste.aide_existants")}
          </p>
        )}
        <Tableau legende={t("jetons.liste.titre_groupe")} legendeMasquee colonnes={colonnes} lignes={tokens} empilable vide={t("jetons.liste.vide")} />
        <p className="k-aide">{aideSensUnique()}</p>
      </GroupeReglages>

      <AssistantNouveauJeton
        ouverte={assistantOuvert}
        entites={entites}
        durees={durees}
        onFermer={() => setAssistantOuvert(false)}
        onCree={async (nom) => {
          setMsg(t("jetons.liste.msg_cree", { nom }));
          await load();
        }}
      />

      <Feuille
        ouverte={Boolean(detailJeton)}
        titre={detailJeton ? t("jetons.liste.feuille_droits_nom", { nom: detailJeton.nom }) : t("jetons.liste.feuille_droits")}
        onFermer={() => setDetailJeton(null)}>
        {detailJeton && (
          <div className="k-assistant-jeton k-pile" data-ctrl-entree="non">
            <CartesPermissionsJeton
              droits={detailJeton.droits}
              usage={detailJeton.usage}
              roles={detailJeton.usage === "assistant" ? detailJeton.roles_delegants : null}
            />
            <div className="k-rangee k-assist-pied">
              <Bouton variante="principal" onClick={() => setDetailJeton(null)}>{t("jetons.liste.fermer")}</Bouton>
            </div>
          </div>
        )}
      </Feuille>
    </>
  );
}
