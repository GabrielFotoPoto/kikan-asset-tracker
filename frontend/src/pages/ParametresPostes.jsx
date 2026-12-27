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
import { api, champErreur, errorText } from "../api.js";
import { useConfirm } from "../components/ConfirmDialog.jsx";
import { useFocusErreur } from "../components/State.jsx";
import { GroupeReglages } from "../components/Reglages.jsx";
import BadgeStatut from "../components/charte/BadgeStatut.jsx";
import Bouton from "../components/charte/Bouton.jsx";
import Champ from "../components/charte/Champ.jsx";
import Feuille from "../components/charte/Feuille.jsx";
import Tableau from "../components/charte/Tableau.jsx";
import { Donnee } from "../donnee.js";
import { t, tn } from "../i18n.js";
import DemandesPostes from "./DemandesPostes.jsx";
import ImportPostes from "./ImportPostes.jsx";
import {
  MAX_ALIAS, MAX_CODE, MAX_LIBELLE, codeValide, ecrireAlias, filtrerPostes, lireAlias, messageChangementCode, proposerCode,
} from "../postes.js";

const FORMULAIRE_VIDE = { libelle: "", code: "", codeSaisi: false, alias: "" };

// Parametrage > Postes (lot 0b-2) : liste fermee des postes, reservee au role informatique. On desactive, on ne supprime pas.
// Modifier un poste et changer son code se font dans une feuille (charte Clarte).
export default function ParametresPostes({ setErr, setMsg }) {
  const confirm = useConfirm();
  const [postes, setPostes] = useState(null);
  const [form, setForm] = useState(FORMULAIRE_VIDE);
  const [recherche, setRecherche] = useState("");
  const [avecDesactives, setAvecDesactives] = useState(false);
  const [edition, setEdition] = useState(null);         // { poste, libelle, alias }
  const [nouveauCode, setNouveauCode] = useState(null); // { poste, code }
  const [errFeuille, setErrFeuille] = useState(null);
  const [champErr, setChampErr] = useState(null);
  const [maxDemandes, setMaxDemandes] = useState(10);
  const [chargeReglages, setChargeReglages] = useState(false);
  useFocusErreur(errFeuille, champErr);

  const charger = () => api.get("/parametres/postes").then(setPostes).catch((e) => setErr(errorText(e)));
  const chargerReglages = () => api.get("/parametres/postes/reglages")
    .then((r) => { setMaxDemandes(r.max_demandes_en_attente ?? 10); setChargeReglages(true); })
    .catch((e) => setErr(errorText(e)));
  useEffect(() => { charger(); chargerReglages(); }, []);

  const enregistrerReglages = async (e) => {
    e.preventDefault();
    if (!chargeReglages) return;
    setErr(null); setMsg(null);
    try {
      const r = await api.put("/parametres/postes/reglages", { max_demandes_en_attente: Number(maxDemandes) });
      setMaxDemandes(r.max_demandes_en_attente);
      setMsg(t("parametrage.postes.msg_reglages_enregistres"));
    } catch (ex) { setErr(errorText(ex)); }
  };

  const code = form.codeSaisi ? form.code : proposerCode(form.libelle);

  const ajouter = async (e) => {
    e.preventDefault();
    setErr(null); setMsg(null);
    if (!codeValide(code)) { setErr(t("parametrage.postes.code_invalide")); return; }
    try {
      const p = await api.post("/parametres/postes", { libelle: form.libelle, code, alias: lireAlias(form.alias) });
      setForm(FORMULAIRE_VIDE);
      setMsg(t("parametrage.postes.msg_ajoute", { libelle: p.libelle, code: p.code }));
      charger();
    } catch (ex) { setErr(errorText(ex)); }
  };

  // Renvoie { texte, champ } en cas d'erreur, ou null si l'enregistrement a reussi.
  const enregistrer = async (p, patch) => {
    setErr(null); setMsg(null);
    try {
      const r = await api.put(`/parametres/postes/${p.id}`, { libelle: p.libelle, alias: p.alias, actif: p.actif, ...patch });
      if (patch.actif !== undefined) setMsg(t(r.actif ? "parametrage.postes.msg_reactive" : "parametrage.postes.msg_desactive", { libelle: r.libelle }));
      else setMsg(t("parametrage.postes.msg_modifie", { libelle: r.libelle }));
      charger();
      return null;
    } catch (ex) { return { texte: errorText(ex), champ: champErreur(ex) }; }
  };

  const basculerActif = async (p) => {
    const erreur = await enregistrer(p, { actif: !p.actif });
    if (erreur) setErr(erreur.texte);
  };

  const ouvrirEdition = (p) => { setErrFeuille(null); setNouveauCode(null); setEdition({ poste: p, libelle: p.libelle, alias: ecrireAlias(p.alias) }); };
  const ouvrirCode = (p) => { setErrFeuille(null); setEdition(null); setNouveauCode({ poste: p, code: p.code }); };

  const validerEdition = async (e) => {
    e.preventDefault();
    const erreur = await enregistrer(edition.poste, { libelle: edition.libelle, alias: lireAlias(edition.alias) });
    if (erreur) { setErrFeuille(erreur.texte); setChampErr(erreur.champ); } else setEdition(null);
  };

  const changerCode = async (e) => {
    e.preventDefault();
    const p = nouveauCode.poste;
    setErr(null); setMsg(null); setErrFeuille(null);
    const saisi = (nouveauCode.code || "").trim().toUpperCase();
    if (!codeValide(saisi)) { setErrFeuille(t("parametrage.postes.code_invalide")); setChampErr(null); return; }
    try {
      const apercu = await api.put(`/parametres/postes/${p.id}/code`, { code: saisi, apercu: true });
      const ok = await confirm({
        title: t("parametrage.postes.changer_code_titre", { libelle: p.libelle }),
        message: messageChangementCode(apercu),
        confirmLabel: t("parametrage.postes.changer_code_confirmer"),
        danger: true,
      });
      if (!ok) return;
      const r = await api.put(`/parametres/postes/${p.id}/code`, { code: saisi, salaries: apercu.salaries });
      setNouveauCode(null);
      setMsg(t("parametrage.postes.msg_code_change", {
        ancien: r.ancien,
        nouveau: r.nouveau,
        salaries: tn("parametrage.postes.nb_salaries", r.salaries),
      }));
      charger();
    } catch (ex) { setErrFeuille(errorText(ex)); setChampErr(champErreur(ex)); }
  };

  const visibles = filtrerPostes(postes, recherche, avecDesactives);
  const colonnes = [
    { cle: "code", titre: t("parametrage.postes.col_code"), rendu: (p) => <span className="k-id">{p.code}</span> },
    { cle: "libelle", titre: t("parametrage.postes.col_libelle"), rendu: (p) => <Donnee>{p.libelle}</Donnee> },
    { cle: "alias", titre: t("parametrage.postes.col_alias"), rendu: (p) => (p.alias?.length ? <Donnee>{ecrireAlias(p.alias)}</Donnee> : "-") },
    { cle: "actif", titre: t("parametrage.postes.col_etat"), rendu: (p) => <BadgeStatut ton={p.actif ? "ok" : "neutre"}>{p.actif ? t("parametrage.postes.etat_actif") : t("parametrage.postes.etat_desactive")}</BadgeStatut> },
    { cle: "salaries", titre: t("parametrage.postes.col_salaries"), classe: "k-nombre" },
    { cle: "actions", titre: t("parametrage.postes.col_actions"), classe: "k-actions", rendu: (p) => (
      <div className="k-rangee">
        <Bouton petit aria-label={t("parametrage.postes.modifier_aria", { code: p.code })} onClick={() => ouvrirEdition(p)}>{t("parametrage.postes.modifier_btn")}</Bouton>
        <Bouton petit aria-label={t("parametrage.postes.changer_code_aria", { code: p.code })} onClick={() => ouvrirCode(p)}>{t("parametrage.postes.changer_code_btn")}</Bouton>
        <Bouton petit aria-label={t(p.actif ? "parametrage.postes.desactiver_aria" : "parametrage.postes.reactiver_aria", { code: p.code })}
                onClick={() => basculerActif(p)}>{p.actif ? t("parametrage.postes.desactiver_btn") : t("parametrage.postes.reactiver_btn")}</Bouton>
      </div>
    ) },
  ];
  const erreurFeuille = errFeuille && <p className="k-msg-erreur" role="alert">{`! ${errFeuille}`}</p>;

  return (
    <>
      <GroupeReglages titre={t("parametrage.postes.titre")} aide={t("parametrage.postes.aide")}>
        <form className="k-ligne-ajout" onSubmit={ajouter}>
          <Champ libelle={t("parametrage.postes.champ_libelle")} value={form.libelle} maxLength={MAX_LIBELLE} required placeholder={t("parametrage.postes.placeholder_libelle")}
                 onChange={(e) => setForm({ ...form, libelle: e.target.value })} />
          <Champ libelle={t("parametrage.postes.champ_code")} value={code} maxLength={MAX_CODE} required
                 erreur={code && !codeValide(code) ? t("parametrage.postes.erreur_code_format") : undefined}
                 onChange={(e) => setForm({ ...form, code: e.target.value.toUpperCase(), codeSaisi: true })} />
          <Champ libelle={t("parametrage.postes.champ_alias")} value={form.alias} maxLength={(MAX_ALIAS + 2) * 20} placeholder={t("parametrage.postes.placeholder_alias")}
                 onChange={(e) => setForm({ ...form, alias: e.target.value })} />
          <Bouton type="submit" variante="principal">{t("commun.ajouter")}</Bouton>
        </form>
        <div className="k-filtres k-espace-haut">
          <Champ className="k-filtre-large" libelle={t("parametrage.postes.rechercher")} type="search" value={recherche} placeholder={t("parametrage.postes.placeholder_recherche")}
                 onChange={(e) => setRecherche(e.target.value)} />
          <label className="k-case k-filtre-case">
            <input type="checkbox" checked={avecDesactives} onChange={(e) => setAvecDesactives(e.target.checked)} />
            <span>{t("parametrage.postes.afficher_desactives")}</span>
          </label>
        </div>
        {postes && postes.length === 0 ? (
          <p className="muted">{t("parametrage.postes.aucun_parametre")}</p>
        ) : (
          <Tableau legende={t("parametrage.postes.legende")} legendeMasquee colonnes={colonnes} lignes={visibles} empilable
                   vide={postes ? t("parametrage.postes.vide_recherche") : t("parametrage.postes.chargement")} />
        )}
      </GroupeReglages>

      <Feuille ouverte={!!edition} onFermer={() => setEdition(null)} titre={edition ? t("parametrage.postes.feuille_modifier", { code: edition.poste.code }) : ""}>
        {edition && (
          <form className="k-formulaire" onSubmit={validerEdition}>
            <Champ libelle={t("parametrage.postes.champ_libelle")} value={edition.libelle} maxLength={MAX_LIBELLE} required onChange={(e) => setEdition({ ...edition, libelle: e.target.value })} />
            <Champ libelle={t("parametrage.postes.champ_alias")} value={edition.alias} onChange={(e) => setEdition({ ...edition, alias: e.target.value })} />
            {erreurFeuille}
            <div className="k-rangee fin">
              <Bouton onClick={() => setEdition(null)}>{t("commun.annuler")}</Bouton>
              <Bouton type="submit" variante="principal" raccourci={t("parametrage.raccourci.enregistrer")}>{t("commun.enregistrer")}</Bouton>
            </div>
          </form>
        )}
      </Feuille>

      <Feuille ouverte={!!nouveauCode} onFermer={() => setNouveauCode(null)} titre={nouveauCode ? t("parametrage.postes.changer_code_titre", { libelle: nouveauCode.poste.libelle }) : ""}>
        {nouveauCode && (
          <form className="k-formulaire" onSubmit={changerCode}>
            <Champ libelle={t("parametrage.postes.champ_nouveau_code")} value={nouveauCode.code} maxLength={MAX_CODE} required
                   aide={t("parametrage.postes.aide_nouveau_code", { code: nouveauCode.poste.code })}
                   onChange={(e) => setNouveauCode({ ...nouveauCode, code: e.target.value.toUpperCase() })} />
            {erreurFeuille}
            <div className="k-rangee fin">
              <Bouton onClick={() => setNouveauCode(null)}>{t("commun.annuler")}</Bouton>
              <Bouton type="submit" variante="principal">{t("parametrage.postes.changer_code_btn")}</Bouton>
            </div>
          </form>
        )}
      </Feuille>

      <GroupeReglages titre={t("parametrage.postes.reglages_titre")} aide={t("parametrage.postes.reglages_aide")}>
        <form className="k-formulaire" noValidate onSubmit={enregistrerReglages}>
          <Champ libelle={t("parametrage.postes.champ_max_en_attente")} type="number" min="1" max="50"
                 aide={t("parametrage.postes.champ_max_en_attente_aide")}
                 value={maxDemandes} onChange={(e) => setMaxDemandes(e.target.value)} />
          <div className="k-rangee fin">
            <Bouton type="submit" variante="principal" disabled={!chargeReglages}>{t("commun.enregistrer")}</Bouton>
          </div>
        </form>
      </GroupeReglages>

      <DemandesPostes setErr={setErr} setMsg={setMsg} onPosteCree={charger} />
      <ImportPostes setErr={setErr} setMsg={setMsg} onImporte={charger} />
    </>
  );
}
