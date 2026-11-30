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

// Formulaire de modification d'un salarie. La liste GET /users ne porte que les champs affiches (le serveur retire
// l'e-mail, l'acronyme... pour les roles autres qu'informatique) : le formulaire se remplit toujours depuis la fiche
// complete GET /users/{id}, sinon l'enregistrement (PUT, qui remplace la fiche) effacerait les champs absents de la liste.
export function formulaireSalarie(fiche) {
  return {
    matricule: fiche.matricule || "", acronyme: fiche.acronyme || "", nom: fiche.nom, prenom: fiche.prenom,
    entite_id: fiche.entite_id ?? "", service: fiche.service || "", code_poste: fiche.code_poste || "",
    email: fiche.email || "", statut: fiche.statut, date_arrivee: fiche.date_arrivee || "", date_sortie: fiche.date_sortie || "",
  };
}

export const CHAMPS_FORMULAIRE = ["matricule", "acronyme", "nom", "prenom", "entite_id", "service", "code_poste", "email",
  "statut", "date_arrivee", "date_sortie"];
// Vrai si la fiche recue porte tous les champs que le formulaire renvoie au serveur : garde-fou avant d'ouvrir l'edition.
export function ficheComplete(fiche) {
  return Boolean(fiche) && CHAMPS_FORMULAIRE.every((k) => k in fiche);
}

// Chargement de la fiche a modifier : seule la derniere demande compte. Deux clics rapides sur « Modifier » lancent deux
// lectures dont les reponses peuvent arriver dans le desordre ; une reponse perimee (demande suivante ou abandon) est ignoree,
// sinon le formulaire afficherait un salarie et enregistrerait sur un autre.
// Resultat de charger(id) : { etat: "ok", fiche } | { etat: "incomplete" } | { etat: "erreur", erreur } | { etat: "perimee" }.
export function chargeurDeFiche(lire) {
  let derniere = 0;
  return {
    async charger(id) {
      const demande = ++derniere;
      let resultat;
      try {
        const fiche = await lire(id);
        resultat = ficheComplete(fiche) ? { etat: "ok", fiche } : { etat: "incomplete" };
      } catch (erreur) {
        resultat = { etat: "erreur", erreur };
      }
      return demande === derniere ? resultat : { etat: "perimee" };
    },
    abandonner() {
      derniere += 1;
    },
  };
}
