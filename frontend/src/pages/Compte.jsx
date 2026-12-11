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

import { useState } from "react";
import { api, errorText, setSession } from "../api.js";
import { useAuth } from "../auth.jsx";
import { MessageErreur } from "../components/State.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Interrupteur from "../components/charte/Interrupteur.jsx";
import Segmente from "../components/charte/Segmente.jsx";
import { enregistrerLettres, lettresActives, libelleTouche } from "../raccourcis.js";
import { appliquerTheme, choixTheme, lireTheme } from "../theme.js";
import { t } from "../i18n.js";

const CLE_ROLE = {
  informatique: "cadre.roles.informatique",
  rh: "cadre.roles.rh",
  lecture: "cadre.roles.lecture",
  demandeur: "cadre.roles.demandeur",
};
const RACCOURCIS_CLES = [
  ["cadre.compte.raccourci.palette_touches", "cadre.compte.raccourci.palette_effet"],
  ["cadre.compte.raccourci.valider_touches", "cadre.compte.raccourci.valider_effet"],
  ["cadre.compte.raccourci.echap_touches", "cadre.compte.raccourci.echap_effet"],
  ["cadre.compte.raccourci.liste_touches", "cadre.compte.raccourci.liste_effet"],
];

export default function Compte() {
  const { user } = useAuth();
  const [oldPw, setOldPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [confirm, setConfirm] = useState("");
  const [err, setErr] = useState(null);
  const [msg, setMsg] = useState(null);
  const [theme, setTheme] = useState(lireTheme);
  const [lettres, setLettres] = useState(lettresActives);
  const [feuilleMdp, setFeuilleMdp] = useState(false);
  const ouvrirMdp = () => { setErr(null); setMsg(null); setFeuilleMdp(true); };
  const fermerMdp = () => { setFeuilleMdp(false); setOldPw(""); setNewPw(""); setConfirm(""); setErr(null); };
  const choisirTheme = (choix) => { setTheme(choix); appliquerTheme(choix); };
  const basculerLettres = (actives) => { setLettres(actives); enregistrerLettres(actives); };
  const demandeur = user.role === "demandeur";

  const submit = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    if (newPw !== confirm) { setErr(t("cadre.mdp_provisoire.erreur_differents")); return; }
    try {
      const res = await api.post("/auth/change-password", { old_password: oldPw, new_password: newPw });
      setSession(true);  // les autres sessions de ce compte sont fermees : on garde celle-ci
      setMsg(t("cadre.compte.mdp_succes"));
      setOldPw(""); setNewPw(""); setConfirm("");
      setFeuilleMdp(false);
    } catch (ex) {
      setErr(errorText(ex));
    }
  };

  return (
    <div>
      <h1>{t("cadre.compte.titre")}</h1>
      <section className="card" aria-labelledby="titre-identite">
        <h2 id="titre-identite">{t("cadre.compte.votre_compte")}</h2>
        <dl className="k-liste-def">
          <dt>{t("cadre.compte.identifiant")}</dt><dd className="k-id">{user.username}</dd>
          <dt>{t("cadre.compte.role")}</dt><dd>{CLE_ROLE[user.role] ? t(CLE_ROLE[user.role]) : user.role}</dd>
        </dl>
      </section>

      <section className="card" aria-labelledby="titre-apparence">
        <h2 id="titre-apparence">{t("cadre.compte.apparence")}</h2>
        <div className="k-champ">
          <span className="k-libelle">{t("cadre.compte.theme")}</span>
          <Segmente libelle={t("cadre.compte.theme_label")} options={choixTheme()} valeur={theme} onChange={choisirTheme} />
          <span className="k-aide">{t("cadre.compte.theme_aide")}</span>
        </div>
      </section>

      {!demandeur && (
        <section className="card" aria-labelledby="titre-raccourcis">
          <h2 id="titre-raccourcis">{t("cadre.compte.raccourcis_titre")}</h2>
          <dl className="k-liste-def">
            {RACCOURCIS_CLES.map(([cleTouches, cleEffet]) => (
              <div key={cleTouches}><dt><kbd>{libelleTouche(t(cleTouches))}</kbd></dt><dd>{t(cleEffet)}</dd></div>
            ))}
          </dl>
          <Interrupteur libelle={t("cadre.compte.lettres_libelle")} coche={lettres} onChange={basculerLettres}
                        aide={t("cadre.compte.lettres_aide")} />
        </section>
      )}

      <section className="card" aria-labelledby="titre-mdp">
        <h2 id="titre-mdp">{t("cadre.compte.mdp_titre")}</h2>
        {/* Zone d'annonce toujours presente : un lecteur d'ecran annonce le message de succes des qu'il s'y inscrit. */}
        <div role="status">{msg && <p className="ok-msg">{msg}</p>}</div>
        <div className="k-rangee"><Bouton onClick={ouvrirMdp}>{t("cadre.compte.mdp_bouton")}</Bouton></div>
      </section>

      <Feuille ouverte={feuilleMdp} titre={t("cadre.compte.mdp_feuille")} onFermer={fermerMdp}>
        <form onSubmit={submit} className="k-formulaire">
          <MessageErreur>{err}</MessageErreur>
          <Champ libelle={t("cadre.compte.mdp_actuel")} type="password" autoComplete="current-password" value={oldPw} onChange={(e) => setOldPw(e.target.value)} required />
          <Champ libelle={t("cadre.compte.mdp_nouveau")} aide={t("cadre.compte.mdp_aide")} type="password" autoComplete="new-password" value={newPw} onChange={(e) => setNewPw(e.target.value)} minLength={12} required />
          <Champ libelle={t("cadre.compte.mdp_confirmation")} type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} minLength={12} required />
          <div className="k-rangee fin">
            <Bouton onClick={fermerMdp}>{t("commun.annuler")}</Bouton>
            <Bouton type="submit" variante="principal" raccourci={t("cadre.compte.raccourci.valider_touches")}>{t("commun.enregistrer")}</Bouton>
          </div>
        </form>
      </Feuille>
    </div>
  );
}
