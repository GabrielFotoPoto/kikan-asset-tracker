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
import { appliquerTheme, CHOIX_THEME, lireTheme } from "../theme.js";

const LIBELLE_ROLE = { informatique: "Informatique", rh: "Ressources humaines", lecture: "Lecture seule", demandeur: "Salarié" };
const RACCOURCIS = [
  ["Ctrl K", "Ouvrir la palette : aller à une page, lancer une action, chercher du matériel ou un salarié"],
  ["Ctrl Entrée", "Valider le formulaire en cours (sauf une suppression, qui se confirme avec son bouton)"],
  ["Échap", "Fermer la palette, une fenêtre ou un panneau"],
  ["↑ ↓ Début Fin", "Parcourir une liste qui a le focus ; Entrée ouvre la ligne"],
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
    if (newPw !== confirm) { setErr("Les deux nouveaux mots de passe sont différents."); return; }
    try {
      const res = await api.post("/auth/change-password", { old_password: oldPw, new_password: newPw });
      setSession(true);  // les autres sessions de ce compte sont fermees : on garde celle-ci
      setMsg("Mot de passe modifié. Vos autres sessions ouvertes ont été fermées.");
      setOldPw(""); setNewPw(""); setConfirm("");
      setFeuilleMdp(false);
    } catch (ex) {
      setErr(errorText(ex));
    }
  };

  return (
    <div>
      <h1>Mon compte</h1>
      <section className="card" aria-labelledby="titre-identite">
        <h2 id="titre-identite">Votre compte</h2>
        <dl className="k-liste-def">
          <dt>Identifiant</dt><dd className="k-id">{user.username}</dd>
          <dt>Rôle</dt><dd>{LIBELLE_ROLE[user.role] || user.role}</dd>
        </dl>
      </section>

      <section className="card" aria-labelledby="titre-apparence">
        <h2 id="titre-apparence">Apparence</h2>
        <div className="k-champ">
          <span className="k-libelle">Thème</span>
          <Segmente libelle="Thème de l'interface" options={CHOIX_THEME} valeur={theme} onChange={choisirTheme} />
          <span className="k-aide">« Système » suit le réglage clair ou sombre (« Nuit ») de votre ordinateur. Le choix vaut pour ce navigateur.</span>
        </div>
      </section>

      {!demandeur && (
        <section className="card" aria-labelledby="titre-raccourcis">
          <h2 id="titre-raccourcis">Raccourcis clavier</h2>
          <dl className="k-liste-def">
            {RACCOURCIS.map(([touches, effet]) => (
              <div key={touches}><dt><kbd>{libelleTouche(touches)}</kbd></dt><dd>{effet}</dd></div>
            ))}
          </dl>
          <Interrupteur libelle="Raccourcis d'une seule lettre dans les listes" coche={lettres} onChange={basculerLettres}
                        aide="J et K : ligne suivante et précédente, E : modifier, R : actualiser. Ils n'agissent que dans une liste qui a le focus, jamais pendant une saisie." />
        </section>
      )}

      <section className="card" aria-labelledby="titre-mdp">
        <h2 id="titre-mdp">Mot de passe</h2>
        {/* Zone d'annonce toujours presente : un lecteur d'ecran annonce le message de succes des qu'il s'y inscrit. */}
        <div role="status">{msg && <p className="ok-msg">{msg}</p>}</div>
        <div className="k-rangee"><Bouton onClick={ouvrirMdp}>Changer le mot de passe…</Bouton></div>
      </section>

      <Feuille ouverte={feuilleMdp} titre="Changer le mot de passe" onFermer={fermerMdp}>
        <form onSubmit={submit} className="k-formulaire">
          <MessageErreur>{err}</MessageErreur>
          <Champ libelle="Mot de passe actuel" type="password" autoComplete="current-password" value={oldPw} onChange={(e) => setOldPw(e.target.value)} required />
          <Champ libelle="Nouveau mot de passe" aide="12 caractères minimum." type="password" autoComplete="new-password" value={newPw} onChange={(e) => setNewPw(e.target.value)} minLength={12} required />
          <Champ libelle="Confirmation" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} minLength={12} required />
          <div className="k-rangee fin">
            <Bouton onClick={fermerMdp}>Annuler</Bouton>
            <Bouton type="submit" variante="principal" raccourci="Ctrl Entrée">Enregistrer</Bouton>
          </div>
        </form>
      </Feuille>
    </div>
  );
}
