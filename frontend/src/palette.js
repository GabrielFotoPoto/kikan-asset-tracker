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

// Mise en forme de la reponse de POST /palette (serveur) pour la palette Ctrl K. Le serveur a deja filtre pages,
// actions et resultats selon le role et le perimetre du compte : l'interface n'ajoute rien, elle ne fait qu'afficher.
import { statut } from "./statuts.js";
import { t, tn } from "./i18n.js";

const nomActif = (a) =>
  `${a.marque || ""} ${a.modele || ""}`.trim() || a.type || a.numero_serie || a.identifiant_interne || t("cadre.palette.defaut_materiel");

// Groupes affiches dans l'ordre : resultats de recherche, puis pages, puis actions. Les identifiants (serie, matricule,
// reference) sont marques `id` pour s'afficher en chasse fixe.
export function groupesPalette(reponse) {
  if (!reponse) return [];
  const r = reponse.resultats || {};
  const g = [];
  if (r.materiel?.length) {
    g.push({ label: t("cadre.palette.groupe_materiel"), items: r.materiel.map((a) => ({
      cle: "m" + a.id, titre: nomActif(a), id: a.numero_serie || a.identifiant_interne || "", sous: a.statut ? statut("materiel", a.statut).libelle : "",
      indice: t("cadre.palette.indice_materiel"), vers: `/materiel?asset=${a.id}` })) });
  }
  if (r.utilisateurs?.length) {
    g.push({ label: t("cadre.palette.groupe_salaries"), items: r.utilisateurs.map((u) => ({
      cle: "u" + u.id, titre: `${u.prenom || ""} ${u.nom || ""}`.trim() || t("cadre.palette.defaut_salarie"), id: u.matricule || "", sous: u.statut ? statut("salarie", u.statut).libelle : "",
      // Le terme part dans l'etat de navigation, jamais dans l'adresse (historique, journaux) : pas de nom dans l'URL.
      indice: t("cadre.palette.indice_salaries"), vers: "/utilisateurs", etat: { q: u.matricule || u.nom || "" } })) });
  }
  if (r.tickets?.length) {
    g.push({ label: t("cadre.palette.groupe_tickets"), items: r.tickets.map((tk) => ({
      cle: "t" + tk.id, titre: tk.titre || t("cadre.palette.defaut_ticket"), id: tk.reference || "", sous: tk.statut ? statut("ticket", tk.statut).libelle : "",
      indice: t("cadre.palette.indice_ticket"), vers: `/tickets/${tk.id}` })) });
  }
  if (reponse.pages?.length) {
    g.push({ label: t("cadre.palette.groupe_pages"), items: reponse.pages.map((p) => ({
      cle: p.cle, titre: p.libelle, id: "", sous: p.section || "", indice: t("cadre.palette.indice_page"), vers: p.vers })) });
  }
  if (reponse.actions?.length) {
    g.push({ label: t("cadre.palette.groupe_actions"), items: reponse.actions.map((a) => ({
      cle: a.cle, titre: a.libelle, id: "", sous: "", indice: t("cadre.palette.indice_action"), vers: a.vers })) });
  }
  return g;
}

// Phrase annoncee aux lecteurs d'ecran apres chaque mise a jour de la liste.
export function annonceResultats(total, terme, chargement = false) {
  if (chargement) return t("cadre.palette.recherche_en_cours");
  if (total === 0) return terme ? t("cadre.palette.aucun_resultat_terme", { terme }) : t("cadre.palette.aucune_entree");
  return tn("cadre.palette.annonce", total);
}

// Option active apres une fleche : la liste boucle (habitude des palettes de commande).
export function optionSuivante(rang, total, sens) {
  if (total <= 0) return 0;
  return (rang + sens + total) % total;
}
