/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Mistral, Mistral AI).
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
import { api, errorText } from "../../api.js";
import { ICONE_DEFAUT, brandingChanged, iconUrl } from "../../branding.js";
import { useConfirm } from "../../components/ConfirmDialog.jsx";
import CarteParametre from "../../components/parametres/CarteParametre.jsx";
import { ListeProprietes } from "../../components/Reglages.jsx";
import { Loading } from "../../components/State.jsx";
import BadgeStatut from "../../components/charte/BadgeStatut.jsx";
import Bouton from "../../components/charte/Bouton.jsx";
import Champ from "../../components/charte/Champ.jsx";
import Segmente from "../../components/charte/Segmente.jsx";
import { useDialogueSuppression } from "../../components/charte/DialogueSuppression.jsx";
import { compter, formaterDateHeure, pluriel } from "../../format.js";
import { langueActive } from "../../i18n.js";
import { empreinte, estModifie } from "../../parametrage.js";

// Theme « Connexion et annuaire » : icone de l'application, connexion Microsoft 365 (SSO) et annuaire Active Directory
// local (LDAP). Les secrets restent dans .env : l'ecran n'affiche que des indicateurs « present » ou « absent ».


// Apparence : icone de l'application (menu, page de connexion, onglet du navigateur).
function Apparence({ setErr, setMsg }) {
  const demanderSuppression = useDialogueSuppression();
  const [hash, setHash] = useState(null);
  const load = () => api.get("/branding").then((b) => setHash(b.icone || null)).catch((e) => setErr(errorText(e)));
  useEffect(() => { load(); }, []);
  const url = iconUrl(hash);          // icone personnalisee (ou null)
  const apercu = url || ICONE_DEFAUT; // ce qui s'affiche reellement

  const pick = (e) => {
    const file = e.target.files && e.target.files[0];
    e.target.value = "";
    if (!file) return;
    setErr(null); setMsg(null);
    if (file.size > 300000) { setErr("Image trop volumineuse (300 Ko maximum)."); return; }
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        await api.put("/parametres/icone", { image: reader.result });
        setMsg("Icône enregistrée.");
        brandingChanged();
        load();
      } catch (ex) { setErr(errorText(ex)); }
    };
    reader.readAsDataURL(file);
  };
  const remove = async () => {
    setErr(null); setMsg(null);
    if (!(await demanderSuppression({ quoi: "l'icône de l'application", consequence: "Le logo Kikan par défaut la remplace partout." }))) return;
    try { await api.del("/parametres/icone"); setMsg("Icône supprimée."); brandingChanged(); load(); } catch (ex) { setErr(errorText(ex)); }
  };

  return (
    <CarteParametre titre="Icône de l'application"
      aide={<>
        Icône de l'application : affichée à côté du nom dans le menu, au-dessus du formulaire de connexion et dans l'onglet du navigateur.
        Sans icône déposée, c'est le logo Kikan qui s'affiche.
        Image PNG ou JPEG, 300 Ko au plus, de préférence carrée (256 x 256 px conseillé) avec un fond transparent. L'icône du menu est posée
        sur un fond clair ; la page de connexion l'affiche sans connexion, ne mettez donc rien de confidentiel dans l'image.
      </>}>
      <div className="k-rangee">
        <label className="k-btn k-btn-secondaire k-depot">
          <input type="file" className="visually-hidden" accept="image/png,image/jpeg" onChange={pick} />
          Déposer une icône (PNG ou JPEG)…
        </label>
        {url && <Bouton variante="danger-discret" onClick={remove}>Supprimer l'icône…</Bouton>}
      </div>
      <div className="k-apercus">
        <figure className="k-apercu">
          <figcaption className="muted">Menu</figcaption>
          <div className="k-apercu-menu">
            <img className="brand-icon" src={apercu} alt="Icône actuelle dans le menu" /><b>Kikan</b>
          </div>
        </figure>
        <figure className="k-apercu">
          <figcaption className="muted">Connexion</figcaption>
          <img className="k-apercu-icone" src={apercu} alt="Icône actuelle sur la page de connexion" />
        </figure>
      </div>
      {!url && <p className="muted">Aucune icône personnalisée : le logo Kikan par défaut est utilisé.</p>}
    </CarteParametre>
  );
}

// Langue de toute l'instance (interface, puis mails et PDF au fil des lots) : un seul choix pour tous les comptes.
// Le changement recharge la page, la langue etant lue au demarrage.
function LangueInstance({ setErr, setMsg }) {
  const confirm = useConfirm();
  const [langue, setLangue] = useState(langueActive());
  const [enCours, setEnCours] = useState(false);
  const choisir = async (valeur) => {
    if (valeur === langue || enCours) return;
    setErr(null); setMsg(null);
    const ok = await confirm({
      title: "Changer la langue de l'application ?",
      message: "La langue change pour tous les comptes et la page se recharge : les modifications non enregistrées de cet écran seront perdues.",
      confirmLabel: "Changer la langue",
    });
    if (!ok) return;
    setEnCours(true);
    try {
      await api.put("/parametres/langue", { langue: valeur });
      setLangue(valeur);
      window.location.reload();
    } catch (ex) { setErr(errorText(ex)); setEnCours(false); }
  };
  return (
    <CarteParametre titre="Langue de l'application"
      aide="Langue unique pour toute l'instance : français (par défaut) ou anglais. Les données saisies (noms, désignations, notes) ne sont jamais traduites. La page se recharge après le changement.">
      <Segmente libelle="Langue de l'application" options={[["fr", "Français"], ["en", "English"]]} valeur={langue} onChange={choisir} />
    </CarteParametre>
  );
}

const SSO_MOTIFS = {
  role: "aucun rôle Kikan (Kikan.IT, Kikan.RH ou Kikan.Demandeur) dans le jeton",
  mfa: "la MFA n'apparaît pas dans le jeton (réglage : exiger la MFA)",
  jeton: "le jeton n'a pas pu être vérifié",
  session: "la connexion a expiré ou a été interrompue",
  idp: "Microsoft a refusé la connexion",
  echange: "l'échange avec Microsoft a échoué",
  reseau: "Microsoft est injoignable depuis le serveur",
  compte: "compte inconnu ou désactivé",
  config: "configuration incohérente",
};

// Etat d'un environnement (SSO, LDAP) : active ou non, configure ou incomplet, en deux badges.
function BadgesEtat({ nom, actif, configure }) {
  return (
    <p className="k-badges">
      <BadgeStatut ton={actif ? "ok" : "neutre"}>{actif ? `${nom} activé` : `${nom} désactivé`}</BadgeStatut>
      <BadgeStatut ton={configure ? "ok" : "danger"}>{configure ? "environnement configuré" : "environnement incomplet"}</BadgeStatut>
    </p>
  );
}

// Connexion Microsoft 365 (SSO) : etat de la configuration, reglages, tests, activation.
function AuthSso({ setErr, setMsg }) {
  const confirm = useConfirm();
  const [data, setData] = useState(null);
  const [form, setForm] = useState(null);

  const load = async () => {
    const d = await api.get("/auth/sso/admin/etat");
    setData(d);
    setForm(d.reglages);
  };
  useEffect(() => {
    load().catch((e) => setErr(errorText(e)));
    const q = new URLSearchParams(window.location.search);
    if (q.get("sso_test") === "ok") setMsg("Test de connexion réussi : votre identité Microsoft 365 est reconnue avec le rôle informatique.");
    if (q.get("sso_test") === "refuse") setErr("Test de connexion refusé : " + (SSO_MOTIFS[q.get("motif")] || "motif inconnu") + ".");
    if (q.get("sso_test")) window.history.replaceState(null, "", "/parametres");
  }, []);

  const run = async (fn, okMsg) => {
    setErr(null); setMsg(null);
    try { const r = await fn(); if (okMsg) setMsg(typeof okMsg === "function" ? okMsg(r) : okMsg); await load(); } catch (ex) { setErr(errorText(ex)); }
  };

  if (!data || !form) return <Loading label="Chargement de la connexion Microsoft 365" />;
  const c = data.config;
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const t = data.test;
  const valeursReglages = () => ({ ...form, ttl: Number(form.ttl) });
  const saveReglages = (e) => {
    e.preventDefault();
    run(() => api.put("/auth/sso/admin/reglages", valeursReglages()), "Réglages enregistrés.");
  };

  const desactiver = async () => {
    const ok = await confirm({
      title: "Désactiver la connexion Microsoft 365 ?",
      message: "La connexion par mot de passe est de nouveau ouverte à tous les comptes locaux, immédiatement.",
      confirmLabel: "Désactiver le SSO",
      danger: true,
    });
    if (ok) run(() => api.post("/auth/sso/admin/desactiver", {}), "Connexion Microsoft 365 désactivée : la connexion par mot de passe est de nouveau ouverte.");
  };

  return (
    <>
      <CarteParametre titre="État de la connexion Microsoft 365">
        <BadgesEtat nom="SSO" actif={data.actif} configure={c.configure} />
        {data.avertissement && <p className="k-encadre attention">{data.avertissement}</p>}
        <ListeProprietes lignes={[
          ["Tenant", c.tenant || "non renseigné"],
          ["Identifiant client", c.client_id ? <span className="k-id k-coupe">{c.client_id}</span> : "non renseigné"],
          ["Secret du client", c.secret_present ? "présent dans .env (jamais affiché)" : "absent"],
          ["Autorité", c.autorite],
          ["Adresse publique", c.public_url || "non renseignée"],
          ["Adresse de retour à déclarer dans Entra", <span className="k-id k-coupe">{c.redirect_uri || "-"}</span>],
        ]} />
        {c.manque.length > 0 && <p className="muted">Variables à renseigner dans <code>.env</code> : {c.manque.join(", ")} (voir docs/SSO.md).</p>}
      </CarteParametre>

      <CarteParametre titre="Réglages de la connexion"
        modifie={estModifie(empreinte(data.reglages), valeursReglages())} onEnregistrer={saveReglages} onAnnuler={() => setForm(data.reglages)}>
        <div className="k-grille-form">
          <Champ libelle="Connexion par mot de passe (SSO actif)" element="select" value={form.mode_local} onChange={set("mode_local")}>
            <option value="secours">Comptes de secours uniquement</option>
            <option value="autorise">Autorisée pour tous les comptes locaux</option>
          </Champ>
          <Champ libelle="Durée de session (minutes, 30 à 720)" type="number" min={30} max={720} value={form.ttl} onChange={set("ttl")} />
          <Champ libelle="Rôle d'application : informatique" value={form.role_it} maxLength={100} onChange={set("role_it")} />
          <Champ libelle="Rôle d'application : RH" value={form.role_rh} maxLength={100} onChange={set("role_rh")} />
          <Champ libelle="Rôle d'application : demandeur (portail salarié)" value={form.role_demandeur || "Kikan.Demandeur"} maxLength={100} onChange={set("role_demandeur")} />
          <Champ libelle="Expiration du secret client (rappel)" type="date" value={form.secret_expire} onChange={set("secret_expire")} />
          <fieldset className="k-groupe-cases k-pleine">
            <legend>Comptes</legend>
            <label className="k-case"><input type="checkbox" checked={form.creation_auto} onChange={set("creation_auto")} /><span>Créer automatiquement le compte à la première connexion</span></label>
            <label className="k-case"><input type="checkbox" checked={form.exiger_mfa} onChange={set("exiger_mfa")} /><span>Exiger que la MFA apparaisse dans le jeton Microsoft</span></label>
            <label className="k-case"><input type="checkbox" checked={Boolean(form.demandeur_membres_tenant)} onChange={set("demandeur_membres_tenant")} /><span>Autoriser tout membre du tenant (hors invités) dont l'e-mail correspond à un salarié actif</span></label>
          </fieldset>
        </div>
        <p className="muted">La durée de session s'applique à toutes les nouvelles connexions (locales et Microsoft 365). Comptes de secours : {data.comptes_secours}.</p>
      </CarteParametre>

      <CarteParametre titre="Tests et activation">
        <div className="k-rangee">
          <Bouton disabled={!c.configure} onClick={() => run(() => api.post("/auth/sso/admin/tester-config", {}), (r) => `Configuration valide : ${compter(r.cles, "clé")} de signature ${pluriel(r.cles, "trouvée")}.`)}>
            Tester la configuration
          </Bouton>
          <Bouton disabled={!c.configure} onClick={async () => {
            setErr(null); setMsg(null);
            try { const r = await api.post("/auth/sso/admin/test-start", {}); window.location.href = r.url; } catch (ex) { setErr(errorText(ex)); }
          }}>
            Tester ma connexion Microsoft 365
          </Bouton>
        </div>
        {t && (
          <p className="muted">
            Dernier test : {t.upn} (rôle {t.role}{t.mfa ? ", MFA présente" : ", MFA absente"}), par {t.par}, le {formaterDateHeure(new Date(t.ts * 1000).toISOString())}.
          </p>
        )}
        {!data.actif && data.blocages.length > 0 && (
          <div className="k-encadre attention k-encadre-liste">
            <strong>Pour activer le SSO :</strong>
            <ul className="k-liste-puces">{data.blocages.map((b) => <li key={b}>{b}</li>)}</ul>
          </div>
        )}
        <div className="k-rangee k-espace-haut">
          {!data.actif && (
            <Bouton variante="principal" disabled={data.blocages.length > 0} onClick={() => run(() => api.post("/auth/sso/admin/activer", {}), "Connexion Microsoft 365 activée.")}>Activer le SSO</Bouton>
          )}
          {data.actif && <Bouton onClick={desactiver}>Désactiver le SSO…</Bouton>}
        </div>
        <p className="muted">
          Une activation demande un test de connexion réussi de votre part (moins de 30 minutes) et au moins un compte local de secours.
          Désactiver le SSO rend immédiatement la connexion par mot de passe à tous les comptes locaux.
        </p>
      </CarteParametre>

      <AuthLdap setErr={setErr} setMsg={setMsg} />
    </>
  );
}

// Annuaire Active Directory local (LDAP / LDAPS), reserve au role demandeur (lot G5).
function AuthLdap({ setErr, setMsg }) {
  const [data, setData] = useState(null);
  const [form, setForm] = useState(null);

  const load = async () => {
    const d = await api.get("/admin/ldap");
    setData(d);
    setForm(d.reglages);
  };
  useEffect(() => { load().catch(() => {}); }, []);

  if (!data || !form) return null;
  const c = data.config;

  const save = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      await api.put("/admin/ldap", form);
      setMsg("Réglages AD/LDAP enregistrés.");
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const testConn = async () => {
    setErr(null); setMsg(null);
    try {
      const r = await api.post("/admin/ldap/test", {});
      setMsg(`Connexion LDAP réussie (${r.host}, ${r.tls}).`);
    } catch (ex) { setErr(errorText(ex)); }
  };

  return (
    <CarteParametre titre="Annuaire Active Directory local (LDAP / LDAPS)"
      modifie={estModifie(empreinte(data.reglages), form)} onEnregistrer={save} onAnnuler={() => setForm(data.reglages)}>
      <BadgesEtat nom="LDAP" actif={data.actif} configure={c.configure} />
      <p className="muted">
        Réservé au rôle <strong>demandeur</strong> (portail salarié). Les serveurs, le mode TLS et le secret de bind se règlent uniquement dans <code>.env</code> (voir <code>docs/AD-LDAP.md</code>).
      </p>
      <ListeProprietes lignes={[
        ["Serveurs", c.hosts?.length ? c.hosts.join(", ") : "non renseignés"],
        ["Port / TLS", `${c.port} / ${c.tls}`],
        ["Base DN", c.base_dn ? <span className="k-id k-coupe">{c.base_dn}</span> : "non renseigné"],
        ["Compte de service (bind DN)", <>{c.bind_dn ? <span className="k-id k-coupe">{c.bind_dn}</span> : "non renseigné"} ({c.bind_password_present ? "secret présent dans .env" : "secret absent"})</>],
      ]} />
      {c.manque?.length > 0 && <p className="muted">Variables manquantes dans <code>.env</code> : {c.manque.join(", ")}.</p>}
      <div className="k-grille-form k-espace-haut">
        <Champ libelle="Attribut de correspondance" element="select" value={form.attribut} onChange={(e) => setForm({ ...form, attribut: e.target.value })}>
          <option value="mail">mail</option>
          <option value="userPrincipalName">userPrincipalName</option>
          <option value="sAMAccountName">sAMAccountName</option>
        </Champ>
        <Champ libelle="Groupe AD autorisé (DN, facultatif)" value={form.groupe_dn} maxLength={500} placeholder="CN=Kikan-Demandeurs,OU=Groupes,DC=exemple,DC=local"
               onChange={(e) => setForm({ ...form, groupe_dn: e.target.value })} />
        <label className="k-case k-pleine">
          <input type="checkbox" checked={Boolean(form.actif)} disabled={!c.configure}
                 onChange={(e) => setForm({ ...form, actif: e.target.checked })} />
          <span>Activer l'authentification AD/LDAP pour le portail salarié</span>
        </label>
        <div className="k-rangee k-pleine">
          <Bouton disabled={!c.configure} onClick={testConn}>Tester la connexion LDAP</Bouton>
        </div>
      </div>
    </CarteParametre>
  );
}

// Contenu du theme pour une section ; cle = parametre d'adresse ?onglet=.
export default function ThemeConnexion({ cle, setErr, setMsg }) {
  const p = { setErr, setMsg };
  switch (cle) {
    case "auth": return <AuthSso {...p} />;
    case "apparence": return <><Apparence {...p} /><LangueInstance {...p} /></>;
    default: return null;
  }
}
