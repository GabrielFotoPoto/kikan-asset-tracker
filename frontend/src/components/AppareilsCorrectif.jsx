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

import { useCallback, useEffect, useRef, useState } from "react";
import {
  FILE, SOLDES, actionsRapides, laissesDeCote, retirable, lignesColees, materielsFiltres, nomAppareil, nombreCorriges, resultatsPossibles,
} from "../appareils.js";
import { api, errorText } from "../api.js";
import { formaterDate } from "../format.js";
import { t, tn } from "../i18n.js";
import { useConfirm } from "./ConfirmDialog.jsx";
import { Feedback } from "./Notifications.jsx";
import BadgeStatut from "./charte/BadgeStatut.jsx";
import Bouton from "./charte/Bouton.jsx";
import Champ from "./charte/Champ.jsx";
import Tableau from "./charte/Tableau.jsx";
import ResultatAppareil from "./ResultatAppareil.jsx";

const TONS = {
  a_faire: "neutre", en_echec: "danger", regression: "danger", relance: "info", a_la_main: "attention", corrige: "ok",
  exception: "attention",
};
const ETAT_RAPIDE = { corrige: "corrige", echec: "en_echec", prendre: "a_la_main" };
const CRITERES = ["type", "marque", "modele"];
const SANS_FILTRE = { type: "", marque: "", modele: "" };

function Case({ libelle, coche, onChange }) {
  return (
    <label className="k-rangee">
      <input type="checkbox" className="k-coche" checked={coche} onChange={(e) => onChange(e.target.checked)} />
      {libelle}
    </label>
  );
}

function Ajout({ appareils, envoi, onAjouter }) {
  const [materiels, setMateriels] = useState(null);
  const [filtre, setFiltre] = useState(SANS_FILTRE);
  const [identifiants, setIdentifiants] = useState("");
  const [libelle, setLibelle] = useState("");
  const [pilote, setPilote] = useState(false);
  const [erreur, setErreur] = useState(null);
  const charger = async (e) => {
    if (!e.currentTarget.open || materiels) return;
    try { setMateriels(await api.get("/assets")); } catch (ex) { setErreur(errorText(ex)); }
  };
  const choisis = materielsFiltres(materiels || [], filtre, appareils);
  const valeurs = (champ) => [...new Set((materiels || []).map((m) => m[champ]).filter(Boolean))].sort();
  const coller = async (e) => {
    e.preventDefault();
    if (await onAjouter({ identifiants: identifiants || null, libelle: libelle || null, pilote })) {
      setIdentifiants("");
      setLibelle("");
    }
  };

  return (
    <details onToggle={charger}>
      <summary>{t("tickets.appareils.ajouter_titre")}</summary>
      <div className="k-pile">
        <Feedback err={erreur} />
        <div className="k-rangee">
          {CRITERES.map((champ) => (
            <Champ key={champ} element="select" libelle={t(`tickets.appareils.${champ}`)} value={filtre[champ]}
                   onChange={(e) => setFiltre((f) => ({ ...f, [champ]: e.target.value }))}>
              <option value="">{t("tickets.appareils.tous")}</option>
              {valeurs(champ).map((v) => <option key={v} value={v}>{v}</option>)}
            </Champ>
          ))}
          <Bouton disabled={envoi || !choisis.length} onClick={() => onAjouter({ asset_ids: choisis.map((m) => m.id), pilote })}>
            {tn("tickets.appareils.ajouter_materiels", choisis.length)}
          </Bouton>
        </div>
        <form className="k-pile" onSubmit={coller}>
          <Champ element="textarea" rows={3} libelle={t("tickets.appareils.coller")} aide={t("tickets.appareils.coller_aide")}
                 spellCheck={false} value={identifiants} onChange={(e) => setIdentifiants(e.target.value)} />
          <Champ libelle={t("tickets.appareils.libre")} aide={t("tickets.appareils.libre_aide")} maxLength={200}
                 value={libelle} onChange={(e) => setLibelle(e.target.value)} />
          <Case libelle={t("tickets.appareils.au_pilote")} coche={pilote} onChange={setPilote} />
          <div className="k-rangee fin">
            <Bouton type="submit" disabled={envoi || (!identifiants.trim() && !libelle.trim())}>{t("tickets.appareils.ajouter")}</Bouton>
          </div>
        </form>
      </div>
    </details>
  );
}

function Deploiement({ appareils, coches, outilPrecedent, dateMin, dateMax, envoi, onValider, onAbandonner }) {
  const confirmer = useConfirm();
  const [outil, setOutil] = useState(outilPrecedent || "");
  const [date, setDate] = useState(dateMax);
  const [colles, setColles] = useState("");
  const { ids, inconnus } = lignesColees(appareils, colles);
  const echecs = new Set([...coches, ...ids]);
  const corriges = nombreCorriges(appareils, echecs);
  const valider = async (e) => {
    e.preventDefault();
    const accord = await confirmer({
      title: t("tickets.appareils.deploiement_confirmer_titre"),
      message: t("tickets.appareils.deploiement_annonce", { echecs: echecs.size, corriges, date: formaterDate(date), outil }),
      confirmLabel: t("tickets.appareils.deploiement_valider"),
    });
    if (!accord) return;
    await onValider({ echecs: [...coches], echecs_identifiants: colles || null, date_deploiement: date, outil,
                      corriges_attendus: corriges });
  };

  return (
    <form className="k-pile k-encadre attention" onSubmit={valider} aria-labelledby="titre-deploiement">
      <h3 id="titre-deploiement">{t("tickets.appareils.deploiement_titre")}</h3>
      <p>{t("tickets.appareils.deploiement_aide")}</p>
      <div className="k-rangee">
        <Champ libelle={t("tickets.appareils.outil")} required maxLength={100} value={outil} onChange={(e) => setOutil(e.target.value)} />
        <Champ libelle={t("tickets.appareils.date")} type="date" required min={dateMin} max={dateMax} value={date}
               onChange={(e) => setDate(e.target.value)} />
      </div>
      <Champ element="textarea" rows={3} libelle={t("tickets.appareils.echecs_colles")} spellCheck={false} value={colles}
             onChange={(e) => setColles(e.target.value)}
             erreur={inconnus.length ? t("tickets.appareils.inconnus", { liste: inconnus.slice(0, 20).join(", ") }) : null} />
      <p role="status">{t("tickets.appareils.deploiement_compte", { echecs: echecs.size, corriges })}</p>
      <div className="k-rangee fin">
        <Bouton disabled={envoi} onClick={onAbandonner}>{t("tickets.appareils.abandonner")}</Bouton>
        <Bouton variante="principal" type="submit" disabled={envoi || inconnus.length > 0}>{t("tickets.appareils.deploiement_valider")}</Bouton>
      </div>
    </form>
  );
}

// Liste des appareils d'un ticket de correctif (informatique) : pilote, resultats, deploiement general.
export default function AppareilsCorrectif({ ticketId, clos, reloadKey = 0 }) {
  const base = `/tickets/${ticketId}/correctif`;
  const confirmer = useConfirm();
  const [liste, setListe] = useState(null);
  const [erreur, setErreur] = useState(null);
  const [message, setMessage] = useState(null);
  const [deploiement, setDeploiement] = useState(false);
  const [coches, setCoches] = useState(() => new Set());
  const [traite, setTraite] = useState(null); // numero de la ligne dont on saisit le resultat
  const [fileSeule, setFileSeule] = useState(false);

  const [envoi, setEnvoi] = useState(false);
  const enCours = useRef(false); // bloque un second clic arrive avant que les boutons soient rendus inactifs

  const charger = useCallback(async () => {
    try { setListe(await api.get(`${base}/appareils`)); } catch (ex) { setErreur(errorText(ex)); }
  }, [base]);
  useEffect(() => { charger(); }, [charger, reloadKey]);

  const agir = async (appel, texte) => {
    if (enCours.current) return false;
    enCours.current = true;
    setEnvoi(true);
    setErreur(null); setMessage(null);
    try {
      const reponse = await appel();
      setMessage(texte(reponse));
      await charger();
      return true;
    } catch (ex) {
      setErreur(errorText(ex));
      await charger(); // la liste a pu changer (409) : on montre l'etat du serveur
      return false;
    } finally {
      enCours.current = false;
      setEnvoi(false);
    }
  };

  const fermerDeploiement = () => { setDeploiement(false); setCoches(new Set()); };
  const ajouter = (demande) => agir(() => api.post(`${base}/appareils`, demande),
    (r) => t("tickets.appareils.msg_ajoutes", { ajoutes: r.ajoutes, presents: r.deja_presents }));
  const noter = (a, champs) => agir(() => api.put(`${base}/appareils/${a.id}`, champs), () => t("tickets.appareils.msg_note"));
  const retirer = async (a) => {
    const accord = await confirmer({
      title: t("tickets.appareils.retirer_titre"), message: t("tickets.appareils.retirer_message", { nom: nom(a) }),
      confirmLabel: t("tickets.appareils.retirer"), danger: true,
    });
    if (accord) await agir(() => api.del(`${base}/appareils/${a.id}`), () => t("tickets.appareils.msg_retire"));
  };
  const messageDeploiement = (r) => {
    const fait = t("tickets.appareils.msg_deploiement", { echecs: r.en_echec, corriges: r.corriges });
    const { total, raisons } = laissesDeCote(r.laisses);
    if (!total) return fait;
    const detail = raisons.map(([raison, nombre]) => t(`tickets.appareils.laisse.${raison}`, { nombre })).join(", ");
    return `${fait} ${t("tickets.appareils.msg_laisses", { total, detail })}`;
  };
  const deployer = async (demande) => {
    const fait = await agir(() => api.post(`${base}/deploiement`, demande),
      messageDeploiement);
    if (fait) fermerDeploiement();
  };

  const resultat = async (a, demande) => {
    if (await noter(a, demande)) setTraite(null);
  };

  const nom = (a) => nomAppareil(a) || t("tickets.appareils.supprime");
  const appareils = liste?.appareils || [];
  const affiches = fileSeule ? appareils.filter((a) => FILE.includes(a.etat)) : appareils;
  const enCoursDeSaisie = appareils.find((a) => a.id === traite);
  const action = (a, cle, onClick, variante = "secondaire") => (
    <Bouton key={cle} petit variante={variante} disabled={envoi} onClick={onClick} aria-label={t(`tickets.appareils.${cle}_nom`, { nom: nom(a) })}>
      {t(`tickets.appareils.${cle}`)}
    </Bouton>
  );
  const colonnes = [
    { cle: "nom", titre: t("tickets.appareils.appareil"), rendu: (a) => (
      <>
        <strong>{nom(a)}</strong>{" "}
        {a.pilote && <BadgeStatut ton="info">{t("tickets.appareils.pilote")}</BadgeStatut>}
        {a.materiel && <div className="k-aide">{[a.materiel.type, a.materiel.marque, a.materiel.modele].filter(Boolean).join(" - ")}</div>}
      </>
    ) },
    { cle: "etat", titre: t("tickets.appareils.etat"), rendu: (a) => (
      <>
        <BadgeStatut ton={TONS[a.etat]}>{t(`tickets.appareils.etat.${a.etat}`)}</BadgeStatut>
        {a.cause && <div className="k-aide">{t(`tickets.appareils.cause.${a.cause}`)}</div>}
        {a.antecedent && !a.cause && <div className="k-aide">{t(`tickets.appareils.antecedent.${a.antecedent}`)}</div>}
        {a.relance_le && <div className="k-aide">{t("tickets.appareils.relance_le", { date: formaterDate(a.relance_le) })}</div>}
      </>
    ) },
    { cle: "resultat", titre: t("tickets.appareils.resultat"), rendu: (a) => (
      a.resultat_le ? (
        <>
          {formaterDate(a.resultat_le)}
          {a.technicien && <div className="k-aide">{a.technicien}</div>}
          {a.action && <div className="k-aide">{a.action}</div>}
          {a.motif && <div className="k-aide">{a.motif}</div>}
          {a.date_revue && <div className="k-aide">{t("tickets.appareils.revoir_le", { date: formaterDate(a.date_revue) })}</div>}
        </>
      ) : "-"
    ) },
    ...(clos || deploiement ? [] : [{ cle: "actions", titre: t("tickets.appareils.actions"), rendu: (a) => (
      <div className="k-rangee">
        {actionsRapides(a).map((r) => action(a, r, () => noter(a, { etat: ETAT_RAPIDE[r] })))}
        {resultatsPossibles(a, "").length > 0 && action(a, "noter", () => { setMessage(null); setTraite(a.id); })}
        {(SOLDES.includes(a.etat) || FILE.includes(a.etat)) && action(a, "remettre", () => noter(a, { etat: "a_faire" }))}
        {action(a, a.pilote ? "sortir_pilote" : "mettre_pilote", () => noter(a, { pilote: !a.pilote }), "discret")}
        {retirable(a) && action(a, "retirer", () => retirer(a), "danger-discret")}
      </div>
    ) }]),
  ];
  const selection = deploiement ? {
    choisis: coches,
    libelle: nom,
    basculer: (a) => setCoches((c) => { const n = new Set(c); if (!n.delete(a.id)) n.add(a.id); return n; }),
    cocherTout: (tout) => setCoches(new Set(tout ? appareils.map((a) => a.id) : [])),
  } : undefined;

  return (
    <section className="card k-pile" aria-labelledby="titre-appareils">
      <h2 id="titre-appareils">{t("tickets.appareils.titre")}</h2>
      <Feedback err={erreur} msg={message} />
      {liste && (
        <>
          <p>{t("tickets.appareils.avancement", { total: liste.total, corriges: liste.corriges, echecs: liste.en_echec, restants: liste.a_faire, pilotes: liste.pilotes })}</p>
          <p>{t("tickets.appareils.file", { traiter: liste.a_traiter, exceptions: liste.exceptions, exclus: liste.non_concernes,
                                            temps: liste.corriges_a_temps, total: liste.total })}</p>
          {liste.a_traiter > 0 && <Case libelle={t("tickets.appareils.file_seule")} coche={fileSeule} onChange={setFileSeule} />}
          <Tableau legende={t("tickets.appareils.titre")} legendeMasquee empilable colonnes={colonnes} lignes={affiches}
                   selection={selection} vide={t("tickets.appareils.vide")} />
          {!clos && !deploiement && enCoursDeSaisie && (
            <ResultatAppareil key={enCoursDeSaisie.id} appareil={enCoursDeSaisie} nom={nom(enCoursDeSaisie)} envoi={envoi}
                              dateMin={liste.deploiement_min} dateMax={liste.deploiement_max}
                              onValider={(demande) => resultat(enCoursDeSaisie, demande)} onAbandonner={() => setTraite(null)} />
          )}
          {!clos && !deploiement && appareils.length > 0 && (
            <div className="k-rangee fin">
              <Bouton onClick={() => { setMessage(null); setDeploiement(true); }}>{t("tickets.appareils.deploiement_titre")}</Bouton>
            </div>
          )}
          {!clos && deploiement && (
            <Deploiement appareils={appareils} coches={coches} outilPrecedent={liste.outil} dateMin={liste.deploiement_min} dateMax={liste.deploiement_max} envoi={envoi}
                         onValider={deployer}
                         onAbandonner={fermerDeploiement} />
          )}
          {!clos && !deploiement && <Ajout appareils={appareils} envoi={envoi} onAjouter={ajouter} />}
        </>
      )}
    </section>
  );
}
