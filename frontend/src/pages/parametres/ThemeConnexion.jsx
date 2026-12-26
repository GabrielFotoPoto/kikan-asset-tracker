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
import { formaterDateHeure } from "../../format.js";
import {
  BORNES_DUREES_CONNEXION,
  diffDureesConnexion,
  estModifieDureesConnexion,
  validerDureesConnexion,
} from "../../dureesConnexion.js";
import { langueActive, t, tn } from "../../i18n.js";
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
    if (file.size > 300000) { setErr(t("parametrage.apparence.erreur_taille")); return; }
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        await api.put("/parametres/icone", { image: reader.result });
        setMsg(t("parametrage.apparence.msg_enregistree"));
        brandingChanged();
        load();
      } catch (ex) { setErr(errorText(ex)); }
    };
    reader.readAsDataURL(file);
  };
  const remove = async () => {
    setErr(null); setMsg(null);
    if (!(await demanderSuppression({ quoi: t("parametrage.apparence.supprimer_quoi"), consequence: t("parametrage.apparence.supprimer_consequence") }))) return;
    try { await api.del("/parametres/icone"); setMsg(t("parametrage.apparence.msg_supprimee")); brandingChanged(); load(); } catch (ex) { setErr(errorText(ex)); }
  };

  return (
    <CarteParametre titre={t("parametrage.apparence.titre")} aide={t("parametrage.apparence.aide")}>
      <div className="k-rangee">
        <label className="k-btn k-btn-secondaire k-depot">
          <input type="file" className="visually-hidden" accept="image/png,image/jpeg" onChange={pick} />
          {t("parametrage.apparence.deposer")}
        </label>
        {url && <Bouton variante="danger-discret" onClick={remove}>{t("parametrage.apparence.supprimer_btn")}</Bouton>}
      </div>
      <div className="k-apercus">
        <figure className="k-apercu">
          <figcaption className="muted">{t("parametrage.apparence.apercu_menu")}</figcaption>
          <div className="k-apercu-menu">
            <img className="brand-icon" src={apercu} alt={t("parametrage.apparence.alt_menu")} /><b>Kikan</b>
          </div>
        </figure>
        <figure className="k-apercu">
          <figcaption className="muted">{t("parametrage.apparence.apercu_connexion")}</figcaption>
          <img className="k-apercu-icone" src={apercu} alt={t("parametrage.apparence.alt_connexion")} />
        </figure>
      </div>
      {!url && <p className="muted">{t("parametrage.apparence.aucune_icone")}</p>}
    </CarteParametre>
  );
}

// Langue de toute l'instance (interface, puis mails au fil des lots) : un seul choix pour tous les comptes.
// Le changement recharge la page, la langue etant lue au demarrage.
function LangueInstance({ setErr, setMsg }) {
  const confirm = useConfirm();
  const [langue, setLangue] = useState(langueActive());
  const [enCours, setEnCours] = useState(false);
  const choisir = async (valeur) => {
    if (valeur === langue || enCours) return;
    setErr(null); setMsg(null);
    const ok = await confirm({
      title: t("parametrage.langue.confirmer_titre"),
      message: t("parametrage.langue.confirmer_message"),
      confirmLabel: t("parametrage.langue.confirmer_btn"),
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
    <CarteParametre titre={t("parametrage.langue.titre")} aide={t("parametrage.langue.aide")}>
      <Segmente libelle={t("parametrage.langue.titre")} options={[["fr", "Français"], ["en", "English"]]} valeur={langue} onChange={choisir} />
    </CarteParametre>
  );
}

const MOTIFS_SSO = new Set(["role", "mfa", "jeton", "session", "idp", "echange", "reseau", "compte", "config"]);

function motifSso(code) {
  return MOTIFS_SSO.has(code) ? t(`parametrage.sso.motif.${code}`) : t("parametrage.sso.motif.inconnu");
}

// Etat d'un environnement (SSO, LDAP) : active ou non, configure ou incomplet, en deux badges.
function BadgesEtat({ nom, actif, configure }) {
  return (
    <p className="k-badges">
      <BadgeStatut ton={actif ? "ok" : "neutre"}>{t(actif ? "parametrage.auth.badge_active" : "parametrage.auth.badge_desactive", { nom })}</BadgeStatut>
      <BadgeStatut ton={configure ? "ok" : "danger"}>{t(configure ? "parametrage.auth.env_configure" : "parametrage.auth.env_incomplet")}</BadgeStatut>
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
    if (q.get("sso_test") === "ok") setMsg(t("parametrage.sso.test_ok"));
    if (q.get("sso_test") === "refuse") setErr(t("parametrage.sso.test_refuse", { motif: motifSso(q.get("motif")) }));
    if (q.get("sso_test")) window.history.replaceState(null, "", "/parametres");
  }, []);

  const run = async (fn, okMsg) => {
    setErr(null); setMsg(null);
    try { const r = await fn(); if (okMsg) setMsg(typeof okMsg === "function" ? okMsg(r) : okMsg); await load(); } catch (ex) { setErr(errorText(ex)); }
  };

  if (!data || !form) return <Loading label={t("parametrage.sso.chargement")} />;
  const c = data.config;
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const dernierTest = data.test;
  const valeursReglages = () => ({ ...form, ttl: Number(form.ttl) });
  const saveReglages = (e) => {
    e.preventDefault();
    run(() => api.put("/auth/sso/admin/reglages", valeursReglages()), t("parametrage.sso.msg_reglages"));
  };

  const desactiver = async () => {
    const ok = await confirm({
      title: t("parametrage.sso.desactiver_titre"),
      message: t("parametrage.sso.desactiver_message"),
      confirmLabel: t("parametrage.sso.desactiver_confirmer"),
      danger: true,
    });
    if (ok) run(() => api.post("/auth/sso/admin/desactiver", {}), t("parametrage.sso.msg_desactive"));
  };

  return (
    <>
      <CarteParametre titre={t("parametrage.sso.etat_titre")}>
        <BadgesEtat nom="SSO" actif={data.actif} configure={c.configure} />
        {data.avertissement && <p className="k-encadre attention">{data.avertissement}</p>}
        <ListeProprietes lignes={[
          [t("parametrage.sso.prop_tenant"), c.tenant || t("parametrage.sso.non_renseigne_m")],
          [t("parametrage.sso.prop_client_id"), c.client_id ? <span className="k-id k-coupe">{c.client_id}</span> : t("parametrage.sso.non_renseigne_m")],
          [t("parametrage.sso.prop_secret"), c.secret_present ? t("parametrage.sso.secret_present") : t("parametrage.sso.secret_absent")],
          [t("parametrage.sso.prop_autorite"), c.autorite],
          [t("parametrage.sso.prop_url_publique"), c.public_url || t("parametrage.sso.non_renseigne_f")],
          [t("parametrage.sso.prop_redirect_uri"), <span className="k-id k-coupe">{c.redirect_uri || "-"}</span>],
        ]} />
        {c.manque.length > 0 && (
          <p className="muted">
            {t("parametrage.sso.manque_avant")}<code>.env</code>{t("parametrage.sso.manque_apres", { variables: c.manque.join(", ") })}
          </p>
        )}
      </CarteParametre>

      <CarteParametre titre={t("parametrage.sso.reglages_titre")}
        modifie={estModifie(empreinte(data.reglages), valeursReglages())} onEnregistrer={saveReglages} onAnnuler={() => setForm(data.reglages)}>
        <div className="k-grille-form">
          <Champ libelle={t("parametrage.sso.mode_local")} element="select" value={form.mode_local} onChange={set("mode_local")}>
            <option value="secours">{t("parametrage.sso.mode_secours")}</option>
            <option value="autorise">{t("parametrage.sso.mode_autorise")}</option>
          </Champ>
          <Champ libelle={t("parametrage.sso.duree_session")} type="number" min={30} max={720} value={form.ttl} onChange={set("ttl")} />
          <Champ libelle={t("parametrage.sso.role_it")} value={form.role_it} maxLength={100} onChange={set("role_it")} />
          <Champ libelle={t("parametrage.sso.role_rh")} value={form.role_rh} maxLength={100} onChange={set("role_rh")} />
          <Champ libelle={t("parametrage.sso.role_demandeur")} value={form.role_demandeur || "Kikan.Demandeur"} maxLength={100} onChange={set("role_demandeur")} />
          <Champ libelle={t("parametrage.sso.secret_expire")} type="date" value={form.secret_expire} onChange={set("secret_expire")} />
          <fieldset className="k-groupe-cases k-pleine">
            <legend>{t("parametrage.sso.comptes_legende")}</legend>
            <label className="k-case"><input type="checkbox" checked={form.creation_auto} onChange={set("creation_auto")} /><span>{t("parametrage.sso.creation_auto")}</span></label>
            <label className="k-case"><input type="checkbox" checked={form.exiger_mfa} onChange={set("exiger_mfa")} /><span>{t("parametrage.sso.exiger_mfa")}</span></label>
            <label className="k-case"><input type="checkbox" checked={Boolean(form.demandeur_membres_tenant)} onChange={set("demandeur_membres_tenant")} /><span>{t("parametrage.sso.demandeur_tenant")}</span></label>
          </fieldset>
        </div>
        <p className="muted">{t("parametrage.sso.note_session", { n: data.comptes_secours })}</p>
      </CarteParametre>

      <CarteParametre titre={t("parametrage.sso.tests_titre")}>
        <div className="k-rangee">
          <Bouton disabled={!c.configure} onClick={() => run(() => api.post("/auth/sso/admin/tester-config", {}), (r) => tn("parametrage.sso.config_valide", r.cles))}>
            {t("parametrage.sso.tester_config")}
          </Bouton>
          <Bouton disabled={!c.configure} onClick={async () => {
            setErr(null); setMsg(null);
            try { const r = await api.post("/auth/sso/admin/test-start", {}); window.location.href = r.url; } catch (ex) { setErr(errorText(ex)); }
          }}>
            {t("parametrage.sso.tester_connexion")}
          </Bouton>
        </div>
        {dernierTest && (
          <p className="muted">
            {t("parametrage.sso.dernier_test", {
              upn: dernierTest.upn,
              role: dernierTest.role,
              mfa: dernierTest.mfa ? t("parametrage.sso.mfa_presente") : t("parametrage.sso.mfa_absente"),
              par: dernierTest.par,
              date: formaterDateHeure(new Date(dernierTest.ts * 1000).toISOString()),
            })}
          </p>
        )}
        {!data.actif && data.blocages.length > 0 && (
          <div className="k-encadre attention k-encadre-liste">
            <strong>{t("parametrage.sso.pour_activer")}</strong>
            <ul className="k-liste-puces">{data.blocages.map((b) => <li key={b}>{b}</li>)}</ul>
          </div>
        )}
        <div className="k-rangee k-espace-haut">
          {!data.actif && (
            <Bouton variante="principal" disabled={data.blocages.length > 0} onClick={() => run(() => api.post("/auth/sso/admin/activer", {}), t("parametrage.sso.msg_active"))}>{t("parametrage.sso.activer_btn")}</Bouton>
          )}
          {data.actif && <Bouton onClick={desactiver}>{t("parametrage.sso.desactiver_btn")}</Bouton>}
        </div>
        <p className="muted">{t("parametrage.sso.aide_activation")}</p>
      </CarteParametre>

      <DureesConnexion setErr={setErr} setMsg={setMsg} />

      <AuthLdap setErr={setErr} setMsg={setMsg} />
    </>
  );
}

// Durees reglables liees a la connexion (lot 2 : reinitialisation, activation portail, premiere liaison, alerte secret SSO).
function DureesConnexion({ setErr, setMsg }) {
  const [ref, setRef] = useState(null);
  const [form, setForm] = useState(null);

  const load = async () => {
    const d = await api.get("/parametres/durees-connexion");
    setRef(d);
    setForm(d);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);

  if (!ref || !form) return null;
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const modifie = estModifieDureesConnexion(ref, form);
  const b = BORNES_DUREES_CONNEXION;

  const save = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    const erreur = validerDureesConnexion(form);
    if (erreur) {
      setErr(erreur);
      return;
    }
    const diff = diffDureesConnexion(ref, form);
    if (Object.keys(diff).length === 0) return;
    try {
      const maj = await api.put("/parametres/durees-connexion", diff);
      setRef(maj);
      setForm(maj);
      setMsg(t("parametrage.durees_connexion.msg_enregistrees"));
    } catch (ex) { setErr(errorText(ex)); }
  };

  return (
    <CarteParametre
      titre={t("parametrage.durees_connexion.titre")}
      aide={t("parametrage.durees_connexion.aide")}
      modifie={modifie}
      onEnregistrer={save}
      onAnnuler={() => setForm(ref)}
    >
      <div className="k-grille-form">
        <Champ
          libelle={t("parametrage.durees_connexion.reset_mdp_min", b.reset_mdp_min)}
          type="number"
          min={b.reset_mdp_min.min}
          max={b.reset_mdp_min.max}
          value={form.reset_mdp_min}
          onChange={set("reset_mdp_min")}
        />
        <Champ
          libelle={t("parametrage.durees_connexion.portail_activation_heures", b.portail_activation_heures)}
          type="number"
          min={b.portail_activation_heures.min}
          max={b.portail_activation_heures.max}
          value={form.portail_activation_heures}
          onChange={set("portail_activation_heures")}
        />
        <Champ
          libelle={t("parametrage.durees_connexion.premiere_liaison_autorisation_jours", b.premiere_liaison_autorisation_jours)}
          type="number"
          min={b.premiere_liaison_autorisation_jours.min}
          max={b.premiere_liaison_autorisation_jours.max}
          value={form.premiere_liaison_autorisation_jours}
          onChange={set("premiere_liaison_autorisation_jours")}
        />
        <Champ
          libelle={t("parametrage.durees_connexion.premiere_liaison_initiale_jours", b.premiere_liaison_initiale_jours)}
          type="number"
          min={b.premiere_liaison_initiale_jours.min}
          max={b.premiere_liaison_initiale_jours.max}
          value={form.premiere_liaison_initiale_jours}
          onChange={set("premiere_liaison_initiale_jours")}
        />
        <Champ
          libelle={t("parametrage.durees_connexion.sso_secret_alerte_jours", b.sso_secret_alerte_jours)}
          type="number"
          min={b.sso_secret_alerte_jours.min}
          max={b.sso_secret_alerte_jours.max}
          value={form.sso_secret_alerte_jours}
          onChange={set("sso_secret_alerte_jours")}
        />
      </div>
    </CarteParametre>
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
      setMsg(t("parametrage.ldap.msg_reglages"));
      await load();
    } catch (ex) { setErr(errorText(ex)); }
  };

  const testConn = async () => {
    setErr(null); setMsg(null);
    try {
      const r = await api.post("/admin/ldap/test", {});
      setMsg(t("parametrage.ldap.msg_test_ok", { host: r.host, tls: r.tls }));
    } catch (ex) { setErr(errorText(ex)); }
  };

  return (
    <CarteParametre titre={t("parametrage.ldap.titre")}
      modifie={estModifie(empreinte(data.reglages), form)} onEnregistrer={save} onAnnuler={() => setForm(data.reglages)}>
      <BadgesEtat nom="LDAP" actif={data.actif} configure={c.configure} />
      <p className="muted">
        {t("parametrage.ldap.intro_avant")}<strong>{t("parametrage.ldap.intro_role")}</strong>{t("parametrage.ldap.intro_milieu")}<code>.env</code>{t("parametrage.ldap.intro_voir")}<code>docs/AD-LDAP.md</code>{t("parametrage.ldap.intro_apres")}
      </p>
      <ListeProprietes lignes={[
        [t("parametrage.ldap.prop_serveurs"), c.hosts?.length ? c.hosts.join(", ") : t("parametrage.ldap.non_renseignes")],
        [t("parametrage.ldap.prop_port_tls"), `${c.port} / ${c.tls}`],
        [t("parametrage.ldap.prop_base_dn"), c.base_dn ? <span className="k-id k-coupe">{c.base_dn}</span> : t("parametrage.sso.non_renseigne_m")],
        [t("parametrage.ldap.prop_bind_dn"), <>{c.bind_dn ? <span className="k-id k-coupe">{c.bind_dn}</span> : t("parametrage.sso.non_renseigne_m")} ({c.bind_password_present ? t("parametrage.ldap.secret_present") : t("parametrage.ldap.secret_absent")})</>],
      ]} />
      {c.manque?.length > 0 && (
        <p className="muted">
          {t("parametrage.ldap.manque_avant")}<code>.env</code>{t("parametrage.ldap.manque_apres", { variables: c.manque.join(", ") })}
        </p>
      )}
      <div className="k-grille-form k-espace-haut">
        <Champ libelle={t("parametrage.ldap.attribut")} element="select" value={form.attribut} onChange={(e) => setForm({ ...form, attribut: e.target.value })}>
          <option value="mail">mail</option>
          <option value="userPrincipalName">userPrincipalName</option>
          <option value="sAMAccountName">sAMAccountName</option>
        </Champ>
        <Champ libelle={t("parametrage.ldap.groupe_dn")} value={form.groupe_dn} maxLength={500} placeholder="CN=Kikan-Demandeurs,OU=Groupes,DC=exemple,DC=local"
               onChange={(e) => setForm({ ...form, groupe_dn: e.target.value })} />
        <label className="k-case k-pleine">
          <input type="checkbox" checked={Boolean(form.actif)} disabled={!c.configure}
                 onChange={(e) => setForm({ ...form, actif: e.target.checked })} />
          <span>{t("parametrage.ldap.activer")}</span>
        </label>
        <div className="k-rangee k-pleine">
          <Bouton disabled={!c.configure} onClick={testConn}>{t("parametrage.ldap.tester_btn")}</Bouton>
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
