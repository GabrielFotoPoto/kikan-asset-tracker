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

/**
 * Formateur d'affichage de la colonne « Détail » du journal d'audit (critère RGAA 13.5, lot P5-14).
 * Le format stocké ne change pas : toute la transformation se fait ici, à l'affichage seulement.
 * Fonction pure avec repli : une chaîne non reconnue est rendue telle quelle (jamais perdue ni
 * tronquée) et les valeurs ne sont jamais interprétées comme du HTML.
 */

// Libellés français des clés réellement écrites par les appels audit(...) du backend (inventaire du 2026-12-04).
// Une clé absente de cette liste garde son nom brut ; la valeur n'est jamais traduite ni interprétée.
const LIBELLES_CLES = {
  a_creer: "à créer",
  abandonnes: "abandonnés",
  actif: "actif",
  apres: "après",
  asset_id: "identifiant matériel",
  attribut: "attribut",
  canal: "canal",
  criticite: "criticité",
  cloture_auto: "clôture automatique",
  erreurs: "erreurs",
  format: "format",
  groupe: "groupe",
  id_externe: "identifiant externe",
  ignores: "ignorés",
  lignes: "lignes",
  maj: "mise à jour",
  mime: "type MIME",
  mode: "mode",
  motif: "motif",
  nature: "nature",
  niveau: "niveau",
  pages: "pages",
  portee: "portée",
  refuses: "refusés",
  sha256: "empreinte SHA-256",
  size: "taille",
  tentatives: "tentatives",
  type: "type",
  user_id: "identifiant utilisateur",
  version: "version",
  violation: "violation",
};

// Transition complète « ancien->nouveau » (avec ou sans espaces) : les deux côtés doivent être non vides.
// Les codes à underscore (en_cours) s'écrivent avec des espaces à l'affichage.
const TRANSITION = /^(\S+)\s*->\s*(\S+)$/;
const lisible = (cote) => cote.replace(/_/g, " ");
// Valeurs de statut connues, affichées avec leurs accents français ; le code stocké en base ne change pas.
const VALEURS_LISIBLES = { resolu: "résolu", ferme: "fermé", annule: "annulé" };
const valeurAffichee = (valeur) => VALEURS_LISIBLES[valeur] || lisible(valeur);
// Élision de la préposition « de » devant une voyelle : « de en cours » s'écrit « d'en cours ».
const DEVANT_VOYELLE = /^[aeiou]/i;
// Paire « cle=valeur » : clé en minuscules et valeur sans espace, virgule ni point-virgule (mots collés et codes).
const PAIRE = /(^|\s)([a-z_][a-z0-9_]*)=([^\s,;]+)/g;

export function detailAudit(texte) {
  if (typeof texte !== "string") return "";
  const chaine = texte.trim();
  if (!chaine) return "";
  const transition = TRANSITION.exec(chaine);
  if (transition) {
    const avant = valeurAffichee(transition[1]);
    return `${DEVANT_VOYELLE.test(avant) ? "d'" : "de "}${avant} à ${valeurAffichee(transition[2])}`;
  }
  return chaine.replace(PAIRE, (tout, espace, cle, valeur) => `${espace}${LIBELLES_CLES[cle] || cle} : ${valeur}`);
}
