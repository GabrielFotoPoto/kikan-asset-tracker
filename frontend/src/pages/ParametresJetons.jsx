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
import { useAuth } from "../auth.jsx";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { GroupeReglages } from "../components/Reglages.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import PastilleEtat, { IconeEtat } from "../components/charte/PastilleEtat.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { formaterDate, formaterDateHeure } from "../format.js";
import {
  AIDE_ADRESSES, AIDE_SENS_UNIQUE, CONVERSION_SANS_DROIT, HEBERGEMENTS, MODES, USAGES,
  adressesDepuisTexte, bilanConversion, cleMode, confirmationMode, confirmationReseau,
  confirmationUsage, libelleReseau, libelleRoles, nbDroitsAttribuables, rolesDelegantsPermis,
} from "../jetons.js";
import { etatJeton, tonMode, tonUsage } from "../parametrage.js";
import AssistantNouveauJeton from "./AssistantNouveauJeton.jsx";
import CartesPermissionsJeton from "./CartesPermissionsJeton.jsx";

const fmtDate = (d) => formaterDateHeure(d, "jamais");

// Section Jetons d'acces a l'API de Parametrage > Integrations (reservee au role informatique).
export default function ParametresJetons({ setErr, setMsg }) {
  const { user } = useAuth();
  const [tokens, setTokens] = useState([]);
  const [entites, setEntites] = useState([]);
  const [assistantOuvert, setAssistantOuvert] = useState(false);
  const [detailJeton, setDetailJeton] = useState(null);
  const confirm = useConfirm();

  const autorise = user?.role === "informatique";

  const load = async () => {
    const [t, e] = await Promise.all([api.get("/integrations/tokens"), api.get("/entites")]);
    setTokens(t);
    setEntites(e);
  };

  useEffect(() => {
    if (autorise) load().catch((e) => setErr(errorText(e)));
  }, [autorise]);

  if (!autorise) return null;

  const revoke = async (t) => {
    const ok = await confirm({
      title: `Révoquer le jeton « ${t.nom} » ?`,
      message: "L'assistant ou l'outil qui l'utilise perd son accès dès maintenant. Un jeton révoqué ne se réactive pas : il faudra en créer un nouveau.",
      confirmLabel: "Confirmer la révocation",
      danger: true,
    });
    if (!ok) return;
    setErr(null); setMsg(null);
    try {
      await api.post(`/integrations/tokens/${t.id}/revoquer`, {});
      setMsg(`Jeton « ${t.nom} » révoqué.`);
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const changeMode = async (t) => {
    const versStrict = !t.mode_strict;
    if (!(await confirm(confirmationMode(t.nom, versStrict)))) return;
    setErr(null); setMsg(null);
    try {
      await api.put(`/integrations/tokens/${t.id}/mode`, { mode_strict: versStrict });
      setMsg(`Jeton « ${t.nom} » passe en mode ${cleMode(versStrict)}.`);
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const exigerValidation = async (t) => {
    const bilan = bilanConversion(t.droits);
    if (!bilan.possible) { setMsg(null); setErr(CONVERSION_SANS_DROIT); return; }
    const rolesPermis = rolesDelegantsPermis(t.droits);
    const defaut = rolesPermis.some(([r]) => r === "rh") ? ["rh"] : [rolesPermis[0][0]];
    const choix = { roles: defaut };
    const opts = confirmationUsage(t.nom, !t.mode_strict, bilan.perdus);
    const ok = await confirm({
      ...opts,
      details: (
        <fieldset className="k-groupe-cases">
          <legend>Personnes qui pourront confier une conversation à cet assistant :</legend>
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
    if (!ok) return;
    setErr(null); setMsg(null);
    if (!choix.roles.length) {
      setErr("Choisissez au moins un rôle autorisé à confier une conversation à cet assistant.");
      return;
    }
    try {
      await api.put(`/integrations/tokens/${t.id}/usage`, { usage: "assistant", roles_delegants: choix.roles });
      setMsg(`Jeton « ${t.nom} » : validation humaine exigée (assistant).`);
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  // Sens unique : si le jeton est deja local, le choix « Externe » n'existe pas dans la fenetre.
  const restreindreReseau = async (t) => {
    const choix = { hebergement: t.hebergement, ips: (t.ips_autorisees || []).join(", ") };
    const hebergementsPermis = t.hebergement === "local" ? ["local"] : ["local", "externe"];
    const ok = await confirm({
      ...confirmationReseau(t.nom),
      details: (
        <div className="k-pile">
          {hebergementsPermis.length > 1 ? (
            <fieldset className="k-groupe-cases">
              <legend>Hébergement</legend>
              {hebergementsPermis.map((h) => (
                <label key={h} className="k-case">
                  <input
                    type="radio"
                    name={`hebergement-${t.id}`}
                    defaultChecked={t.hebergement === h}
                    onChange={() => { choix.hebergement = h; }}
                  />
                  <span><strong>{HEBERGEMENTS[h].titre}</strong> : {HEBERGEMENTS[h].aide}</span>
                </label>
              ))}
            </fieldset>
          ) : (
            <p className="k-aide">
              <strong>Hébergement local définitif :</strong> un jeton local ne peut jamais repasser en externe.
            </p>
          )}
          <label className="k-champ">Adresses autorisées
            <textarea rows={2} defaultValue={choix.ips} onChange={(e) => { choix.ips = e.target.value; }} />
          </label>
          <p className="k-aide">{AIDE_ADRESSES}</p>
        </div>
      ),
    });
    if (!ok) return;
    setErr(null); setMsg(null);
    try {
      await api.put(`/integrations/tokens/${t.id}/hebergement`, {
        hebergement: choix.hebergement,
        ips_autorisees: adressesDepuisTexte(choix.ips),
      });
      setMsg(`Jeton « ${t.nom} » : accès réseau restreint.`);
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const scope = (t) => (
    t.portee_globale
      ? "Toute l'organisation"
      : t.entites.map((id) => entites.find((e) => e.id === id)?.nom || "?").join(", ")
  );

  const colonnes = [
    {
      cle: "nom",
      titre: "Jeton",
      rendu: (t) => (
        <div className="k-pile k-serre">
          <strong>{t.nom}</strong>
          <span className="k-aide">
            <span className="k-id">{t.prefixe}…</span> · <span className="k-id">{t.source}</span>
          </span>
          <div className="k-rangee">
            <span title={USAGES[t.usage === "assistant" ? "assistant" : "outil"].aide}>
              <BadgeStatut ton={tonUsage(t.usage)}>{t.usage === "assistant" ? "assistant" : "outil"}</BadgeStatut>
            </span>
            {t.usage === "assistant" && (
              <span className="k-aide">délégué par : {libelleRoles(t.roles_delegants)}</span>
            )}
          </div>
        </div>
      ),
    },
    {
      cle: "droits",
      titre: "Droits",
      rendu: (t) => {
        const maxDroits = nbDroitsAttribuables(t.usage, t.usage === "assistant" ? t.roles_delegants : null);
        return (
          <div className="k-pile k-serre">
            <span>{t.droits.length} sur {maxDroits}</span>
            <Bouton petit variante="discret" aria-label={`Voir les droits du jeton ${t.nom}`}
                    onClick={() => setDetailJeton(t)}>
              Voir les droits…
            </Bouton>
          </div>
        );
      },
    },
    { cle: "perimetre", titre: "Périmètre", rendu: scope },
    {
      cle: "reseau",
      titre: "Réseau et mode",
      rendu: (t) => (
        <div className="k-pile k-serre">
          <span className="k-id k-coupe-mots">{libelleReseau(t)}</span>
          <span title={MODES[cleMode(t.mode_strict)].aide}>
            <BadgeStatut ton={tonMode(t.mode_strict)}>{cleMode(t.mode_strict)}</BadgeStatut>
          </span>
        </div>
      ),
    },
    {
      cle: "validite",
      titre: "Validité",
      rendu: (t) => {
        const e = etatJeton(t);
        return (
          <div className="k-pile k-serre">
            <div><BadgeStatut ton={e.ton}>{e.libelle}</BadgeStatut></div>
            <span>Expire le {formaterDate(t.expire_le)}</span>
            <span className="k-aide">
              Dernière utilisation : {fmtDate(t.derniere_utilisation)}{t.utilisations ? ` (${t.utilisations})` : ""}
            </span>
          </div>
        );
      },
    },
    {
      cle: "actions",
      titre: "Actions",
      classe: "k-actions",
      rendu: (t) => {
        if (!t.actif) return null;
        const peutChangerMode = !(t.usage === "assistant" && t.mode_strict);
        const peutExigerValidation = t.usage === "outil" && bilanConversion(t.droits).possible;
        return (
          <div className="k-pile k-serre">
            {peutChangerMode && (
              <Bouton petit onClick={() => changeMode(t)}>
                {t.mode_strict ? "Passer en souple…" : "Passer en strict…"}
              </Bouton>
            )}
            {peutExigerValidation && (
              <Bouton petit onClick={() => exigerValidation(t)}>Exiger la validation humaine…</Bouton>
            )}
            <Bouton petit onClick={() => restreindreReseau(t)}>Restreindre…</Bouton>
            <Bouton petit variante="danger-discret" aria-label={`Révoquer le jeton ${t.nom}`}
                    onClick={() => revoke(t)}>
              Révoquer…
            </Bouton>
          </div>
        );
      },
    },
  ];

  return (
    <>
      <GroupeReglages
        titre="Jetons d'accès à l'API"
        aide={(
          <>
            Un jeton donne à un assistant ou à un outil externe un accès limité à Kikan par l'API <code>/api/v1</code>, sans
            compte humain. Droits et périmètre bornés, validité de 365 jours au plus, révocable à tout moment.
          </>
        )}>
        <div className="k-entete-jetons">
          <p className="k-bandeau-etat">
            <PastilleEtat genre="confirm">Nécessite votre confirmation</PastilleEtat>
            <span>Toute écriture proposée par un assistant passe par une carte de confirmation que vous validez.</span>
          </p>
          <Bouton variante="principal" onClick={() => { setErr(null); setMsg(null); setAssistantOuvert(true); }}>
            <IconeEtat nom="plus" /> Nouveau jeton…
          </Bouton>
        </div>
      </GroupeReglages>

      <GroupeReglages titre="Jetons existants">
        {tokens.length > 0 && (
          <p className="k-aide">
            Usage : un assistant agit pour une personne connectée et toute écriture attend sa validation ; un outil
            écrit directement, dans ses droits et son périmètre. Mode : strict refuse une valeur absente des listes,
            souple l'ajoute.
          </p>
        )}
        <Tableau legende="Jetons d'accès à l'API" legendeMasquee colonnes={colonnes} lignes={tokens} empilable vide="Aucun jeton." />
        <p className="k-aide">{AIDE_SENS_UNIQUE}</p>
      </GroupeReglages>

      <AssistantNouveauJeton
        ouverte={assistantOuvert}
        entites={entites}
        onFermer={() => setAssistantOuvert(false)}
        onCree={async (nom) => {
          setMsg(`Jeton « ${nom} » créé.`);
          await load();
        }}
      />

      <Feuille
        ouverte={Boolean(detailJeton)}
        titre={detailJeton ? `Droits du jeton « ${detailJeton.nom} »` : "Droits du jeton"}
        onFermer={() => setDetailJeton(null)}>
        {detailJeton && (
          <div className="k-assistant-jeton k-pile" data-ctrl-entree="non">
            <CartesPermissionsJeton
              droits={detailJeton.droits}
              usage={detailJeton.usage}
              roles={detailJeton.usage === "assistant" ? detailJeton.roles_delegants : null}
            />
            <div className="k-rangee k-assist-pied">
              <Bouton variante="principal" onClick={() => setDetailJeton(null)}>Fermer</Bouton>
            </div>
          </div>
        )}
      </Feuille>
    </>
  );
}
