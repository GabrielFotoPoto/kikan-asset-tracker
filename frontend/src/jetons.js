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

// Jetons de l'API d'integration : droits proposes a la creation et mode (strict ou souple) face aux valeurs hors referentiel.
// Le serveur controle seul les droits et le mode ; ces textes ne font qu'expliquer le choix a l'administrateur.

export const DROITS_API = [
  ["assets_lecture", "Lire le matériel"], ["assets_ecriture", "Écrire le matériel"],
  ["users_lecture", "Lire les salariés"], ["users_ecriture", "Écrire les salariés"],
  ["tickets_lecture", "Lire les tickets (droit sensible : textes libres)"],
  ["tickets_ecriture", "Écrire les tickets"],
  ["tickets_interne", "Lire et écrire les notes internes"],
  ["referentiels_lecture", "Lire les référentiels (services, types de matériel, catégories de besoin, natures de ticket, entités du périmètre, postes)",
    "Lire les référentiels"],
  ["postes_demande", "Demander l'ajout d'un poste (la liste ne change qu'après validation par l'informatique)", "Demander un poste"],
  ["arrivees_ecriture", "Déclarer des arrivées (fiche du salarié et besoins de matériel)", "Déclarer des arrivées"],
  ["users_correction", "Corriger les fiches salariés (remplace les valeurs, y compris déjà renseignées)", "Corriger les salariés"],
  ["besoins_lecture", "Lire les besoins de matériel du périmètre", "Lire les besoins"],
  ["besoins_ecriture", "Déclarer des besoins de matériel pour un salarié", "Déclarer des besoins"],
  ["besoins_statut", "Changer le statut des besoins (prise en charge, retour en demande, annulation)", "Changer le statut des besoins"],
  ["depart_ecriture", "Déclarer les départs ; les clôturer seulement avec un jeton assistant", "Déclarer les départs"],
  ["remises_lecture", "Lire les remises de matériel du périmètre (sans le nom du salarié)", "Lire les remises"],
  ["remises_ecriture", "Créer des remises à signer et constater une non-restitution : informatique, avec un jeton assistant seulement",
    "Créer des remises"],
  ["documents_lecture", "Lire les PDF scellés signés (remises, restitutions, échanges) : droit sensible, nom et signature du salarié",
    "Lire les documents signés"],
  ["applications_lecture", "Lire le catalogue des applications et les accès applicatifs des salariés du périmètre (lecture tracée)",
    "Lire les accès applicatifs"],
  ["applications_ecriture", "Attribuer, modifier et retirer les accès applicatifs : RH ou informatique, avec un jeton assistant seulement",
    "Gérer les accès applicatifs"],
  ["parametrage_lecture", "Lire le paramétrage global (paramètres des tickets, marques, modèles, coûts de remplacement)",
    "Lire le paramétrage"],
  ["parametrage_ecriture", "Modifier les référentiels, gammes, applications, natures et paramètres de tickets, coûts : informatique, avec un jeton assistant seulement",
    "Modifier le paramétrage"],
  ["parametrage_suppression", "Supprimer des éléments de référentiels, applications ou coûts : informatique, avec un jeton assistant seulement",
    "Supprimer du paramétrage"],
  ["parametrage_fusion", "Fusionner des marques ou modèles du catalogue matériel (irréversible) : informatique, avec un jeton assistant seulement",
    "Fusionner le catalogue"],
  ["postes_validation", "Accepter ou refuser une demande de poste (jamais sa propre demande) : informatique, avec un jeton assistant seulement",
    "Valider les demandes de poste"],
  ["postes_code_ecriture", "Changer le code d'un poste (mise à jour en cascade des salariés) : informatique, avec un jeton assistant seulement",
    "Changer le code d'un poste"],
  ["chartes_lecture", "Lire les chartes informatiques du périmètre et télécharger leur PDF ou fichier source (lecture tracée)",
    "Lire les chartes"],
  ["chartes_ecriture", "Déposer ou archiver une charte informatique : informatique, avec un jeton assistant seulement",
    "Gérer les chartes"],
  ["fiche_materiel_lecture", "Lire les fiches du matériel (lecture tracée)"],
  ["retours_stock_lecture", "Lire les retours en stock"],
  ["renouvellements_lecture", "Lire les échéances de renouvellement (informatique)"],
  ["pieces_jointes_tickets_lecture", "Télécharger les pièces jointes de tickets (informatique, lecture tracée)"],
  ["compteurs_tickets_lecture", "Lire les compteurs de tickets (informatique)"],
  ["stats_parc_lecture", "Lire les statistiques du parc"],
  ["stats_tickets_lecture", "Lire les statistiques des tickets (informatique)"],
  ["previsions_lecture", "Lire les prévisions budgétaires agrégées"],
  ["detentions_lecture", "Lire le rapport de détention (noms des détenteurs, lecture tracée)"],
  ["recherche_lecture", "Rechercher le matériel et les salariés (tickets avec le droit Lire les tickets)"],
  ["audit_lecture", "Lire le journal d'audit (informatique, portée globale, lecture tracée)"],
  ["revues_lecture", "Lire les revues d'accès et leurs lignes (lecture tracée)"],
  ["revues_acces_lecture", "Lire le rapport des accès et les anomalies (noms des salariés, lecture tracée)"],
  ["revues_retraits_lecture", "Lire les retraits d'accès à faire (informatique, lecture tracée)"],
  ["revues_periode_lecture", "Lire le réglage de la période de revue (informatique, portée globale)"],
  ["revues_rapport_lecture", "Lire le rapport d'une revue clôturée, vérifié contre son empreinte (informatique, lecture tracée)"],
  ["rgpd_lecture", "Lire la conservation RGPD, l'état et l'aperçu de la purge (comptes seulement, informatique, portée globale)"],
  ["exploitation_lecture", "Lire l'état du certificat, du stockage, des sauvegardes et la version (informatique, portée globale)"],
  ["emails_lecture", "Lire les réglages des e-mails et l'aperçu des rappels, sans adresses (informatique, portée globale)"],
  ["import_lecture", "Lire la description des imports, les derniers imports et simuler leur annulation (informatique)"],
  ["connecteurs_lecture", "Lire l'état de GLPI, de l'annuaire LDAP et de la connexion Microsoft 365, sans secret ni adresse (informatique, portée globale)"],
  ["exploitation_action", "Tester le stockage et déposer les documents en attente : informatique, portée globale, jeton assistant seulement",
    "Agir sur le stockage"],
  ["emails_action", "Régler les rappels, envoyer un e-mail de test à son propre compte et lancer un envoi : informatique, portée globale, jeton assistant seulement",
    "Agir sur les e-mails"],
  ["import_action", "Importer un fichier et annuler un import : informatique, portée globale, jeton assistant seulement",
    "Importer"],
  ["connecteurs_action", "Régler, tester et synchroniser GLPI, tester l'annuaire LDAP et Microsoft 365 : informatique, portée globale, jeton assistant seulement",
    "Agir sur les connecteurs"],
  ["revues_action", "Lancer une revue des accès et régler sa période : informatique, portée globale, jeton assistant seulement",
    "Gérer les revues"],
  ["rgpd_action", "Allonger les durées de conservation RGPD : informatique, portée globale, jeton assistant seulement",
    "Allonger la conservation"],
  ["comptes_lecture", "Lister les comptes, minimisés (identifiant technique, rôle, actif, portée ; ni nom ni e-mail) : informatique, portée globale, lecture tracée",
    "Lire les comptes"],
  ["jetons_lecture", "Lister les jetons d'API, métadonnées seulement (jamais le secret ni le préfixe) : informatique, portée globale, lecture tracée",
    "Lire les jetons"],
  ["entites_lecture", "Lister et lire les entités du périmètre : informatique, lecture tracée",
    "Lire les entités"],
  ["entites_action", "Créer une entité, la renommer ou changer son état (ni code ni parente) : informatique, portée globale, jeton assistant seulement",
    "Créer des entités"],
  ["jetons_action", "Révoquer un jeton d'API (définitif ; jamais le jeton appelant) : informatique, portée globale, jeton assistant seulement",
    "Révoquer des jetons"],
  ["comptes_action", "Désactiver un compte (jamais le sien ni le dernier compte informatique ; pas de réactivation) : informatique, portée globale, jeton assistant seulement",
    "Désactiver des comptes"],
  ["tickets_securite_lecture", "Lire les dossiers d'investigation sécurité des tickets (droit sensible : informatique uniquement, lecture tracée)",
    "Lire la sécurité des tickets"],
  ["tickets_securite_ecriture", "Qualifier et instruire les dossiers sécurité des tickets (droit sensible : informatique, avec un jeton assistant seulement)",
    "Qualifier la sécurité des tickets"],
  ["salaries_suppression", "Supprimer définitivement des salariés (unitaire ou en lot) : informatique, jeton assistant seulement",
    "Supprimer des salariés"],
  ["materiel_suppression", "Supprimer définitivement du matériel jamais remis (unitaire ou en lot) : informatique, jeton assistant seulement",
    "Supprimer du matériel"],
  ["materiel_reforme", "Passer du matériel au statut réformé en lot : informatique, jeton assistant seulement",
    "Réformer du matériel"],
  ["pieces_jointes_tickets_suppression", "Supprimer définitivement des pièces jointes de tickets (hors tickets sensibles) : informatique, jeton assistant seulement",
    "Supprimer des pièces jointes"],
];

// Un outil lit les valeurs autorisees avant d'ecrire : le droit de lecture des referentiels est propose d'emblee.
export const DROITS_PAR_DEFAUT = ["assets_lecture", "assets_ecriture", "referentiels_lecture"];

export const AIDE_REFERENTIELS = "Coché par défaut : un outil lit les valeurs autorisées avant d'écrire. Aucune donnée personnelle.";

export const MODES = {
  strict: {
    titre: "Strict (recommandé)",
    aide: "Une valeur absente des listes (service, type de matériel) est refusée : la liste ne change jamais.",
  },
  souple: {
    titre: "Souple",
    aide: "Une valeur inconnue est ajoutée à la liste (comportement des jetons créés avant cette version).",
  },
};

export const AIDE_MODIFICATION = "Le mode reste modifiable après la création, depuis la liste des jetons.";

// Duree de vie : 365 jours au plus apres la creation, borne verifiee par le serveur (backend/app/jetons_duree.py).
export const DUREE_MAX_JOURS = 365;
export const LIBELLE_DUREE = `Durée de validité (jours, ${DUREE_MAX_JOURS} au plus)`;
export const AIDE_DUREE = "L'échéance ne se prolonge pas : à son terme, créez un nouveau jeton puis révoquez l'ancien.";

export const cleMode = (strict) => (strict ? "strict" : "souple");

// Libelle court dans la liste quand il existe (troisieme element), sinon celui du formulaire.
export const libelleDroits = (droits) => droits.map((d) => {
  const droit = DROITS_API.find(([k]) => k === d);
  return droit ? droit[2] || droit[1] : d;
}).join(", ");

// Texte de la fenetre de confirmation avant de changer le mode d'un jeton existant.
export function confirmationMode(nom, versStrict) {
  if (versStrict) {
    return {
      title: `Passer le jeton « ${nom} » en mode strict ?`,
      message: `${MODES.strict.aide} L'outil qui utilise ce jeton verra refusées les valeurs qu'il ajoutait jusqu'ici aux listes.`,
      confirmLabel: "Passer en strict",
      danger: false,
    };
  }
  return {
    title: `Passer le jeton « ${nom} » en mode souple ?`,
    message: `${MODES.souple.aide} L'outil qui utilise ce jeton pourra donc créer des services et des types de matériel sans contrôle.`,
    confirmLabel: "Passer en souple",
    danger: true,
  };
}

// Usage d'un jeton (lot 0c) : un outil ecrit directement ; un assistant agit pour une personne connectee et toute ecriture
// attend son clic dans Kikan. Outil -> assistant possible, jamais l'inverse ; mode souple interdit a un assistant.
export const USAGES = {
  outil: { titre: "Outil automatique (import, inventaire)", aide: "écrit directement, dans ses droits et son périmètre." },
  assistant: {
    titre: "Assistant qui agit pour une personne connectée",
    aide: "toute écriture attend la validation de cette personne dans Kikan.",
  },
};

export const ROLES_DELEGANTS = [["rh", "Rôle RH"], ["informatique", "Rôle informatique"], ["lecture", "Rôle lecture (lectures complémentaires)"]];

export const AIDE_ASSISTANT = "L'assistant ne voit et ne propose que ce que le jeton et la personne ont le droit de faire, dans leurs deux "
  + "périmètres. Confirmation valable 5 minutes, délégation 30 minutes au plus (fixés, non réglables). Un jeton ne peut jamais valider.";

export const SOUPLE_INTERDIT = "impossible pour un assistant";

export const AIDE_SENS_UNIQUE = "Un jeton « outil » peut passer en « assistant » ; l'inverse est impossible (créer un nouveau jeton). "
  + "Les jetons existants restent « outil ».";

// Libelle d'un droit selon l'usage : les ecritures de salaries et de materiel, l'arrivee et la correction d'un salarie d'un
// assistant passent par la validation humaine, comme la declaration et le statut d'un besoin, la declaration et la cloture
// d'un depart, la creation d'une remise et le constat de non-restitution, l'attribution et le retrait d'un acces applicatif,
// le report d'une echeance de renouvellement, le parametrage, les chartes et la securite des tickets (lots 0c, 0d-1 a 0d-5,
// 1a, 1c ; voir CONFIRMABLES et DROIT_ECRITURE dans backend/app/confirmation_regles.py). Toute autre ecriture directe est
// refusee a un assistant par le serveur (apitoken.py).
const ECRITURES_CONFIRMEES = ["users_ecriture", "assets_ecriture", "arrivees_ecriture", "users_correction", "besoins_ecriture",
  "besoins_statut", "depart_ecriture", "remises_ecriture", "applications_ecriture",
  "parametrage_ecriture", "parametrage_suppression", "parametrage_fusion",
  "postes_validation", "postes_code_ecriture", "chartes_ecriture", "tickets_securite_ecriture",
  "exploitation_action", "emails_action", "import_action", "connecteurs_action", "revues_action", "rgpd_action",
  "entites_action", "salaries_suppression", "materiel_suppression", "materiel_reforme", "pieces_jointes_tickets_suppression", "jetons_action", "comptes_action"];
// Droits qu'un assistant ne peut jamais exercer : le serveur refuse ces ecritures (403 confirmation_requise).
const DROITS_IMPOSSIBLES_ASSISTANT = ["tickets_ecriture"];

export const droitImpossible = (cle, usage) => usage === "assistant" && DROITS_IMPOSSIBLES_ASSISTANT.includes(cle);

// Droits reellement exercables avec cet usage : ceux d'un assistant sans les droits impossibles.
export const droitsUtilisables = (droits, usage) => (droits || []).filter((d) => !droitImpossible(d, usage));

export function libelleDroit(cle, libelle, usage) {
  if (usage !== "assistant") return libelle;
  if (ECRITURES_CONFIRMEES.includes(cle)) return `${libelle} (sous validation humaine)`;
  return droitImpossible(cle, usage) ? `${libelle} (impossible pour un assistant)` : libelle;
}

// Passage du formulaire a un autre usage : un assistant perd les droits impossibles (case decochee et desactivee), le mode
// strict lui est impose et un outil n'a pas de roles delegants.
export function formulairePourUsage(form, usage) {
  const versAssistant = usage === "assistant";
  return {
    ...form, usage, droits: droitsUtilisables(form.droits, usage),
    strict: versAssistant ? true : form.strict, roles: versAssistant ? form.roles : [],
  };
}

// Bouton "Creer le jeton" : au moins un droit utilisable et, pour un assistant, au moins un role delegant.
export const creationPossible = (form) => droitsUtilisables(form.droits, form.usage).length > 0
  && (form.usage !== "assistant" || form.roles.length > 0)
  && (form.hebergement !== "local" || adressesDepuisTexte(form.ips).length > 0);

// Hebergement d'un jeton (lot 1e) : "externe" par defaut ; "local" = brique d'IA de l'organisation, liee a des adresses.
// Le serveur reste seul juge (format, taille des reseaux, sens unique de la modification).
export const HEBERGEMENTS = {
  local: { titre: "Local", aide: "serveur d'IA de l'organisation : le jeton ne fonctionne que depuis les adresses indiquées" },
  externe: { titre: "Externe", aide: "outil ou service hors de l'organisation ; adresses facultatives (refusé hors liste si elles sont indiquées)" },
};
export const AIDE_ADRESSES = "Adresses IP ou réseaux autorisés, séparés par des virgules ou des espaces (ex. 10.0.0.12, "
  + "10.0.0.0/28, fd00::12). Obligatoire pour un jeton local. Une fois enregistrés, l'hébergement et les adresses ne peuvent "
  + "qu'être restreints : pour élargir, créez un nouveau jeton.";

export const adressesDepuisTexte = (texte) => String(texte || "").split(/[\s,]+/).map((x) => x.trim()).filter(Boolean);

export const libelleReseau = (t) => (t.ips_autorisees?.length
  ? `${t.hebergement} : ${t.ips_autorisees.join(", ")}` : `${t.hebergement}, toute adresse`);

export const confirmationReseau = (nom) => ({
  title: `Restreindre l'accès réseau du jeton « ${nom} » ?`,
  message: "Le jeton sera refusé depuis toute autre adresse, dès maintenant. Ce changement ne se défait pas : pour élargir "
    + "à nouveau, il faudra créer un nouveau jeton.",
  confirmLabel: "Restreindre",
});

export const CONVERSION_SANS_DROIT = "Ce jeton n'aurait plus aucun droit utilisable par un assistant (l'écriture des tickets "
  + "lui est impossible) : créez plutôt un nouveau jeton assistant.";

// Passage outil -> assistant d'un jeton existant : refuse s'il ne resterait aucun droit utilisable, sinon les droits
// impossibles sont signales (ils restent inoperants : le serveur refuse ces ecritures a un assistant).
export function bilanConversion(droits) {
  const utilisables = droitsUtilisables(droits, "assistant");
  const perdus = (droits || []).filter((d) => droitImpossible(d, "assistant"));
  return { possible: utilisables.length > 0, perdus };
}

export const libelleRoles = (roles) => (roles || []).map((r) => (r === "rh" ? "RH" : r)).join(", ");

// Fenetre de confirmation du passage outil -> assistant (sens unique).
export function confirmationUsage(nom, etaitSouple, droitsPerdus = []) {
  const perdus = droitsPerdus.length
    ? ` Droit inopérant pour un assistant, qui ne sera plus exercé : ${libelleDroits(droitsPerdus)}.` : "";
  return {
    title: `Exiger la validation humaine pour le jeton « ${nom} » ?`,
    message: `Le jeton devient un assistant : ${USAGES.assistant.aide} Ce passage est définitif (un assistant ne redevient jamais outil)`
      + (etaitSouple ? " et le mode strict est imposé." : ".") + perdus,
    confirmLabel: "Exiger la validation humaine",
    danger: false,
  };
}
