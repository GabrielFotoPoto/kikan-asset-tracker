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

// Logique d'affichage du domaine Cycle de vie (Remises, Sorties, Chartes, signature, parcours d'arrivee et de depart) :
// fonctions pures, testees par cycle.test.js. Les regles metier restent au serveur ; ici, des libelles et des mises en forme.
import { formaterDate } from "./format.js";
import { t, tn } from "./i18n.js";
import { statut } from "./statuts.js";

// Description courte d'un materiel : type, marque et modele.
export const descriptionMateriel = (a) => [a.type, a.marque, a.modele].filter(Boolean).join(" ") || t("materiel.defaut");

// Avancement d'un parcours : etapes faites sur etapes concernees (une etape sans objet ne compte pas).
export function avancementParcours(etapes = []) {
  const concernees = (Array.isArray(etapes) ? etapes : []).filter((e) => e.etat !== "sans_objet");
  const faites = concernees.filter((e) => e.etat === "fait").length;
  return { faites, total: concernees.length, part: concernees.length ? faites / concernees.length : 0 };
}

// Etapes du parcours d'arrivee a afficher : le detail de l'etape « Fiche créée » est le code du statut du salarie
// (prevu, actif...), montre avec son libelle. L'API v1 garde le code tel quel.
export function etapesArrivee(etapes = []) {
  return (Array.isArray(etapes) ? etapes : []).map((e) => (e.cle === "fiche" ? { ...e, detail: statut("salarie", e.detail).libelle } : e));
}

export function texteAvancement({ faites, total }) {
  if (!total) return t("materiel.cycle.aucune_etape");
  return tn("materiel.cycle.avancement", faites, { total });
}

// Charte jointe a une remise : choix du formulaire (auto, none ou id d'une charte) vers les champs envoyes au serveur.
export function champsCharte(choix) {
  if (choix === "none") return { sans_charte: true };
  if (!choix || choix === "auto") return {};
  return { policy_id: Number(choix) };
}

export const libelleCharte = (p) => (p ? `${p.titre} ${p.version} (${p.portee})` : null);

// Besoin ouvert propose a la remise : « 1 x PC portable - gamme Standard (precision) - souhaité le 04/01/2027 ».
export function libelleBesoin(b) {
  return `${b.quantite} x ${b.type}`
    + (b.gamme ? t("materiel.cycle.besoin_gamme", { gamme: b.gamme }) : "")
    + (b.commentaire ? ` (${b.commentaire})` : "")
    + (b.date_souhaitee ? t("materiel.cycle.besoin_souhaite", { date: formaterDate(b.date_souhaitee) }) : "");
}

// PDF scelle d'une remise ou d'un echange : adresse et nom du fichier telecharge.
export function documentRemise(a) {
  const echange = a.type === "echange";
  return {
    chemin: `/assignments/${a.id}/document${echange ? "?type=echange" : ""}`,
    fichier: `${echange ? "echange" : "remise"}_${a.id}.pdf`,
  };
}

// Une remise se signe une seule fois, sur l'ecran de signature ; un echange est signe a sa creation (page Renouveler).
export const peutSigner = (a, ecrit) => Boolean(ecrit && a.type !== "echange" && !a.date_signature);

// Phrase que le salarie coche avant de signer (reprise dans le document signe cote serveur).
export function declarationSignature(restitution, recap) {
  if (restitution) return t("materiel.cycle.declaration_restitution");
  const acces = Boolean(recap?.acces_remise);
  return t("materiel.cycle.declaration_recu")
    + (acces ? t("materiel.cycle.declaration_acces") : "")
    + (recap?.charte ? (acces ? "," : "") + t("materiel.cycle.declaration_charte") : ".");
}

// Recapitulatif du constat de non-restitution, selon le nombre de materiels coches.
export function recapConstat(choisis, total) {
  if (choisis === 0) return t("materiel.cycle.constat_aucun");
  if (choisis === total) return t("materiel.cycle.constat_tous");
  return t("materiel.cycle.constat_partiel");
}

// Salarie a preselectionner dans la feuille « Nouvelle remise » depuis le lien ?user= (page Besoins, parcours d'arrivee) :
// un identifiant entier, parmi les salaries que l'appelant voit (GET /users, deja borne a sa portee par le serveur).
// Sinon null : le parametre est ignore sans message.
export function salariePreselectionne(param, salaries = []) {
  if (typeof param !== "string" || !/^[1-9][0-9]{0,15}$/.test(param)) return null;
  const trouve = (Array.isArray(salaries) ? salaries : []).find((u) => String(u.id) === param);
  return trouve ? String(trouve.id) : null;
}
