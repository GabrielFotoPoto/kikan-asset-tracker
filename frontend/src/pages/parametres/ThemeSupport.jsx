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

import { useEffect, useId, useState } from "react";
import { api, downloadFile, errorText, fetchDataUrl } from "../../api.js";
import { useConfirm } from "../../components/ConfirmDialog.jsx";
import CarteParametre from "../../components/parametres/CarteParametre.jsx";
import { ListeProprietes } from "../../components/Reglages.jsx";
import { Loading } from "../../components/State.jsx";
import BadgeStatut from "../../components/charte/BadgeStatut.jsx";
import Bouton from "../../components/charte/Bouton.jsx";
import Champ from "../../components/charte/Champ.jsx";
import { useDialogueSuppression } from "../../components/charte/DialogueSuppression.jsx";
import Tableau from "../../components/charte/Tableau.jsx";
import { compter, pluriel } from "../../format.js";
import { empreinte, estModifie, fusionnerCles } from "../../parametrage.js";
import { ligneChaine, ligneHorloge, ligneHorodatage } from "../../scellement.js";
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

  const load = async () => {
    const t = await api.get("/parametres/pdf");
    setForm({ organisation: t.organisation, mentions: t.mentions, pied: t.pied, inclure_acces: !!t.inclure_acces });
    setRef(empreinte({ organisation: t.organisation, mentions: t.mentions, pied: t.pied, inclure_acces: !!t.inclure_acces }));
    setLogo(t.logo ? await fetchDataUrl("/parametres/pdf/logo") : null);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);
  useEffect(() => { fetchDataUrl("/parametres/pdf/apercu?format=png").then(setApercu).catch(() => setApercu(null)); }, [version]);

  const save = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      await api.put("/parametres/pdf", form);
      setRef(empreinte(form));
      setMsg("Modèle enregistré. Il s'applique aux prochains documents.");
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
        setMsg("Logo enregistré.");
        await load();
        setVersion((v) => v + 1);
      } catch (ex) { setErr(errorText(ex)); }
    };
    reader.readAsDataURL(file);
  };

  const removeLogo = async () => {
    setErr(null); setMsg(null);
    if (!(await demanderSuppression({ quoi: "le logo des documents", consequence: "Les prochains documents n'auront plus de logo. Les documents déjà signés ne changent pas." }))) return;
    try { await api.del("/parametres/pdf/logo"); setLogo(null); setMsg("Logo supprimé."); setVersion((v) => v + 1); } catch (ex) { setErr(errorText(ex)); }
  };

  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  return (
    <>
      <CarteParametre titre="Textes des documents"
        aide="S'applique à l'accusé de remise, à l'accusé de restitution et au rapport PDF. Chaque document signé conserve le modèle en vigueur le jour de la signature (empreinte enregistrée) : modifier ce modèle ne change aucun document existant."
        modifie={estModifie(ref, form)} onEnregistrer={save} onAnnuler={annuler}>
        <div className="k-grille-form">
          <Champ libelle="Nom de l'organisation (en-tête)" value={form.organisation} maxLength={120} onChange={set("organisation")} />
          <Champ libelle="Pied de page (une ligne)" value={form.pied} maxLength={300} onChange={set("pied")} />
          <Champ className="k-pleine" libelle="Mentions légales" element="textarea" rows={4} value={form.mentions} maxLength={1500} onChange={set("mentions")} />
          <label className="k-case k-pleine">
            <input type="checkbox" checked={form.inclure_acces} onChange={(e) => setForm({ ...form, inclure_acces: e.target.checked })} />
            <span>Inclure les accès applicatifs du salarié dans l'accusé de remise (liste figée au moment de la signature)</span>
          </label>
        </div>
      </CarteParametre>

      <CarteParametre titre="Logo" aide="PNG ou JPEG, 300 Ko et 1000 x 400 pixels au maximum. L'image est contrôlée et re-encodée par le serveur.">
        {logo && <img className="k-apercu-logo" src={logo} alt="Logo actuel" />}
        <div className="k-rangee">
          <label className="k-btn k-btn-secondaire k-depot">
            <input type="file" className="visually-hidden" accept="image/png,image/jpeg" onChange={upload} />
            Déposer un logo (PNG ou JPEG)…
          </label>
          {logo && <Bouton variante="danger-discret" onClick={removeLogo}>Supprimer le logo…</Bouton>}
        </div>
      </CarteParametre>

      <CarteParametre titre="Aperçu" aide="Exemplaire factice, non signé, avec le modèle enregistré.">
        {apercu && <img className="k-apercu-pdf" src={apercu} alt="Aperçu de l'accusé" />}
        <div className="k-rangee">
          <Bouton onClick={() => downloadFile("/parametres/pdf/apercu?format=pdf", "apercu.pdf")}>Télécharger l'aperçu en PDF</Bouton>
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
      setMessage(horodatage.statut === "ok" ? "Essai réussi : l'autorité a répondu." : `Essai échoué : ${ligneHorodatage(horodatage).texte}`);
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setOccupe(false);
    }
  };
  if (!etat) return <Loading label="Chargement de l'état du scellement" />;
  const c = etat.certificat;
  const chaine = ligneChaine(etat.chaine);
  const horloge = ligneHorloge(etat.horloge);
  const horodatage = ligneHorodatage(etat.horodatage);
  return (
    <>
      <CarteParametre titre="Certificat de scellement">
        <ListeProprietes lignes={[
          ["Sujet", c.sujet],
          ["Émetteur", <>{c.emetteur} {c.auto_signe && <BadgeStatut>auto-signé</BadgeStatut>}</>],
          ["Chaîne de certification", chaine && <>{chaine.alerte && <BadgeStatut ton="danger">{chaine.etiquette}</BadgeStatut>} {chaine.texte}</>],
          ["Validité", `du ${c.valide_du} au ${c.valide_au} (${c.jours_restants} jours restants)`],
          ["Empreinte SHA-256", <span className="k-id k-coupe">{c.empreinte_sha256}</span>],
          ["Autorité de temps", etat.autorite_de_temps || "non configurée"],
          ["Horodatage RFC 3161", horodatage && <>{horodatage.alerte && <BadgeStatut ton="danger">{horodatage.etiquette}</BadgeStatut>} {horodatage.texte}</>],
          ["Horloge du serveur", horloge && <>{horloge.alerte && <BadgeStatut ton="danger">{horloge.etiquette}</BadgeStatut>} {horloge.texte}</>],
          ["Serveurs de temps interrogés", horloge && horloge.serveurs.length > 0 && horloge.serveurs.join(" ; ")],
        ]} />
        {etat.autorite_de_temps && (
          <div className="k-rangee">
            <Bouton onClick={essayer} disabled={occupe}>Tester l'autorité de temps</Bouton>
            <span className="muted">Horodate une empreinte aléatoire : aucun document n'est envoyé.</span>
          </div>
        )}
        <p role="status" className="muted">{message}</p>
      </CarteParametre>
      <CarteParametre titre="Réglages de déploiement">
        <ListeProprietes lignes={[
          ["Signature manuscrite obligatoire", etat.signature_manuscrite_obligatoire ? "oui" : "non (simple confirmation acceptée)"],
          ["Stockage des documents", `${etat.stockage} (voir la page Stockage)`],
          ["Import", `${etat.limites.import_mo} Mo, ${etat.limites.import_lignes} lignes`],
          ["Chartes", `${etat.limites.charte_mo} Mo, ${etat.limites.charte_pages} pages`],
        ]} />
        <p className="muted">
          Ces réglages ne se modifient pas depuis l'interface : ils touchent à la valeur probante des documents et se changent
          par le déploiement (fichier .env, voir SECURITY.md).
        </p>
      </CarteParametre>
    </>
  );
}

// Rappel a cocher dont la phrase porte une valeur (delai, frequence). Les <label htmlFor> ne contiennent que le texte :
// cliquer dessus coche la case, et le champ numerique garde son propre nom accessible (jamais dans l'etiquette).
function Rappel({ coche, onCoche, avant, champ = null, apres = null }) {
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
const CLES_RAPPELS = ["renouv", "renouv_jours", "depart", "depart_jours", "nonrestit", "nonrestit_sem", "besoins", "besoins_jours",
  "purge", "purge_sem", "revue", "heure"];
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

  if (!data || !f) return <Loading label="Chargement des réglages d'e-mail" />;
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const setN = (k) => (e) => setF({ ...f, [k]: Number(e.target.value) });
  const save = (cles) => (e) => {
    if (e) e.preventDefault();
    return run(async () => {
      const d = await api.put("/mail/config", fusionnerCles(data.config, f, cles));
      setData(d);
      setF((courant) => fusionnerCles(courant, d.config, cles));
      return d;
    }, "Réglages enregistrés.");
  };
  const modifieCarte = (cles) => cles.some((k) => f[k] !== data.config[k]);
  const piedCarte = (cles) => ({
    modifie: modifieCarte(cles),
    onEnregistrer: save(cles),
    onAnnuler: () => setF((courant) => fusionnerCles(courant, data.config, cles)),
  });
  const summary = (r) => {
    const x = r.resultat || {};
    const parts = Object.entries(x).map(([k, v]) => `${k === "rapport" ? "rapport" : "rappels"} : ${compter(v.envoyes, "message")}${v.erreurs.length ? `, ${compter(v.erreurs.length, "erreur")}` : ""}`);
    return parts.length ? "Exécution terminée - " + parts.join(" ; ") : "Rien à envoyer pour le moment.";
  };
  const envoyer = async (rappels) => {
    const ok = await confirm({
      title: rappels ? "Envoyer les rappels maintenant ?" : "Envoyer le rapport mensuel maintenant ?",
      message: "Les messages partent tout de suite, avec les réglages enregistrés.",
      confirmLabel: "Confirmer l'envoi",
    });
    if (!ok) return;
    await run(() => api.post("/mail/executer", { rappels, rapport: !rappels }), summary);
    load();
  };

  const colonnesApercu = [
    { cle: "destinataire", titre: "Destinataire" },
    ...[["renouv", "Renouvellements"], ["depart", "Départs"], ["nonrestit", "Non restitué"], ["besoins", "Besoins"], ["purge", "Purge RGPD"], ["revue", "Revue des accès"]]
      .map(([cle, titre]) => ({ cle, titre, classe: "k-nombre", rendu: (d) => d.elements[cle] || 0 })),
  ];

  return (
    <>
      <CarteParametre titre="Serveur de messagerie (SMTP)"
        aide="Kikan n'embarque aucun serveur de messagerie : indiquez celui de votre entreprise. Un serveur interne sans authentification ni chiffrement est possible (sécurité « aucune ») ; préférez STARTTLS ou SSL dès qu'il les propose."
        {...piedCarte(CLES_SMTP)}>
        <div className="k-grille-form">
          <Champ libelle="Serveur" value={f.hote} onChange={set("hote")} placeholder="smtp.entreprise.local" />
          <Champ libelle="Port" type="number" min="1" max="65535" value={f.port} onChange={setN("port")} />
          <Champ libelle="Sécurité" element="select" value={f.securite} onChange={set("securite")}>
            <option value="aucune">Aucune (réseau interne)</option>
            <option value="starttls">STARTTLS</option>
            <option value="ssl">SSL / TLS</option>
          </Champ>
          <Champ libelle="Identifiant (si le serveur en exige un)" value={f.utilisateur} onChange={set("utilisateur")} autoComplete="off" />
          <Champ libelle="Adresse d'expédition" value={f.expediteur} onChange={set("expediteur")} placeholder="kikan@entreprise.local" />
          <Champ libelle="Adresse de liste (en plus des comptes, reçoit tout)" value={f.liste} onChange={set("liste")} placeholder="informatique@entreprise.local" />
          <label className="k-case k-pleine"><input type="checkbox" checked={f.verifier_cert} onChange={set("verifier_cert")} />
            <span>Vérifier le certificat du serveur (STARTTLS et SSL)</span></label>
        </div>
        <div className="k-secret">
          <span>Mot de passe SMTP :</span>
          {data.mot_de_passe_defini ? <BadgeStatut ton="ok">défini</BadgeStatut> : <BadgeStatut>non défini</BadgeStatut>}
          <span className="muted">variable <code>KIKAN_SMTP_PASSWORD</code> du fichier .env, jamais stocké en base ni affiché.</span>
        </div>
        {!data.lien_defini && <p className="muted">La variable KIKAN_PUBLIC_URL n'est pas définie : les e-mails n'auront pas de lien vers Kikan.</p>}
      </CarteParametre>

      <CarteParametre titre="Rappels automatiques"
        aide="Un récapitulatif par personne et par jour, à l'heure choisie. L'informatique et l'adresse de liste reçoivent tout ; une RH ne reçoit que les salariés de son périmètre. Un rappel déjà envoyé n'est renvoyé qu'à l'échéance de relance."
        {...piedCarte(CLES_RAPPELS)}>
        <ul className="k-liste-cases">
          <Rappel coche={f.renouv} onCoche={set("renouv")}
            avant="Renouvellements : matériel dont l'échéance tombe dans les "
            champ={<NombreCourt libelle="Renouvellements : délai en jours" min="1" max="730" value={f.renouv_jours} onChange={setN("renouv_jours")} />}
            apres=" jours (informatique, relance tous les 30 jours)" />
          <Rappel coche={f.depart} onCoche={set("depart")}
            avant="Départs à venir : sortie dans les "
            champ={<NombreCourt libelle="Départs à venir : délai en jours" min="1" max="90" value={f.depart_jours} onChange={setN("depart_jours")} />}
            apres=" jours avec du matériel encore détenu (relance chaque semaine)" />
          <Rappel coche={f.nonrestit} onCoche={set("nonrestit")}
            avant="Matériel non restitué après la date de sortie, relance toutes les "
            champ={<NombreCourt libelle="Matériel non restitué : relance en semaines" min="1" max="12" value={f.nonrestit_sem} onChange={setN("nonrestit_sem")} />}
            apres={` ${pluriel(f.nonrestit_sem, "semaine")}`} />
          <Rappel coche={f.besoins} onCoche={set("besoins")}
            avant="Besoins de matériel non traités pour des arrivées dans les "
            champ={<NombreCourt libelle="Besoins non traités : délai en jours" min="1" max="90" value={f.besoins_jours} onChange={setN("besoins_jours")} />}
            apres=" jours (informatique, relance chaque semaine)" />
          <Rappel coche={f.purge} onCoche={set("purge")}
            avant="Purge RGPD en retard ou non terminée (informatique), relance toutes les "
            champ={<NombreCourt libelle="Purge RGPD : relance en semaines" min="1" max="12" value={f.purge_sem} onChange={setN("purge_sem")} />}
            apres={` ${pluriel(f.purge_sem, "semaine")}`} />
          <Rappel coche={f.revue} onCoche={set("revue")}
            avant="Revue des droits d'accès : revue périodique à lancer (7 jours avant l'échéance, puis en retard), échéance de la revue en cours, retraits à confirmer, allongement de la période (informatique, relance chaque semaine ; période réglée dans la section Revue des accès)" />
        </ul>
        <p className="k-rangee k-espace-haut">
          <label className="k-libelle" htmlFor="heure-envoi">Heure d'envoi :</label>
          <NombreCourt id="heure-envoi" min="0" max="23" value={f.heure} onChange={setN("heure")} /> h (heure de l'organisation : fuseau KIKAN_TIMEZONE, Europe/Paris par défaut)
        </p>
      </CarteParametre>

      <CarteParametre titre="Rapport mensuel"
        aide="Un récapitulatif du parc, des remises et restitutions du mois, du matériel non restitué et des renouvellements, envoyé à l'informatique et à l'adresse de liste, avec un lien vers les rapports de Kikan."
        {...piedCarte(CLES_RAPPORT)}>
        <ul className="k-liste-cases">
          <Rappel coche={f.rapport} onCoche={set("rapport")}
            avant="Envoyer le rapport chaque mois, à partir du jour "
            champ={<NombreCourt libelle="Rapport mensuel : jour d'envoi" min="1" max="28" value={f.rapport_jour} onChange={setN("rapport_jour")} />} />
        </ul>
        <Champ className="k-champ-moyen k-espace-haut" libelle="Pièce jointe" element="select" value={f.rapport_pj} onChange={set("rapport_pj")}>
          <option value="aucune">Aucune (lien seulement, recommandé)</option>
          <option value="xlsx">Excel (détentions par salarié)</option>
          <option value="pdf">PDF (détentions par salarié)</option>
        </Champ>
      </CarteParametre>

      <CarteParametre titre="Envoi" {...piedCarte(CLES_ENVOI)}>
        <label className="k-case"><input type="checkbox" checked={f.actif} onChange={set("actif")} />
          <strong>Activer l'envoi d'e-mails</strong></label>
        <div className="k-rangee k-espace-haut">
          <Bouton onClick={() => run(() => api.post("/mail/test", {}), (r) => `Message de test envoyé à ${r.destinataire}.`)}>Envoyer un e-mail de test</Bouton>
          <Bouton onClick={async () => { const r = await run(() => api.get("/mail/apercu")); if (r) setApercu(r); }}>Voir ce qui serait envoyé</Bouton>
          <Bouton onClick={() => envoyer(true)}>Envoyer les rappels maintenant…</Bouton>
          <Bouton onClick={() => envoyer(false)}>Envoyer le rapport maintenant…</Bouton>
        </div>
        <p className="muted">
          Le test est envoyé à l'e-mail de votre compte (page Comptes), à défaut à l'adresse de liste. Enregistrez avant de tester.
          {" "}Dernière exécution : {data.derniere_execution ? data.derniere_execution.replace("T", " ") : "jamais"}
          {data.dernier_resultat ? ` (${data.dernier_resultat})` : ""}.
        </p>
        {data.derniere_erreur && <p className="k-encadre danger">Dernière erreur : {data.derniere_erreur}</p>}
      </CarteParametre>

      {apercu && (
        <CarteParametre titre="Aperçu des envois">
          <Tableau legende="Rappels à envoyer par destinataire" colonnes={colonnesApercu} lignes={apercu.rappels} cleLigne={(d) => d.destinataire}
                   empilable vide="Aucun rappel à envoyer pour le moment." />
          <p className="muted">Rapport mensuel : {apercu.rapport.length ? apercu.rapport.join(", ") : "aucun destinataire (renseignez l'e-mail d'un compte informatique ou l'adresse de liste)"}.</p>
        </CarteParametre>
      )}
    </>
  );
}

function TicketsSettings({ setErr, setMsg }) {
  const [cfg, setCfg] = useState({
    cloture_auto_jours: 7,
    delais_cibles_heures: { critique: 4, haute: 24, moyenne: 72, faible: 120 },
    pj_taille_max_mio: 5,
    pj_plafond_global_mio: 2048,
    campagne_fenetre_heures: 48,
    campagne_seuil: 5,
  });
  const [natures, setNatures] = useState([]);
  const [ref, setRef] = useState(null);   // reglages du dernier enregistrement
  const [nouvelle, setNouvelle] = useState({ code: "", libelle: "", signale_securite: false, ordre: 90 });

  const corps = () => ({
    cloture_auto_jours: Number(cfg.cloture_auto_jours),
    delais_cibles_heures: Object.fromEntries(
      Object.entries(cfg.delais_cibles_heures).map(([k, v]) => [k, Number(v)])
    ),
    pj_taille_max_mio: Number(cfg.pj_taille_max_mio ?? 5),
    pj_plafond_global_mio: Number(cfg.pj_plafond_global_mio ?? 2048),
    campagne_fenetre_heures: Number(cfg.campagne_fenetre_heures ?? 48),
    campagne_seuil: Number(cfg.campagne_seuil ?? 5),
  });

  const load = async () => {
    const [p, n] = await Promise.all([api.get("/parametres/tickets"), api.get("/tickets/natures?inclure_inactives=true")]);
    setCfg(p);
    setRef(empreinte(p));
    setNatures(n || []);
  };
  useEffect(() => { load().catch((e) => setErr(errorText(e))); }, []);

  const saveCfg = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      const r = await api.put("/parametres/tickets", corps());
      setCfg(r);
      setRef(empreinte(r));
      setMsg("Paramètres tickets enregistrés.");
    } catch (e2) { setErr(errorText(e2)); }
  };

  const toggleNature = async (n, patch) => {
    setErr(null); setMsg(null);
    try {
      await api.put(`/tickets/natures/${n.id}`, patch);
      await load();
      setMsg("Nature mise à jour.");
    } catch (e2) { setErr(errorText(e2)); }
  };

  const addNature = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    try {
      await api.post("/tickets/natures", { ...nouvelle, ordre: Number(nouvelle.ordre) });
      setNouvelle({ code: "", libelle: "", signale_securite: false, ordre: 90 });
      await load();
      setMsg("Nature ajoutée.");
    } catch (e2) { setErr(errorText(e2)); }
  };

  const colonnesNatures = [
    { cle: "code", titre: "Code", rendu: (n) => <span className="k-id">{n.code}</span> },
    { cle: "libelle", titre: "Libellé" },
    { cle: "securite", titre: "Auto-sécurité", rendu: (n) => (
      <input type="checkbox" className="k-coche" aria-label={`Auto-sécurité : ${n.libelle}`} checked={n.signale_securite}
             onChange={(e) => toggleNature(n, { signale_securite: e.target.checked })} />
    ) },
    { cle: "actif", titre: "Actif", rendu: (n) => (
      <input type="checkbox" className="k-coche" aria-label={`Actif : ${n.libelle}`} checked={n.actif} onChange={(e) => toggleNature(n, { actif: e.target.checked })} />
    ) },
  ];

  return (
    <>
      <CarteParametre titre="Clôture, délais cibles et regroupement des campagnes"
        aide="Les délais cibles sont en heures calendaires (indicatifs). La clôture automatique (0 = désactivée) ne s'applique jamais aux tickets de sécurité."
        modifie={estModifie(ref, corps())} onEnregistrer={saveCfg} onAnnuler={() => setCfg(JSON.parse(ref))}>
        <div className="k-grille-form">
          <Champ libelle="Clôture automatique après résolution (jours, 0 = désactivée)" type="number" min="0" max="90" value={cfg.cloture_auto_jours}
                 onChange={(e) => setCfg({ ...cfg, cloture_auto_jours: e.target.value })} />
          <Champ libelle="Taille max par pièce jointe (1 à 10 Mio)" type="number" min="1" max="10" value={cfg.pj_taille_max_mio ?? 5}
                 onChange={(e) => setCfg({ ...cfg, pj_taille_max_mio: e.target.value })} />
          <Champ libelle="Plafond global pièces jointes (Mio sur /archive)" type="number" min="10" max="51200" value={cfg.pj_plafond_global_mio ?? 2048}
                 onChange={(e) => setCfg({ ...cfg, pj_plafond_global_mio: e.target.value })} />
          <div />
          {["critique", "haute", "moyenne", "faible"].map((c) => (
            <Champ key={c} libelle={`Délai cible ${c} (heures)`} type="number" min="1" max="720" value={cfg.delais_cibles_heures[c] ?? ""}
                   onChange={(e) => setCfg({ ...cfg, delais_cibles_heures: { ...cfg.delais_cibles_heures, [c]: e.target.value } })} />
          ))}
          <Champ libelle="Regroupement des mails d'une même campagne" element="select" value={cfg.campagne_fenetre_heures ?? 48}
                 onChange={(e) => setCfg({ ...cfg, campagne_fenetre_heures: e.target.value })}
                 aide="Des mails de même objet, de même entité et de même domaine d'expéditeur, reçus par e-mail dans cette durée, finissent dans le premier ticket au lieu d'en créer un chacun. Les signalements de sécurité gardent leur propre ticket.">
            <option value="0">Désactivé</option>
            <option value="24">24 heures</option>
            <option value="48">48 heures (défaut)</option>
            <option value="72">72 heures</option>
          </Champ>
          <Champ libelle="Seuil de regroupement (tickets, 1 à 50)" type="number" min="1" max="50" required value={cfg.campagne_seuil ?? 5}
                 onChange={(e) => setCfg({ ...cfg, campagne_seuil: e.target.value })}
                 aide="Sous ce nombre de tickets identiques, chaque mail garde le sien (5 par défaut). À partir du seuil, les mails suivants sont regroupés dans le premier ticket de la campagne." />
        </div>
      </CarteParametre>

      <CarteParametre titre="Catalogue des natures de tickets">
        <Tableau legende="Natures de tickets" legendeMasquee colonnes={colonnesNatures} lignes={natures} empilable vide="Aucune nature." />
        <form className="k-grille-form k-espace-haut" onSubmit={addNature}>
          <Champ libelle="Nouveau code (snake_case)" value={nouvelle.code} onChange={(e) => setNouvelle({ ...nouvelle, code: e.target.value })} placeholder="ex: telephonie" required />
          <Champ libelle="Libellé" value={nouvelle.libelle} onChange={(e) => setNouvelle({ ...nouvelle, libelle: e.target.value })} placeholder="Téléphonie" required />
          <label className="k-case k-pleine">
            <input type="checkbox" checked={nouvelle.signale_securite} onChange={(e) => setNouvelle({ ...nouvelle, signale_securite: e.target.checked })} />
            <span>Coche le signalement de sécurité d'office</span>
          </label>
          <div className="k-rangee k-pleine"><Bouton type="submit">Ajouter la nature</Bouton></div>
        </form>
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
    case "pdf": return <PdfTemplate {...p} />;
    case "etat": return <Etat setErr={setErr} />;
    default: return null;
  }
}
