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
import { errorText, postForm } from "../api.js";
import { Feedback } from "./Notifications.jsx";
import BadgeStatut from "./charte/BadgeStatut.jsx";
import Bouton from "./charte/Bouton.jsx";
import Champ from "./charte/Champ.jsx";
import Tableau from "./charte/Tableau.jsx";
import { formaterDateHeure } from "../format.js";
import { t, tn } from "../i18n.js";
import {
  NOUVELLE_SOURCE, champsImport, choixDeLApercu, memoire, peutValider, texteChangement,
} from "../vmImport.js";

const DEPART = { source: "", nom: "", complet: true, confirmer: false, choix: {} };

// Import d'un export VMware ou d'un CSV au modèle Kikan : déposer, relire l'aperçu, valider. Rien n'est écrit avant la validation, et chaque changement
// de réglage redemande l'aperçu (la validation porte sur ce qui est affiché).
export default function ImportVm({ onImporte }) {
  const [fichier, setFichier] = useState(null);
  const [reglages, setReglages] = useState(DEPART);
  const [apercu, setApercu] = useState(null);
  const [occupe, setOccupe] = useState(false);
  const [err, setErr] = useState(null);

  const envoyer = (chemin, file, champs) => {
    const form = new FormData();
    Object.entries(champs).forEach(([nom, valeur]) => form.append(nom, valeur));
    form.append("file", file);
    return postForm(chemin, form);
  };

  // L'aperçu affiché reste à l'écran (on peut corriger), mais il ne peut plus être validé.
  const perimer = () => setApercu((vu) => vu && { ...vu, empreinte: null });

  const demanderApercu = async (file, voulus) => {
    setReglages(voulus); setErr(null);
    // Sans nom, le serveur préselectionnerait une source existante : on attend le nom avant de redemander l'aperçu.
    if (voulus.source === NOUVELLE_SOURCE && !voulus.nom.trim()) { perimer(); return; }
    setOccupe(true);
    try {
      const vu = await envoyer("/vm/import/apercu", file, champsImport(voulus));
      setApercu(vu);
      setReglages({ ...voulus, source: choixDeLApercu(vu), nom: voulus.nom || vu.source.nom || "" });
    } catch (ex) { setErr(errorText(ex)); perimer(); } finally { setOccupe(false); }
  };

  const choisirFichier = (file) => {
    setFichier(file); setApercu(null); setReglages(DEPART); setErr(null);
    if (file) demanderApercu(file, DEPART);
  };
  const changer = (modification) => demanderApercu(fichier, { ...reglages, confirmer: false, ...modification });
  const changerSource = (source) => {
    demanderApercu(fichier, { ...reglages, source, nom: "", choix: {}, confirmer: false });
  };

  const valider = async () => {
    setErr(null); setOccupe(true);
    try {
      const fait = await envoyer("/vm/import", fichier, champsImport(reglages, apercu.empreinte));
      onImporte(fait);
    } catch (ex) {
      const message = errorText(ex);
      await demanderApercu(fichier, { ...reglages, confirmer: false });
      setErr(message);
    } finally { setOccupe(false); }
  };

  const c = apercu?.compte;
  const sources = apercu?.sources || [];

  return (
    <div>
      <Feedback err={err} />
      <section className="card" aria-labelledby="titre-import-vm">
        <h2 id="titre-import-vm">{t("materiel.vm.import.titre")}</h2>
        <p className="k-aide">{t("materiel.vm.import.aide")}</p>
        <div className="k-rangee">
          <label className={`k-btn k-btn-principal k-depot${occupe ? " k-depot-occupe" : ""}`}>
            <input type="file" className="visually-hidden" disabled={occupe}
                   accept=".xlsx,.csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,text/csv"
                   aria-label={t("materiel.vm.import.fichier_aria")}
                   onChange={(e) => { choisirFichier(e.target.files[0] || null); e.target.value = ""; }} />
            {t("materiel.vm.import.choisir")}
          </label>
          <a href="/modele-machines-virtuelles.csv" download>{t("materiel.vm.import.modele_csv")}</a>
          {fichier && <span className="k-coupe">{fichier.name}</span>}
        </div>
        {occupe && <p className="muted" role="status">{t("materiel.vm.import.en_cours")}</p>}
      </section>

      {apercu && (
        <section className="card" aria-labelledby="titre-apercu-vm">
          <h2 id="titre-apercu-vm">{t("materiel.vm.import.apercu_titre")}</h2>
          {apercu.source.reconnue
            ? <p>{t("materiel.vm.import.reconnue", { nom: apercu.source.nom })}</p>
            : (
              <div className="k-rangee">
                <Champ libelle={t("materiel.vm.col_source")} element="select" value={reglages.source} disabled={occupe}
                       onChange={(e) => changerSource(e.target.value)}>
                  <option value={NOUVELLE_SOURCE}>{t("materiel.vm.import.nouvelle_source")}</option>
                  {sources.map((s) => <option key={s.id} value={String(s.id)}>{s.nom}</option>)}
                </Champ>
                {reglages.source === NOUVELLE_SOURCE && (
                  <Champ libelle={t("materiel.vm.import.nom_source")} maxLength={120} value={reglages.nom}
                         aide={t("materiel.vm.import.nom_source_aide")}
                         onChange={(e) => setReglages({ ...reglages, nom: e.target.value })}
                         onBlur={() => { if (!apercu.empreinte && reglages.nom.trim()) changer({}); }} />
                )}
              </div>
            )}
          <label className="k-case">
            <input type="checkbox" checked={reglages.complet} disabled={occupe}
                   onChange={(e) => changer({ complet: e.target.checked })} />
            <span>{t("materiel.vm.import.complet")}</span>
          </label>

          <div className="k-badges k-espace-haut" role="status">
            <BadgeStatut ton="ok">{tn("materiel.vm.import.n_nouvelles", c.nouvelles)}</BadgeStatut>
            <BadgeStatut ton="info">{tn("materiel.vm.import.n_modifiees", c.modifiees)}</BadgeStatut>
            <BadgeStatut ton={c.disparues ? "attention" : "neutre"}>{tn("materiel.vm.import.n_disparues", c.disparues)}</BadgeStatut>
            <BadgeStatut ton="neutre">{tn("materiel.vm.import.n_inchangees", c.inchangees)}</BadgeStatut>
            {c.reapparues > 0 && <BadgeStatut ton="ok">{tn("materiel.vm.import.n_reapparues", c.reapparues)}</BadgeStatut>}
            {c.etat_hote > 0 && <BadgeStatut ton="neutre">{tn("materiel.vm.import.n_etat_hote", c.etat_hote)}</BadgeStatut>}
            {c.refusees > 0 && <BadgeStatut ton="danger">{tn("materiel.vm.import.n_refusees", c.refusees)}</BadgeStatut>}
            {c.modeles_ignores > 0 && <BadgeStatut ton="neutre">{tn("materiel.vm.import.n_modeles", c.modeles_ignores)}</BadgeStatut>}
          </div>

          {apercu.colonnes_absentes.length > 0 && (
            <p className="k-encadre attention k-espace-haut">
              {t("materiel.vm.import.colonnes_absentes", { noms: apercu.colonnes_absentes.join(", ") })}
            </p>
          )}

          {apercu.avertissements_materiel.length > 0 && (
            <p className="k-encadre attention k-espace-haut">
              {t("materiel.vm.import.memes_noms_materiel", { noms: apercu.avertissements_materiel.join(", ") })}
            </p>
          )}

          {apercu.doublons.length > 0 && (
            <>
              <h3>{t("materiel.vm.import.doublons_titre")}</h3>
              <p className="k-aide">{t("materiel.vm.import.doublons_aide")}</p>
              <Tableau legende={t("materiel.vm.import.doublons_titre")} legendeMasquee lignes={apercu.doublons} cleLigne={(d) => d.cle} empilable colonnes={[
                { cle: "nom", titre: t("materiel.vm.col_nom") },
                { cle: "ligne", titre: t("materiel.vm.import.col_ligne"), classe: "k-nombre" },
                { cle: "choix", titre: t("materiel.vm.import.col_decision"), rendu: (d) => (
                  <select aria-label={t("materiel.vm.import.decision_aria", { nom: d.nom })} value={reglages.choix[d.cle] || ""}
                          disabled={occupe} onChange={(e) => changer({ choix: { ...reglages.choix, [d.cle]: e.target.value } })}>
                    <option value="">{t("materiel.vm.import.a_decider")}</option>
                    {d.candidates.map((vm) => (
                      <option key={vm.vm_id} value={`meme:${vm.vm_id}`}>
                        {t("materiel.vm.import.meme_vm", { systeme: vm.systeme || "-", date: formaterDateHeure(vm.vue_le) })}
                      </option>
                    ))}
                    <option value="nouvelle">{t("materiel.vm.import.choix_nouvelle")}</option>
                    <option value="ignorer">{t("materiel.vm.import.choix_ignorer")}</option>
                  </select>
                ) },
              ]} />
            </>
          )}

          <Detail titre={t("materiel.vm.import.detail_nouvelles")} lignes={apercu.nouvelles} total={c.nouvelles} cle={(x) => x.nom} colonnes={[
            { cle: "nom", titre: t("materiel.vm.col_nom") },
            { cle: "systeme", titre: t("materiel.vm.col_systeme"), rendu: (x) => x.systeme || "-" },
            { cle: "vcpu", titre: t("materiel.vm.col_vcpu"), rendu: (x) => x.vcpu ?? "-" },
            { cle: "ram_mo", titre: t("materiel.vm.col_ram"), rendu: (x) => memoire(x.ram_mo) },
          ]} />
          <Detail titre={t("materiel.vm.import.detail_modifiees")} lignes={apercu.modifiees} total={c.modifiees} cle={(x) => x.vm_id} colonnes={[
            { cle: "nom", titre: t("materiel.vm.col_nom") },
            { cle: "changements", titre: t("materiel.vm.import.col_changements"), rendu: (x) => x.changements.map(texteChangement).join(" ; ") },
          ]} />
          <Detail titre={t("materiel.vm.import.detail_disparues")} lignes={apercu.disparues} total={c.disparues} cle={(x) => x.vm_id} colonnes={[
            { cle: "nom", titre: t("materiel.vm.col_nom") },
          ]} />
          <Detail titre={t("materiel.vm.import.detail_refusees")} lignes={apercu.refusees} total={c.refusees} cle={(x) => x.ligne} colonnes={[
            { cle: "ligne", titre: t("materiel.vm.import.col_ligne"), classe: "k-nombre" },
            { cle: "motif", titre: t("materiel.vm.import.col_motif"), rendu: (x) => t(`materiel.vm.import.motif_${x.motif}`) },
          ]} />

          {apercu.confirmation_requise && (
            <label className="k-case k-encadre attention k-espace-haut">
              <input type="checkbox" checked={reglages.confirmer}
                     onChange={(e) => setReglages({ ...reglages, confirmer: e.target.checked })} />
              <span>{tn("materiel.vm.import.confirmer_disparitions", c.disparues)}</span>
            </label>
          )}
          <div className="k-rangee k-espace-haut">
            <Bouton variante="principal" onClick={valider}
                    disabled={occupe || !apercu.empreinte || !peutValider(apercu, reglages)}>
              {t("materiel.vm.import.valider")}
            </Bouton>
            <Bouton onClick={() => choisirFichier(null)}>{t("materiel.vm.import.abandonner")}</Bouton>
          </div>
        </section>
      )}
    </div>
  );
}

function Detail({ titre, lignes, total, cle, colonnes }) {
  if (!lignes.length) return null;
  return (
    <details className="k-details">
      <summary>{`${titre} (${total})`}</summary>
      <Tableau legende={titre} legendeMasquee lignes={lignes} cleLigne={cle} colonnes={colonnes} empilable />
      {total > lignes.length && <p className="k-aide">{t("materiel.vm.import.tronque", { affichees: lignes.length, total })}</p>}
    </details>
  );
}
