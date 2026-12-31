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

import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, downloadFile, errorText, fetchDataUrl } from "../../api.js";
import { DUREES_VEILLE, PLAFOND_FICHES_VEILLE, enregistrerCorrectifsVeille, textePriseEnCompte } from "../../avisVeille.js";
import { avecVerrouSynchrone, fusionnerServeurEtSaisie } from "../../baisseConservation.js";
import { useConfirm } from "../../components/ConfirmDialog.jsx";
import CarteParametre from "../../components/parametres/CarteParametre.jsx";
import { ListeProprietes } from "../../components/Reglages.jsx";
import { Loading } from "../../components/State.jsx";
import BadgeStatut from "../../components/charte/BadgeStatut.jsx";
import Bouton from "../../components/charte/Bouton.jsx";
import Champ from "../../components/charte/Champ.jsx";
import { useDialogueSuppression } from "../../components/charte/DialogueSuppression.jsx";
import Interrupteur from "../../components/charte/Interrupteur.jsx";
import Tableau from "../../components/charte/Tableau.jsx";
import { Donnee } from "../../donnee.js";
import { t, tn } from "../../i18n.js";
import { empreinte, estModifie, fusionnerCles, joursSortisRecentsValides } from "../../parametrage.js";
import { BORNES_RELANCES_MAIL, validerRelancesMail } from "../../revuePeriode.js";
import { ligneChaine, ligneHorloge, ligneHorodatage, ligneSecret } from "../../scellement.js";
import { HOTE_CERTFR_DEFAUT, testRequisHoteCertFr } from "../../support.js";
import ParametresRevue from "../ParametresRevue.jsx";

// Theme « Support et conformite » : delais et natures des tickets, revue des acces, e-mails et rappels, modele des
// documents PDF et etat du scellement (lecture seule, regle par le deploiement).


function PdfTemplate({ setErr, setMsg }) {
  const demanderSuppression = useDialogueSuppression();
  const [form, setForm] = useState({ organisation: "", mentions: "", pied: "", inclure_acces: false });
  const [ref, setRef] = useState(null);   // valeurs du dernier modele enregistre
  const [logo, setLogo] = useState(null);
  const [apercu, setApercu] = useState(null);
  const [version, setVersion] = useState(0);
  const [charge, setCharge] = useState(false);

  const load = async () => {
    const tpl = await api.get("/parametres/pdf");
    setForm({ organisation: tpl.organisation, mentions: tpl.mentions, pied: tpl.pied, inclure_acces: !!tpl.inclure_acces });
    setRef(empreinte({ organisation: tpl.organisation, mentions: tpl.mentions, pied: tpl.pied, inclure_acces: !!tpl.inclure_acces }));
    setCharge(true);
    setLogo(tpl.logo ? await fetchDataUrl("/parametres/pdf/logo") : null);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);
  useEffect(() => { fetchDataUrl("/parametres/pdf/apercu?format=png").then(setApercu).catch(() => setApercu(null)); }, [version]);

  const save = async (e) => {
    e.preventDefault();
    if (!charge) return;
    setErr(null); setMsg(null);
    try {
      await api.put("/parametres/pdf", form);
      setRef(empreinte(form));
      setMsg(t("parametrage.pdf.msg_modele"));
      setVersion((v) => v + 1);
    } catch (ex) { setErr(errorText(ex)); }
  };
  const annuler = () => setForm(JSON.parse(ref));

  const upload = (e) => {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file) return;
    setErr(null); setMsg(null);
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        await api.post("/parametres/pdf/logo", { image: reader.result });
        setMsg(t("parametrage.pdf.msg_logo"));
        setLogo(await fetchDataUrl("/parametres/pdf/logo"));
        setVersion((v) => v + 1);
      } catch (ex) { setErr(errorText(ex)); }
    };
    reader.readAsDataURL(file);
  };

  const removeLogo = async () => {
    setErr(null); setMsg(null);
    if (!(await demanderSuppression({ quoi: t("parametrage.pdf.supprimer_logo_quoi"), consequence: t("parametrage.pdf.supprimer_logo_consequence") }))) return;
    try { await api.del("/parametres/pdf/logo"); setLogo(null); setMsg(t("parametrage.pdf.msg_logo_supprime")); setVersion((v) => v + 1); } catch (ex) { setErr(errorText(ex)); }
  };

  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  if (!charge) return <Loading label={t("commun.chargement")} />;

  return (
    <>
      <CarteParametre titre={t("parametrage.pdf.textes_titre")} aide={t("parametrage.pdf.textes_aide")}
        modifie={estModifie(ref, form)} onEnregistrer={save} onAnnuler={annuler}>
        <div className="k-grille-form">
          <Champ libelle={t("parametrage.pdf.champ_organisation")} value={form.organisation} maxLength={120} onChange={set("organisation")} />
          <Champ libelle={t("parametrage.pdf.champ_pied")} value={form.pied} maxLength={300} onChange={set("pied")} />
          <Champ className="k-pleine" libelle={t("parametrage.pdf.champ_mentions")} element="textarea" rows={4} value={form.mentions} maxLength={1500} onChange={set("mentions")} />
          <label className="k-case k-pleine">
            <input type="checkbox" checked={form.inclure_acces} onChange={(e) => setForm({ ...form, inclure_acces: e.target.checked })} />
            <span>{t("parametrage.pdf.inclure_acces")}</span>
          </label>
        </div>
      </CarteParametre>

      <CarteParametre titre={t("parametrage.pdf.logo_titre")} aide={t("parametrage.pdf.logo_aide")}>
        {logo && <img className="k-apercu-logo" src={logo} alt={t("parametrage.pdf.logo_alt")} />}
        <div className="k-rangee">
          <label className="k-btn k-btn-secondaire k-depot">
            <input type="file" className="visually-hidden" accept="image/png,image/jpeg" onChange={upload} />
            {t("parametrage.pdf.deposer_logo")}
          </label>
          {logo && <Bouton variante="danger-discret" onClick={removeLogo}>{t("parametrage.pdf.supprimer_logo_btn")}</Bouton>}
        </div>
      </CarteParametre>

      <CarteParametre titre={t("parametrage.pdf.apercu_titre")} aide={t("parametrage.pdf.apercu_aide")}>
        {apercu && <img className="k-apercu-pdf" src={apercu} alt={t("parametrage.pdf.apercu_alt")} />}
        <div className="k-rangee">
          <Bouton onClick={() => downloadFile("/parametres/pdf/apercu?format=pdf", "apercu.pdf")}>{t("parametrage.pdf.telecharger_apercu")}</Bouton>
        </div>
      </CarteParametre>
    </>
  );
}

function Etat({ setErr }) {
  const [etat, setEtat] = useState(null);
  const [occupe, setOccupe] = useState(false);
  const [message, setMessage] = useState("");
  useEffect(() => { api.get("/parametres/etat").then(setEtat).catch((e) => setErr(errorText(e))); }, []);
  const essayer = async () => {
    setOccupe(true);
    setMessage("");
    try {
      const horodatage = await api.post("/parametres/horodatage/essai", {});
      setEtat((precedent) => ({ ...precedent, horodatage }));
      setMessage(horodatage.statut === "ok" ? t("parametrage.etat.essai_ok") : t("parametrage.etat.essai_echec", { texte: ligneHorodatage(horodatage).texte }));
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setOccupe(false);
    }
  };
  if (!etat) return <Loading label={t("parametrage.etat.chargement")} />;
  const c = etat.certificat;
  const secret = ligneSecret(etat.secret);
  const lignesCertificat = c ? [
    [t("parametrage.etat.prop_sujet"), c.sujet],
    [t("parametrage.etat.prop_emetteur"), <>{c.emetteur} {c.auto_signe && <BadgeStatut>{t("parametrage.etat.auto_signe")}</BadgeStatut>}</>],
    [t("parametrage.etat.prop_validite"), t("parametrage.etat.validite_valeur", { du: c.valide_du, au: c.valide_au, jours: c.jours_restants })],
    [t("parametrage.etat.prop_empreinte"), <span className="k-id k-coupe">{c.empreinte_sha256}</span>],
  ] : [[t("parametrage.etat.prop_certificat"), t("parametrage.etat.certificat_absent")]];
  const chaine = ligneChaine(etat.chaine);
  const horloge = ligneHorloge(etat.horloge);
  const horodatage = ligneHorodatage(etat.horodatage);
  return (
    <>
      <CarteParametre titre={t("parametrage.etat.certificat_titre")}>
        <ListeProprietes lignes={[
          [t("parametrage.etat.prop_secret"), secret && <>{secret.alerte && <BadgeStatut ton="danger">{secret.etiquette}</BadgeStatut>} {secret.texte}</>],
          ...lignesCertificat,
          [t("parametrage.etat.prop_chaine"), chaine && <>{chaine.alerte && <BadgeStatut ton="danger">{chaine.etiquette}</BadgeStatut>} {chaine.texte}</>],
          [t("parametrage.etat.prop_tsa"), etat.autorite_de_temps || t("parametrage.etat.tsa_non_configuree")],
          [t("parametrage.etat.prop_rfc3161"), horodatage && <>{horodatage.alerte && <BadgeStatut ton="danger">{horodatage.etiquette}</BadgeStatut>} {horodatage.texte}</>],
          [t("parametrage.etat.prop_horloge"), horloge && <>{horloge.alerte && <BadgeStatut ton="danger">{horloge.etiquette}</BadgeStatut>} {horloge.texte}</>],
          [t("parametrage.etat.prop_serveurs_temps"), horloge && horloge.serveurs.length > 0 && horloge.serveurs.join(" ; ")],
        ]} />
        {etat.autorite_de_temps && (
          <div className="k-rangee">
            <Bouton onClick={essayer} disabled={occupe}>{t("parametrage.etat.tester_tsa")}</Bouton>
            <span className="muted">{t("parametrage.etat.tester_tsa_aide")}</span>
          </div>
        )}
        <p role="status" className="muted">{message}</p>
      </CarteParametre>
      <CarteParametre titre={t("parametrage.etat.deploiement_titre")}>
        <ListeProprietes lignes={[
          [t("parametrage.etat.prop_signature"), etat.signature_manuscrite_obligatoire ? t("parametrage.etat.signature_oui") : t("parametrage.etat.signature_non")],
          [t("parametrage.etat.prop_stockage"), t("parametrage.etat.stockage_valeur", { stockage: etat.stockage })],
          [t("parametrage.etat.prop_import"), t("parametrage.etat.import_valeur", { mo: etat.limites.import_mo, lignes: etat.limites.import_lignes })],
          [t("parametrage.etat.prop_chartes"), t("parametrage.etat.chartes_valeur", { mo: etat.limites.charte_mo, pages: etat.limites.charte_pages })],
        ]} />
        <p className="muted">{t("parametrage.etat.deploiement_aide")}</p>
      </CarteParametre>
    </>
  );
}

// Rappel a cocher dont la phrase porte une valeur (delai, frequence). Les <label htmlFor> ne contiennent que le texte :
// cliquer dessus coche la case, et le champ numerique garde son propre nom accessible (jamais dans l'etiquette).
function Rappel({ coche, onCoche, avant, champ = null, apres = null, aide = null }) {
  const id = useId();
  return (
    <li>
      <div className="k-case k-case-phrase">
        <input type="checkbox" id={id} checked={coche} onChange={onCoche} />
        <span>
          <label htmlFor={id}>{avant}</label>
          {champ}
          {apres && <label htmlFor={id}>{apres}</label>}
        </span>
      </div>
      {aide && <p className="muted k-aide">{aide}</p>}
    </li>
  );
}

function NombreCourt({ libelle, ...saisie }) {
  return <input type="number" className="k-saisie k-nombre-court" aria-label={libelle} {...saisie} />;
}

// Reglages d'e-mail : quatre cartes, un seul enregistrement cote serveur. Chaque carte annonce son propre etat et son
// bouton Enregistrer a partir des cles qu'elle porte ; l'enregistrement envoie le schema complet (MailConfigIn) avec les
// seules cles de la carte, et n'applique que celles-la : les brouillons des autres cartes ne partent pas et restent.
const CLES_SMTP = ["hote", "port", "securite", "utilisateur", "expediteur", "liste", "verifier_cert"];
const CLES_RAPPELS = ["renouv", "renouv_jours", "relance_renouv_jours", "depart", "depart_jours", "relance_jours",
  "securite_dpo_heures", "nonrestit", "nonrestit_sem", "besoins", "besoins_jours", "purge", "purge_sem", "revue", "heure"];
const CLES_RAPPORT = ["rapport", "rapport_jour", "rapport_pj"];
const CLES_ENVOI = ["actif"];

// E-mails : serveur SMTP externe, rappels automatiques et rapport mensuel.
function Courriel({ setErr, setMsg }) {
  const confirm = useConfirm();
  const [data, setData] = useState(null);
  const [f, setF] = useState(null);
  const [apercu, setApercu] = useState(null);

  const load = async () => {
    const d = await api.get("/mail/config");
    setData(d);
    setF(d.config);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);

  const run = async (fn, okMsg) => {
    setErr(null); setMsg(null);
    try { const r = await fn(); if (okMsg) setMsg(typeof okMsg === "function" ? okMsg(r) : okMsg); return r; } catch (ex) { setErr(errorText(ex)); }
  };

  if (!data || !f) return <Loading label={t("parametrage.mail.chargement")} />;
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const setN = (k) => (e) => setF({ ...f, [k]: Number(e.target.value) });
  const setBrut = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const validationRelances = validerRelancesMail(f);
  const save = (cles) => (e) => {
    if (e) e.preventDefault();
    if (cles === CLES_RAPPELS && !validationRelances.valide) {
      const msgErr = Object.values(validationRelances.erreurs)[0];
      if (msgErr) setErr(msgErr);
      return;
    }
    const payload = fusionnerCles(data.config, f, cles);
    if (cles === CLES_RAPPELS) {
      payload.relance_renouv_jours = validationRelances.valeurs.relance_renouv_jours;
      payload.relance_jours = validationRelances.valeurs.relance_jours;
      payload.securite_dpo_heures = validationRelances.valeurs.securite_dpo_heures;
    }
    return run(async () => {
      const d = await api.put("/mail/config", payload);
      setData(d);
      setF((courant) => fusionnerCles(courant, d.config, cles));
      return d;
    }, t("parametrage.mail.msg_reglages"));
  };
  const modifieCarte = (cles) => cles.some((k) => String(f[k]) !== String(data.config[k]));
  const piedCarte = (cles) => ({
    modifie: modifieCarte(cles),
    onEnregistrer: save(cles),
    onAnnuler: () => setF((courant) => fusionnerCles(courant, data.config, cles)),
  });
  const summary = (r) => {
    const x = r.resultat || {};
    const parts = Object.entries(x).map(([k, v]) => {
      const nom = k === "rapport" ? t("parametrage.mail.exec_rapport") : t("parametrage.mail.exec_rappels");
      const err = v.erreurs.length ? `, ${tn("parametrage.mail.nb_erreurs", v.erreurs.length)}` : "";
      return `${nom} : ${tn("parametrage.mail.nb_messages", v.envoyes)}${err}`;
    });
    return parts.length ? t("parametrage.mail.exec_terminee", { detail: parts.join(" ; ") }) : t("parametrage.mail.rien_a_envoyer");
  };
  const envoyer = async (rappels) => {
    const ok = await confirm({
      title: t(rappels ? "parametrage.mail.envoyer_rappels_titre" : "parametrage.mail.envoyer_rapport_titre"),
      message: t("parametrage.mail.envoyer_message"),
      confirmLabel: t("parametrage.mail.envoyer_confirmer"),
    });
    if (!ok) return;
    await run(() => api.post("/mail/executer", { rappels, rapport: !rappels }), summary);
    load();
  };

  const colonnesApercu = [
    { cle: "destinataire", titre: t("parametrage.mail.col_destinataire") },
    ...[
      ["renouv", t("parametrage.mail.col_renouv")],
      ["depart", t("parametrage.mail.col_depart")],
      ["nonrestit", t("parametrage.mail.col_nonrestit")],
      ["besoins", t("parametrage.mail.col_besoins")],
      ["purge", t("parametrage.mail.col_purge")],
      ["revue", t("parametrage.mail.col_revue")],
    ].map(([cle, titre]) => ({ cle, titre, classe: "k-nombre", rendu: (d) => d.elements[cle] || 0 })),
  ];

  return (
    <>
      <CarteParametre titre={t("parametrage.mail.smtp_titre")} aide={t("parametrage.mail.smtp_aide")} {...piedCarte(CLES_SMTP)}>
        <div className="k-grille-form">
          <Champ libelle={t("parametrage.mail.champ_serveur")} value={f.hote} onChange={set("hote")} placeholder="smtp.entreprise.local" />
          <Champ libelle={t("parametrage.mail.champ_port")} type="number" min="1" max="65535" value={f.port} onChange={setN("port")} />
          <Champ libelle={t("parametrage.mail.champ_securite")} element="select" value={f.securite} onChange={set("securite")}>
            <option value="aucune">{t("parametrage.mail.securite_aucune")}</option>
            <option value="starttls">STARTTLS</option>
            <option value="ssl">SSL / TLS</option>
          </Champ>
          <Champ libelle={t("parametrage.mail.champ_identifiant")} value={f.utilisateur} onChange={set("utilisateur")} autoComplete="off" />
          <Champ libelle={t("parametrage.mail.champ_expediteur")} value={f.expediteur} onChange={set("expediteur")} placeholder="kikan@entreprise.local" />
          <Champ libelle={t("parametrage.mail.champ_liste")} value={f.liste} onChange={set("liste")} placeholder="informatique@entreprise.local" />
          <label className="k-case k-pleine"><input type="checkbox" checked={f.verifier_cert} onChange={set("verifier_cert")} />
            <span>{t("parametrage.mail.verifier_cert")}</span></label>
        </div>
        <div className="k-secret">
          <span>{t("parametrage.mail.mdp_libelle")}</span>
          {data.mot_de_passe_defini ? <BadgeStatut ton="ok">{t("parametrage.mail.mdp_defini")}</BadgeStatut> : <BadgeStatut>{t("parametrage.mail.mdp_non_defini")}</BadgeStatut>}
          <span className="muted">{t("parametrage.mail.mdp_note_avant")}<code>KIKAN_SMTP_PASSWORD</code>{t("parametrage.mail.mdp_note_apres")}</span>
        </div>
        {!data.lien_defini && <p className="muted">{t("parametrage.mail.lien_absent")}</p>}
      </CarteParametre>

      <CarteParametre titre={t("parametrage.mail.rappels_titre")} aide={t("parametrage.mail.rappels_aide")} {...piedCarte(CLES_RAPPELS)}>
        <ul className="k-liste-cases">
          <Rappel coche={f.renouv} onCoche={set("renouv")}
            avant={t("parametrage.mail.rappel_renouv_avant")}
            champ={(
              <>
                <NombreCourt libelle={t("parametrage.mail.rappel_renouv_champ")} min="1" max="730" value={f.renouv_jours} onChange={setN("renouv_jours")} />
                {t("parametrage.mail.rappel_renouv_milieu")}
                <NombreCourt libelle={t("parametrage.mail.rappel_relance_renouv_champ")}
                  min={BORNES_RELANCES_MAIL.relance_renouv_jours.min} max={BORNES_RELANCES_MAIL.relance_renouv_jours.max}
                  value={f.relance_renouv_jours} onChange={setBrut("relance_renouv_jours")} />
              </>
            )}
            apres={t("parametrage.mail.rappel_renouv_apres")}
            aide={t("parametrage.mail.aide_relance_renouv")} />
          <Rappel coche={f.depart} onCoche={set("depart")}
            avant={t("parametrage.mail.rappel_depart_avant")}
            champ={<NombreCourt libelle={t("parametrage.mail.rappel_depart_champ")} min="1" max="90" value={f.depart_jours} onChange={setN("depart_jours")} />}
            apres={t("parametrage.mail.rappel_depart_apres", { jours: f.relance_jours })} />
          <Rappel coche={f.nonrestit} onCoche={set("nonrestit")}
            avant={t("parametrage.mail.rappel_nonrestit_avant")}
            champ={<NombreCourt libelle={t("parametrage.mail.rappel_nonrestit_champ")} min="1" max="12" value={f.nonrestit_sem} onChange={setN("nonrestit_sem")} />}
            apres={tn("parametrage.mail.rappel_semaines", f.nonrestit_sem)} />
          <Rappel coche={f.besoins} onCoche={set("besoins")}
            avant={t("parametrage.mail.rappel_besoins_avant")}
            champ={<NombreCourt libelle={t("parametrage.mail.rappel_besoins_champ")} min="1" max="90" value={f.besoins_jours} onChange={setN("besoins_jours")} />}
            apres={t("parametrage.mail.rappel_besoins_apres", { jours: f.relance_jours })} />
          <Rappel coche={f.purge} onCoche={set("purge")}
            avant={t("parametrage.mail.rappel_purge_avant")}
            champ={<NombreCourt libelle={t("parametrage.mail.rappel_purge_champ")} min="1" max="12" value={f.purge_sem} onChange={setN("purge_sem")} />}
            apres={tn("parametrage.mail.rappel_semaines", f.purge_sem)} />
          <Rappel coche={f.revue} onCoche={set("revue")}
            avant={t("parametrage.mail.rappel_revue", { jours: f.relance_jours })} />
          <li>
            <div className="k-case k-case-phrase">
              <span>
                <label htmlFor="relance-jours">{t("parametrage.mail.relance_jours_libelle")} </label>
                <NombreCourt id="relance-jours" min={BORNES_RELANCES_MAIL.relance_jours.min} max={BORNES_RELANCES_MAIL.relance_jours.max}
                  value={f.relance_jours} onChange={setBrut("relance_jours")} />
                <label htmlFor="relance-jours">{t("parametrage.mail.relance_jours_apres")}</label>
              </span>
            </div>
          </li>
          <li>
            <div className="k-case k-case-phrase">
              <span>
                <label htmlFor="securite-dpo-heures">{t("parametrage.mail.securite_dpo_libelle")} </label>
                <NombreCourt id="securite-dpo-heures" min={BORNES_RELANCES_MAIL.securite_dpo_heures.min} max={BORNES_RELANCES_MAIL.securite_dpo_heures.max}
                  value={f.securite_dpo_heures} onChange={setBrut("securite_dpo_heures")} />
                <label htmlFor="securite-dpo-heures">{t("parametrage.mail.securite_dpo_apres")}</label>
              </span>
            </div>
          </li>
        </ul>
        {!validationRelances.valide && (
          <p className="k-encadre danger" role="alert">
            {Object.values(validationRelances.erreurs).join(" ")}
          </p>
        )}
        <p className="k-rangee k-espace-haut">
          <label className="k-libelle" htmlFor="heure-envoi">{t("parametrage.mail.heure_libelle")}</label>
          <NombreCourt id="heure-envoi" min="0" max="23" value={f.heure} onChange={setN("heure")} />{t("parametrage.mail.heure_apres")}
        </p>
      </CarteParametre>

      <CarteParametre titre={t("parametrage.mail.rapport_titre")} aide={t("parametrage.mail.rapport_aide")} {...piedCarte(CLES_RAPPORT)}>
        <ul className="k-liste-cases">
          <Rappel coche={f.rapport} onCoche={set("rapport")}
            avant={t("parametrage.mail.rapport_avant")}
            champ={<NombreCourt libelle={t("parametrage.mail.rapport_champ")} min="1" max="28" value={f.rapport_jour} onChange={setN("rapport_jour")} />} />
        </ul>
        <Champ className="k-champ-moyen k-espace-haut" libelle={t("parametrage.mail.rapport_pj")} element="select" value={f.rapport_pj} onChange={set("rapport_pj")}>
          <option value="aucune">{t("parametrage.mail.pj_aucune")}</option>
          <option value="xlsx">{t("parametrage.mail.pj_xlsx")}</option>
          <option value="pdf">{t("parametrage.mail.pj_pdf")}</option>
        </Champ>
      </CarteParametre>

      <CarteParametre titre={t("parametrage.mail.envoi_titre")} {...piedCarte(CLES_ENVOI)}>
        <label className="k-case"><input type="checkbox" checked={f.actif} onChange={set("actif")} />
          <strong>{t("parametrage.mail.activer_envoi")}</strong></label>
        <div className="k-rangee k-espace-haut">
          <Bouton onClick={() => run(() => api.post("/mail/test", {}), (r) => t("parametrage.mail.msg_test_envoye", { destinataire: r.destinataire }))}>{t("parametrage.mail.btn_test")}</Bouton>
          <Bouton onClick={async () => { const r = await run(() => api.get("/mail/apercu")); if (r) setApercu(r); }}>{t("parametrage.mail.btn_apercu")}</Bouton>
          <Bouton onClick={() => envoyer(true)}>{t("parametrage.mail.btn_rappels")}</Bouton>
          <Bouton onClick={() => envoyer(false)}>{t("parametrage.mail.btn_rapport")}</Bouton>
        </div>
        <p className="muted">
          {t("parametrage.mail.note_test", {
            date: data.derniere_execution ? data.derniere_execution.replace("T", " ") : t("parametrage.mail.jamais"),
            resultat: data.dernier_resultat ? ` (${data.dernier_resultat})` : "",
          })}
        </p>
        {data.derniere_erreur && <p className="k-encadre danger">{t("parametrage.mail.derniere_erreur", { erreur: data.derniere_erreur })}</p>}
      </CarteParametre>

      {apercu && (
        <CarteParametre titre={t("parametrage.mail.apercu_titre")}>
          <Tableau legende={t("parametrage.mail.apercu_legende")} colonnes={colonnesApercu} lignes={apercu.rappels} cleLigne={(d) => d.destinataire}
                   empilable vide={t("parametrage.mail.apercu_vide")} />
          <p className="muted">
            {t("parametrage.mail.apercu_rapport", {
              destinataires: apercu.rapport.length ? apercu.rapport.join(", ") : t("parametrage.mail.apercu_aucun_dest"),
            })}
          </p>
        </CarteParametre>
      )}
    </>
  );
}

// Tableau de bord : duree pendant laquelle un salarie sorti reste dans les sortis recents.
function AccueilSettings({ setErr, setMsg }) {
  const [data, setData] = useState(null);
  const [jours, setJours] = useState("");

  const load = async () => {
    const d = await api.get("/parametres/accueil");
    setData(d);
    setJours(String(d.jours_sortis_recents));
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);

  if (!data) return <Loading label={t("parametrage.accueil.chargement")} />;
  const modifie = jours !== String(data.jours_sortis_recents);
  const save = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    const valeur = joursSortisRecentsValides(jours, data.min, data.max);
    if (valeur === null) {
      setErr(t("parametrage.accueil.erreur_bornes", { min: data.min, max: data.max }));
      return;
    }
    try {
      const d = await api.put("/parametres/accueil", { jours_sortis_recents: valeur });
      setData(d);
      setJours(String(d.jours_sortis_recents));
      setMsg(t("parametrage.accueil.msg_enregistre"));
    } catch (ex) { setErr(errorText(ex)); }
  };

  return (
    <CarteParametre titre={t("parametrage.accueil.titre")} aide={t("parametrage.accueil.aide")}
      modifie={modifie} onEnregistrer={save} onAnnuler={() => setJours(String(data.jours_sortis_recents))}>
      <div className="k-grille-form">
        <Champ libelle={t("parametrage.accueil.champ_jours")} type="number" min={data.min} max={data.max}
          value={jours} onChange={(e) => setJours(e.target.value)} />
      </div>
      <p className="muted">{t("parametrage.accueil.aide_bornes", { min: data.min, max: data.max, defaut: data.defaut })}</p>
    </CarteParametre>
  );
}

function TicketsSettings({ setErr, setMsg }) {
  const [cfg, setCfg] = useState({
    cloture_auto_jours: 7,
    delais_cibles_heures: { critique: 4, haute: 24, moyenne: 72, faible: 120 },
    pj_taille_max_mio: 5,
    pj_plafond_global_mio: 2048,
    pj_max_par_ticket: 5,
    campagne_fenetre_heures: 48,
    campagne_seuil: 5,
  });
  const [cfgCor, setCfgCor] = useState({
    correctif_delai_court_jours: 14,
    correctif_delai_long_jours: 30,
    correctif_alerte_avant_jours: 4,
  });
  const [natures, setNatures] = useState([]);
  const [hoteTeste, setHoteTeste] = useState(null);
  const [essai, setEssai] = useState(null);   // resultat du dernier « Tester » : { erreur, texte }
  const [ref, setRef] = useState(null);   // reglages du dernier enregistrement
  const [refCor, setRefCor] = useState(null);
  const verrouCorrectifsRef = useRef(false);
  const confirmer = useConfirm();
  const [charge, setCharge] = useState(false);
  const [veille, setVeille] = useState(false);
  const [lecture, setLecture] = useState(null);   // etat de la derniere lecture de la veille
  const [nouvelle, setNouvelle] = useState({ code: "", libelle: "", signale_securite: false, suivi_correctif: false, ordre: 90 });

  const corps = () => ({
    cloture_auto_jours: Number(cfg.cloture_auto_jours),
    delais_cibles_heures: Object.fromEntries(
      Object.entries(cfg.delais_cibles_heures).map(([k, v]) => [k, Number(v)])
    ),
    pj_taille_max_mio: Number(cfg.pj_taille_max_mio ?? 5),
    pj_plafond_global_mio: Number(cfg.pj_plafond_global_mio ?? 2048),
    pj_max_par_ticket: Number(cfg.pj_max_par_ticket ?? 5),
    campagne_fenetre_heures: Number(cfg.campagne_fenetre_heures ?? 48),
    campagne_seuil: Number(cfg.campagne_seuil ?? 5),
  });

  const corpsCor = () => ({
    correctif_delai_court_jours: Number(cfgCor.correctif_delai_court_jours),
    correctif_delai_long_jours: Number(cfgCor.correctif_delai_long_jours),
    correctif_alerte_avant_jours: Number(cfgCor.correctif_alerte_avant_jours),
    correctif_import_certfr: Boolean(cfgCor.correctif_import_certfr),
    correctif_certfr_hote: (cfgCor.correctif_certfr_hote ?? HOTE_CERTFR_DEFAUT).trim().toLowerCase(),
    correctif_veille_mots: cfgCor.correctif_veille_mots ?? "",
    ...Object.fromEntries(DUREES_VEILLE.map(({ cle, defaut }) => [cle, Number(cfgCor[cle] ?? defaut)])),
    [PLAFOND_FICHES_VEILLE.cle]: Number(cfgCor[PLAFOND_FICHES_VEILLE.cle] ?? PLAFOND_FICHES_VEILLE.defaut),
  });

  const extraireClassique = (p) => ({
    cloture_auto_jours: p.cloture_auto_jours,
    delais_cibles_heures: p.delais_cibles_heures,
    pj_taille_max_mio: p.pj_taille_max_mio,
    pj_plafond_global_mio: p.pj_plafond_global_mio,
    pj_max_par_ticket: p.pj_max_par_ticket ?? 5,
    campagne_fenetre_heures: p.campagne_fenetre_heures,
    campagne_seuil: p.campagne_seuil,
  });

  const extraireCorrectifs = (p) => ({
    correctif_delai_court_jours: p.correctif_delai_court_jours ?? 14,
    correctif_delai_long_jours: p.correctif_delai_long_jours ?? 30,
    correctif_alerte_avant_jours: p.correctif_alerte_avant_jours ?? 4,
    correctif_import_certfr: p.correctif_import_certfr ?? false,
    correctif_certfr_hote: p.correctif_certfr_hote ?? HOTE_CERTFR_DEFAUT,
    correctif_veille_mots: (p.correctif_veille_mots ?? []).join(", "),
    ...Object.fromEntries(DUREES_VEILLE.map(({ cle, defaut }) => [cle, p[cle] ?? defaut])),
    [PLAFOND_FICHES_VEILLE.cle]: p[PLAFOND_FICHES_VEILLE.cle] ?? PLAFOND_FICHES_VEILLE.defaut,
  });

  const lireLecture = () => api.get("/correctifs/avis?limit=1")
    .then((r) => setLecture(r.veille))
    .catch(() => setLecture(null));   // une indication : son absence ne bloque pas le reglage

  const load = async () => {
    const [p, n] = await Promise.all([api.get("/parametres/tickets"), api.get("/tickets/natures?inclure_inactives=true")]);
    const cl = extraireClassique(p);
    const co = extraireCorrectifs(p);
    setCfg(cl);
    setRef(empreinte(cl));
    setCfgCor(co);
    setRefCor(empreinte(co));
    setVeille(Boolean(p.correctif_veille_certfr));
    setNatures(n || []);
    setCharge(true);
    await lireLecture();
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);

  const saveCfg = async (e) => {
    e.preventDefault();
    if (!charge) return;
    setErr(null); setMsg(null);
    try {
      const r = await api.put("/parametres/tickets", corps());
      const cl = extraireClassique(r);
      setCfg(cl);
      setRef(empreinte(cl));
      setMsg(t("parametrage.tickets.msg_enregistres"));
    } catch (e2) { setErr(errorText(e2)); }
  };

  const saveCorrectifs = async (e) => {
    e.preventDefault();
    if (!charge) return;
    await avecVerrouSynchrone(verrouCorrectifsRef, async () => {
      setErr(null); setMsg(null);
      const hote = { saisi: corpsCor().correctif_certfr_hote, enregistre: JSON.parse(refCor).correctif_certfr_hote, teste: hoteTeste };
      if (testRequisHoteCertFr(hote)) { setErr(t("parametrage.tickets.certfr_test_requis")); return; }
      try {
        const saisie = corpsCor();
        const enregistre = JSON.parse(refCor);
        const res = await enregistrerCorrectifsVeille({
          enregistre,
          saisie,
          lireServeur: () => api.get("/parametres/tickets"),
          confirmerBaisse: ({ message }) => confirmer({
            title: t("parametrage.tickets.veille_conservation_confirmer_titre"),
            message,
            confirmLabel: t("parametrage.tickets.veille_conservation_confirmer_bouton"),
            danger: true,
          }),
          envoyer: (corps) => api.put("/parametres/tickets", corps),
        });
        if (!res.enregistre) {
          if (res.annule && res.maj) {
            const frais = extraireCorrectifs(res.maj);
            setRefCor(empreinte(frais));
            setCfgCor(fusionnerServeurEtSaisie(enregistre, cfgCor, frais));
            setVeille(Boolean(res.maj.correctif_veille_certfr));
          } else if (res.sansChangement) {
            setMsg(t("parametrage.tickets.msg_correctifs_enregistres"));
          }
          return;
        }
        const r = res.maj;
        const co = extraireCorrectifs(r);
        setCfgCor(co);
        setRefCor(empreinte(co));
        setVeille(Boolean(r.correctif_veille_certfr));   // couper l'import coupe la veille
        setMsg(t("parametrage.tickets.msg_correctifs_enregistres"));
        await lireLecture();   // un nouvel intervalle deplace la prochaine lecture
      } catch (e2) { setErr(errorText(e2)); }
    });
  };

  // Applique tout de suite, sans toucher aux autres reglages de la carte en cours de saisie.
  const basculerVeille = async (active) => {
    setErr(null); setMsg(null);
    try {
      const r = await api.put("/parametres/tickets", { correctif_veille_certfr: active });
      setVeille(Boolean(r.correctif_veille_certfr));
      await lireLecture();   // une nouvelle activation repart de zero
      setMsg(t(r.correctif_veille_certfr ? "parametrage.tickets.veille_activee" : "parametrage.tickets.veille_desactivee"));
    } catch (e2) { setErr(errorText(e2)); }
  };

  const motsEnregistres = Boolean(refCor && JSON.parse(refCor).correctif_veille_mots);

  const priseEnCompte = textePriseEnCompte(lecture);
  const saisirHote = (valeur) => {
    setCfgCor((c) => ({ ...c, correctif_certfr_hote: valeur }));
    setEssai(null);
  };

  const testerHote = async () => {
    const { correctif_certfr_hote: hote } = corpsCor();
    setEssai({ texte: t("parametrage.tickets.certfr_essai_en_cours") });
    try {
      const avis = await api.post("/correctifs/certfr/tester", { hote });
      setHoteTeste(hote);
      setEssai({ texte: t("parametrage.tickets.certfr_essai_reussi", { reference: avis.reference, titre: avis.titre }) });
    } catch (e) { setEssai({ erreur: true, texte: errorText(e) }); }
  };

  const toggleNature = async (n, patch) => {
    setErr(null); setMsg(null);
    try {
      await api.put(`/tickets/natures/${n.id}`, patch);
      setNatures(await api.get("/tickets/natures?inclure_inactives=true"));
      setMsg(t("parametrage.tickets.msg_nature_maj"));
    } catch (e2) { setErr(errorText(e2)); }
  };

  const addNature = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      await api.post("/tickets/natures", { ...nouvelle, ordre: Number(nouvelle.ordre) });
      setNouvelle({ code: "", libelle: "", signale_securite: false, suivi_correctif: false, ordre: 90 });
      setNatures(await api.get("/tickets/natures?inclure_inactives=true"));
      setMsg(t("parametrage.tickets.msg_nature_ajoutee"));
    } catch (e2) { setErr(errorText(e2)); }
  };

  const importEnregistre = Boolean(refCor && JSON.parse(refCor).correctif_import_certfr);

  const textesDurees = {
    correctif_veille_intervalle_heures: {
      libelle: t("parametrage.tickets.veille_intervalle"), aide: t("parametrage.tickets.veille_intervalle_aide"),
    },
    correctif_veille_alerte_heures: {
      libelle: t("parametrage.tickets.veille_alerte"), aide: t("parametrage.tickets.veille_alerte_aide"),
    },
    correctif_veille_conservation_jours: {
      libelle: t("parametrage.tickets.veille_conservation"), aide: t("parametrage.tickets.veille_conservation_aide"),
    },
  };

  const colonnesNatures = [
    { cle: "code", titre: t("parametrage.tickets.col_code"), rendu: (n) => <span className="k-id">{n.code}</span> },
    { cle: "libelle", titre: t("parametrage.tickets.col_libelle"), rendu: (n) => <Donnee>{n.libelle}</Donnee> },
    { cle: "securite", titre: t("parametrage.tickets.col_securite"), rendu: (n) => (
      <input type="checkbox" className="k-coche" aria-label={t("parametrage.tickets.securite_aria", { libelle: n.libelle })}
             checked={n.signale_securite} disabled={Boolean(n.suivi_correctif)}
             onChange={(e) => toggleNature(n, { signale_securite: e.target.checked })} />
    ) },
    { cle: "correctif", titre: t("parametrage.tickets.col_correctif"), rendu: (n) => (
      <input type="checkbox" className="k-coche" aria-label={t("parametrage.tickets.correctif_aria", { libelle: n.libelle })}
             checked={Boolean(n.suivi_correctif)} disabled={Boolean(n.signale_securite)}
             onChange={(e) => toggleNature(n, { suivi_correctif: e.target.checked })} />
    ) },
    { cle: "actif", titre: t("parametrage.tickets.col_actif"), rendu: (n) => (
      <input type="checkbox" className="k-coche" aria-label={t("parametrage.tickets.actif_aria", { libelle: n.libelle })} checked={n.actif} onChange={(e) => toggleNature(n, { actif: e.target.checked })} />
    ) },
  ];

  if (!charge) return <Loading label={t("commun.chargement")} />;

  return (
    <>
      <CarteParametre titre={t("parametrage.tickets.cloture_titre")} aide={t("parametrage.tickets.cloture_aide")}
        modifie={estModifie(ref, corps())} onEnregistrer={saveCfg} onAnnuler={() => setCfg(JSON.parse(ref))}>
        <div className="k-grille-form">
          <Champ libelle={t("parametrage.tickets.champ_cloture")} type="number" min="0" max="90" value={cfg.cloture_auto_jours}
                 onChange={(e) => setCfg({ ...cfg, cloture_auto_jours: e.target.value })} />
          <Champ libelle={t("parametrage.tickets.champ_pj_max")} type="number" min="1" max="10" value={cfg.pj_taille_max_mio ?? 5}
                 onChange={(e) => setCfg({ ...cfg, pj_taille_max_mio: e.target.value })} />
          <Champ libelle={t("parametrage.tickets.champ_pj_plafond")} type="number" min="10" max="51200" value={cfg.pj_plafond_global_mio ?? 2048}
                 onChange={(e) => setCfg({ ...cfg, pj_plafond_global_mio: e.target.value })} />
          <Champ libelle={t("parametrage.tickets.champ_pj_nombre")} type="number" min="1" max="20" required
                 value={cfg.pj_max_par_ticket ?? 5}
                 onChange={(e) => setCfg({ ...cfg, pj_max_par_ticket: e.target.value })} />
          {["critique", "haute", "moyenne", "faible"].map((c) => (
            <Champ key={c} libelle={t(`parametrage.tickets.delai_${c}`)} type="number" min="1" max="720" value={cfg.delais_cibles_heures[c] ?? ""}
                   onChange={(e) => setCfg({ ...cfg, delais_cibles_heures: { ...cfg.delais_cibles_heures, [c]: e.target.value } })} />
          ))}
          <Champ libelle={t("parametrage.tickets.champ_campagne")} element="select" value={cfg.campagne_fenetre_heures ?? 48}
                 onChange={(e) => setCfg({ ...cfg, campagne_fenetre_heures: e.target.value })}
                 aide={t("parametrage.tickets.aide_campagne")}>
            <option value="0">{t("parametrage.tickets.campagne_0")}</option>
            <option value="24">{t("parametrage.tickets.campagne_24")}</option>
            <option value="48">{t("parametrage.tickets.campagne_48")}</option>
            <option value="72">{t("parametrage.tickets.campagne_72")}</option>
          </Champ>
          <Champ libelle={t("parametrage.tickets.champ_seuil")} type="number" min="1" max="50" required value={cfg.campagne_seuil ?? 5}
                 onChange={(e) => setCfg({ ...cfg, campagne_seuil: e.target.value })}
                 aide={t("parametrage.tickets.aide_seuil")} />
        </div>
      </CarteParametre>

      <CarteParametre titre={t("parametrage.tickets.correctifs_titre")} aide={t("parametrage.tickets.correctifs_aide")}
        modifie={estModifie(refCor, corpsCor())} onEnregistrer={saveCorrectifs} onAnnuler={() => setCfgCor(JSON.parse(refCor))}>
        <div className="k-grille-form">
          <Champ libelle={t("parametrage.tickets.correctif_delai_court")} type="number" min="1" max="90" required
                 value={cfgCor.correctif_delai_court_jours}
                 onChange={(e) => setCfgCor({ ...cfgCor, correctif_delai_court_jours: e.target.value })} />
          <Champ libelle={t("parametrage.tickets.correctif_delai_long")} type="number" min={cfgCor.correctif_delai_court_jours || 1} max="180" required
                 value={cfgCor.correctif_delai_long_jours}
                 onChange={(e) => setCfgCor({ ...cfgCor, correctif_delai_long_jours: e.target.value })} />
          <Champ libelle={t("parametrage.tickets.correctif_alerte")} type="number" min="0" max={Math.max(0, Number(cfgCor.correctif_delai_court_jours || 1) - 1)} required
                 value={cfgCor.correctif_alerte_avant_jours}
                 onChange={(e) => setCfgCor({ ...cfgCor, correctif_alerte_avant_jours: e.target.value })} />
          <label className="k-case k-pleine">
            <input type="checkbox" checked={Boolean(cfgCor.correctif_import_certfr)}
                   onChange={(e) => setCfgCor({ ...cfgCor, correctif_import_certfr: e.target.checked })} />
            <span>{t("parametrage.tickets.certfr_import")}</span>
          </label>
          <Champ className="k-pleine" libelle={t("parametrage.tickets.certfr_hote")} aide={t("parametrage.tickets.certfr_hote_aide")}
                 value={cfgCor.correctif_certfr_hote ?? HOTE_CERTFR_DEFAUT} onChange={(e) => saisirHote(e.target.value)}
                 maxLength={253} spellCheck={false} autoComplete="off" required />
        </div>
        <div className="k-rangee k-espace-haut">
          <Bouton onClick={testerHote}>{t("parametrage.tickets.certfr_tester")}</Bouton>
          <Bouton onClick={() => saisirHote(HOTE_CERTFR_DEFAUT)}>{t("parametrage.tickets.certfr_retablir")}</Bouton>
        </div>
        <p className={essai?.erreur ? "k-msg-erreur" : "k-aide"} role="status">{essai ? essai.texte : ""}</p>
        <h3>{t("parametrage.tickets.veille_titre")}</h3>
        <Interrupteur libelle={t("parametrage.tickets.veille_interrupteur")} coche={veille} onChange={basculerVeille}
                      disabled={!importEnregistre}
                      aide={importEnregistre ? tn("parametrage.tickets.veille_aide", Number(JSON.parse(refCor).correctif_veille_intervalle_heures))
                        : t("parametrage.tickets.veille_sans_import")} />
        <div className="k-grille-form k-espace-haut">
          {DUREES_VEILLE.map(({ cle, defaut, min, max }) => (
            <Champ key={cle} {...textesDurees[cle]} type="number" min={min} max={max} required value={cfgCor[cle] ?? defaut}
                   onChange={(e) => setCfgCor({ ...cfgCor, [cle]: e.target.value })} />
          ))}
          <Champ libelle={t("parametrage.tickets.veille_fiches_max")}
                 aide={t("parametrage.tickets.veille_fiches_max_aide")}
                 type="number" min={PLAFOND_FICHES_VEILLE.min} max={PLAFOND_FICHES_VEILLE.max} required
                 value={cfgCor[PLAFOND_FICHES_VEILLE.cle] ?? PLAFOND_FICHES_VEILLE.defaut}
                 onChange={(e) => setCfgCor({ ...cfgCor, [PLAFOND_FICHES_VEILLE.cle]: e.target.value })} />
        </div>
        <details className="k-espace-haut" open={motsEnregistres}>
          <summary>{t("parametrage.tickets.veille_mots_titre")}</summary>
          <Champ className="k-pleine" libelle={t("parametrage.tickets.veille_mots")} aide={t("parametrage.tickets.veille_mots_aide")}
                 value={cfgCor.correctif_veille_mots ?? ""} autoComplete="off" spellCheck={false}
                 onChange={(e) => setCfgCor({ ...cfgCor, correctif_veille_mots: e.target.value })} />
          {priseEnCompte && <p className="k-aide">{priseEnCompte}</p>}
          {motsEnregistres && lecture?.ignores > 0 && <p className="k-aide">{tn("parametrage.tickets.veille_ignores", lecture.ignores)}</p>}
        </details>
        <p className="k-espace-haut">
          <Link to="/parametres?theme=jetons&onglet=integrations#source-edr">{t("parametrage.tickets.lien_source_edr")}</Link>
        </p>
      </CarteParametre>

      <CarteParametre titre={t("parametrage.tickets.natures_titre")} aide={t("parametrage.tickets.natures_aide")}>
        <Tableau legende={t("parametrage.tickets.natures_legende")} legendeMasquee colonnes={colonnesNatures} lignes={natures} empilable vide={t("parametrage.tickets.natures_vide")} />
        <form className="k-grille-form k-espace-haut" onSubmit={addNature}>
          <Champ libelle={t("parametrage.tickets.nouveau_code")} value={nouvelle.code} onChange={(e) => setNouvelle({ ...nouvelle, code: e.target.value })} placeholder={t("parametrage.tickets.placeholder_code")} required />
          <Champ libelle={t("parametrage.tickets.col_libelle")} value={nouvelle.libelle} onChange={(e) => setNouvelle({ ...nouvelle, libelle: e.target.value })} placeholder={t("parametrage.tickets.placeholder_libelle")} required />
          <label className="k-case k-pleine">
            <input type="checkbox" checked={nouvelle.signale_securite}
                   onChange={(e) => setNouvelle({ ...nouvelle, signale_securite: e.target.checked, suivi_correctif: e.target.checked ? false : nouvelle.suivi_correctif })} />
            <span>{t("parametrage.tickets.signale_securite")}</span>
          </label>
          <label className="k-case k-pleine">
            <input type="checkbox" checked={nouvelle.suivi_correctif}
                   onChange={(e) => setNouvelle({ ...nouvelle, suivi_correctif: e.target.checked, signale_securite: e.target.checked ? false : nouvelle.signale_securite })} />
            <span>{t("parametrage.tickets.suivi_correctif")}</span>
          </label>
          <div className="k-rangee k-pleine"><Bouton type="submit">{t("parametrage.tickets.ajouter_nature")}</Bouton></div>
        </form>
      </CarteParametre>
    </>
  );
}

// Lot 6 : durees des previsions, statistiques et renouvellements (deux cartes, reglages globaux).
function PrevisionsSettings({ setErr, setMsg }) {
  const [pre, setPre] = useState(null);
  const [ren, setRen] = useState(null);
  const [fPre, setFPre] = useState(null);
  const [fRen, setFRen] = useState(null);
  const [refPre, setRefPre] = useState(null);
  const [refRen, setRefRen] = useState(null);
  const extrairePre = (d) => ({
    previsions_max_mois: d.previsions_max_mois,
    fenetre_defaut_mois: d.fenetre_defaut_mois,
  });
  const extraireRen = (d) => ({
    echeance_max_mois: d.echeance_max_mois,
    horizon_defaut_mois: d.horizon_defaut_mois,
    horizon_max_mois: d.horizon_max_mois,
  });
  useEffect(() => {
    Promise.all([api.get("/parametres/previsions"), api.get("/parametres/renouvellements")])
      .then(([p, r]) => {
        setPre(p); setRen(r);
        setFPre(extrairePre(p)); setFRen(extraireRen(r));
        setRefPre(empreinte(extrairePre(p))); setRefRen(empreinte(extraireRen(r)));
      })
      .catch((e) => setErr(errorText(e)));
  }, []);
  if (!pre || !ren || !fPre || !fRen) return <Loading label={t("commun.chargement")} />;
  const enregistrerPre = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      const p = await api.put("/parametres/previsions", {
        previsions_max_mois: Number(fPre.previsions_max_mois),
        fenetre_defaut_mois: Number(fPre.fenetre_defaut_mois),
      });
      setPre(p); setFPre(extrairePre(p)); setRefPre(empreinte(extrairePre(p)));
      setMsg(t("parametrage.previsions.msg_enregistres"));
    } catch (ex) { setErr(errorText(ex)); }
  };
  const enregistrerRen = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      const r = await api.put("/parametres/renouvellements", {
        echeance_max_mois: Number(fRen.echeance_max_mois),
        horizon_defaut_mois: Number(fRen.horizon_defaut_mois),
        horizon_max_mois: Number(fRen.horizon_max_mois),
      });
      setRen(r); setFRen(extraireRen(r)); setRefRen(empreinte(extraireRen(r)));
      setMsg(t("parametrage.renouvellements.msg_enregistres"));
    } catch (ex) { setErr(errorText(ex)); }
  };
  const set = (poser, form) => (cle) => (e) => poser({ ...form, [cle]: e.target.value });
  return (
    <>
      <CarteParametre titre={t("parametrage.previsions.titre")} aide={t("parametrage.previsions.aide")}
        modifie={estModifie(refPre, fPre)} onEnregistrer={enregistrerPre} onAnnuler={() => setFPre(JSON.parse(refPre))}>
        <div className="k-grille-form">
          <Champ libelle={t("parametrage.previsions.max_mois")} type="number" required
            min={pre.bornes.previsions_max_mois.min} max={pre.bornes.previsions_max_mois.max}
            aide={t("parametrage.previsions.max_mois_aide", pre.bornes.previsions_max_mois)}
            value={fPre.previsions_max_mois} onChange={set(setFPre, fPre)("previsions_max_mois")} />
          <Champ libelle={t("parametrage.previsions.fenetre_defaut")} type="number" required
            min={pre.bornes.fenetre_defaut_mois.min} max={pre.bornes.fenetre_defaut_mois.max}
            aide={t("parametrage.previsions.fenetre_defaut_aide", pre.bornes.fenetre_defaut_mois)}
            value={fPre.fenetre_defaut_mois} onChange={set(setFPre, fPre)("fenetre_defaut_mois")} />
        </div>
      </CarteParametre>
      <CarteParametre titre={t("parametrage.renouvellements.titre")} aide={t("parametrage.renouvellements.aide")}
        modifie={estModifie(refRen, fRen)} onEnregistrer={enregistrerRen} onAnnuler={() => setFRen(JSON.parse(refRen))}>
        <div className="k-grille-form">
          <Champ libelle={t("parametrage.renouvellements.echeance_max")} type="number" required
            min={ren.bornes.echeance_max_mois.min} max={ren.bornes.echeance_max_mois.max}
            aide={t("parametrage.renouvellements.echeance_max_aide", ren.bornes.echeance_max_mois)}
            value={fRen.echeance_max_mois} onChange={set(setFRen, fRen)("echeance_max_mois")} />
          <Champ libelle={t("parametrage.renouvellements.horizon_defaut")} type="number" required
            min={ren.bornes.horizon_defaut_mois.min} max={ren.bornes.horizon_defaut_mois.max}
            aide={t("parametrage.renouvellements.horizon_defaut_aide", ren.bornes.horizon_defaut_mois)}
            value={fRen.horizon_defaut_mois} onChange={set(setFRen, fRen)("horizon_defaut_mois")} />
          <Champ libelle={t("parametrage.renouvellements.horizon_max")} type="number" required
            min={ren.bornes.horizon_max_mois.min} max={ren.bornes.horizon_max_mois.max}
            aide={t("parametrage.renouvellements.horizon_max_aide", ren.bornes.horizon_max_mois)}
            value={fRen.horizon_max_mois} onChange={set(setFRen, fRen)("horizon_max_mois")} />
        </div>
      </CarteParametre>
    </>
  );
}

// Contenu du theme pour une section ; cle = parametre d'adresse ?onglet=.
export default function ThemeSupport({ cle, setErr, setMsg }) {
  const p = { setErr, setMsg };
  switch (cle) {
    case "tickets": return <TicketsSettings {...p} />;
    case "revue-acces": return <ParametresRevue {...p} />;
    case "mail": return <Courriel {...p} />;
    case "accueil": return <AccueilSettings {...p} />;
    case "pdf": return <PdfTemplate {...p} />;
    case "etat": return <Etat setErr={setErr} />;
    case "previsions": return <PrevisionsSettings {...p} />;
    default: return null;
  }
}
