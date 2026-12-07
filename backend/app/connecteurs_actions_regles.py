# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Claude, Anthropic).
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""Droits, genres de confirmation et minimisation des actions /v1 de l'import et des connecteurs (lot 1g, partie 2).

Fonctions pures, testees sans base (backend/tests/test_connecteurs_actions_regles.py). Toute action passe par la
confirmation prouvee (0c). Les reglages qui changent la facon dont les personnes se connectent a Kikan (annuaire LDAP,
connexion Microsoft 365) ne sont pas ici : ils restent une decision humaine a l'ecran.
"""
DROIT_IMPORT = "import_action"
DROIT_CONNECTEURS = "connecteurs_action"
DROITS = frozenset({DROIT_IMPORT, DROIT_CONNECTEURS})

IMPORT_FICHIER = "import_fichier"
IMPORT_ANNULATION = "import_annulation"
GLPI_REGLAGES = "glpi_reglages"
GLPI_TEST = "glpi_test"
GLPI_IMPORT = "glpi_import"
GLPI_EXPORT = "glpi_export"
LDAP_TEST = "ldap_test"
SSO_TEST = "sso_test"
WEBHOOKS_TEST = "webhooks_test"
GENRES = (IMPORT_FICHIER, IMPORT_ANNULATION, GLPI_REGLAGES, GLPI_TEST, GLPI_IMPORT, GLPI_EXPORT, LDAP_TEST, SSO_TEST,
          WEBHOOKS_TEST)
DROIT_DU_GENRE = {g: (DROIT_IMPORT if g.startswith("import") else DROIT_CONNECTEURS) for g in GENRES}
# Synchronisations GLPI : elles valident elles-memes leur transaction (comme a l'ecran) : lancees juste apres le clic,
# leur bilan va dans l'historique GLPI.
DIFFEREES = frozenset({GLPI_IMPORT, GLPI_EXPORT})
# Essais de connexion : l'action est la connexion elle-meme, au clic seulement.
ESSAIS = frozenset({GLPI_TEST, LDAP_TEST, SSO_TEST, WEBHOOKS_TEST})

# Fichier d'import par /v1 : plus petit qu'a l'ecran (5 Mo), car il est garde dans la confirmation jusqu'au clic.
MAX_IMPORT_OCTETS = 2 * 1024 * 1024
# Reglages GLPI modifiables par /v1 : correspondances et activation. L'adresse du serveur et la verification du
# certificat restent a l'ecran ; les jetons GLPI viennent de l'environnement et ne sont jamais manipules.
REGLAGES_GLPI = ("actif", "types_computer", "types_phone", "entites", "champs", "entite_kikan", "entite_glpi", "profil")
# Lignes de reglage ecrites par glpi_admin.appliquer_config (ecran et /v1), verrouillees au clic dans cet ordre.
CLES_REGLAGES_GLPI = tuple(sorted(("glpi_champs", "glpi_actif", "glpi_url", "glpi_verifier_cert", "glpi_types_computer",
                                   "glpi_types_phone", "glpi_entites", "glpi_entite_kikan", "glpi_entite_glpi", "glpi_profil")))
SYNCHRO_EN_COURS = "une autre synchronisation GLPI etait en cours"

OPERATIONS = {
    f"{IMPORT_FICHIER}.importer": "Import d'un fichier",
    f"{IMPORT_ANNULATION}.annuler": "Annulation d'un import (suppression de ce qu'il a créé)",
    f"{GLPI_REGLAGES}.modifier": "Modification des réglages du connecteur GLPI",
    f"{GLPI_TEST}.tester": "Test de connexion à GLPI",
    f"{GLPI_IMPORT}.lancer": "Import depuis GLPI",
    f"{GLPI_EXPORT}.lancer": "Export vers GLPI",
    f"{LDAP_TEST}.tester": "Test de connexion à l'annuaire LDAP",
    f"{SSO_TEST}.tester": "Test de la configuration Microsoft 365",
    f"{WEBHOOKS_TEST}.tester": "Envoi d'un événement de test aux webhooks",
}
OPERATION_DU_GENRE = {op.split(".", 1)[0]: op for op in OPERATIONS}
LIBELLES_GLPI = {"actif": "Connecteur activé", "types_computer": "Types Kikan des ordinateurs",
                 "types_phone": "Types Kikan des téléphones", "entites": "Correspondance des entités",
                 "champs": "Correspondance des champs", "entite_kikan": "Entité Kikan par défaut",
                 "entite_glpi": "Entité GLPI par défaut", "profil": "Profil GLPI des utilisateurs créés"}
CHAMPS = {
    IMPORT_FICHIER: (("kind", "Type d'import"), ("strict", "Tout ou rien"), ("lignes", "Lignes lues"),
                     ("creees", "Lignes créées"), ("ignorees", "Lignes ignorées (déjà présentes)"),
                     ("erreurs", "Lignes refusées"), ("sha256", "Empreinte SHA-256 du fichier")),
    IMPORT_ANNULATION: (("lot_id", "Numéro de l'import"), ("kind", "Type d'import"), ("a_supprimer", "Éléments supprimés"),
                        ("deja_absents", "Éléments déjà absents")),
    GLPI_REGLAGES: (("champs_modifies", "Réglages modifiés"), *((c, LIBELLES_GLPI[c]) for c in REGLAGES_GLPI)),
    GLPI_TEST: (("connecteur", "Connecteur"),),
    GLPI_IMPORT: (("actifs", "Matériels sélectionnés"), ("salaries", "Salariés sélectionnés"), ("repartition", "Situation")),
    GLPI_EXPORT: (("salaries", "Salariés sélectionnés"), ("repartition", "Situation")),
    LDAP_TEST: (("connecteur", "Connecteur"),),
    SSO_TEST: (("connecteur", "Connecteur"),),
    WEBHOOKS_TEST: (("connecteur", "Connecteur"),),
}
ACTION_CLIC = {g: f"api_{g}" for g in GENRES}
# Apercus GLPI : des lectures (POST comme a l'ecran), sans confirmation ; elles lisent GLPI comme l'ecran.
APERCUS_GLPI_V1 = ("/v1/glpi/import/apercu", "/v1/glpi/export/apercu")

# Apercus GLPI renvoyes a l'assistant : etats et identifiants techniques, jamais le nom, l'identifiant de connexion,
# l'e-mail ni le matricule des personnes (ni le nom d'un materiel, qui en contient souvent un).
CHAMPS_APERCU_ACTIF = ("externe_id", "itemtype", "type_kikan", "etat_import", "importable", "kikan_id", "entite_glpi")
CHAMPS_APERCU_SALARIE = ("externe_id", "etat_import", "critere", "importable", "kikan_id", "entite_glpi")
CHAMPS_EXPORT_SALARIE = ("id", "statut", "etat_export", "critere", "a_traiter")
CHAMPS_EXPORT_ACTIF = ("id", "type", "itemtype", "etat_export")


def droit_requis(genre: str) -> str:
    return DROIT_DU_GENRE[genre]


def resume_import(rapport: dict) -> dict:
    """Carte d'un import : comptes seulement, jamais le contenu des lignes ni les messages (ils citent des valeurs)."""
    return {"kind": rapport["kind"], "lignes": rapport["total"], "creees": rapport["imported"], "ignorees": rapport["skipped"],
            "erreurs": rapport["errors_total"], "sha256": rapport["sha256"]}


def lignes_en_erreur(rapport: dict) -> list[int]:
    """Numeros des lignes refusees (sans le message, qui peut citer un nom) : l'assistant les montre a la personne."""
    return [e["ligne"] for e in rapport["errors"]]


def resume_annulation(plan: dict) -> str:
    return ", ".join(f"{cle}={nombre}" for cle, nombre in sorted(plan["a_supprimer"].items())) or "rien"


def nouveaux_reglages_glpi(actuels: dict, demandes: dict) -> tuple[dict, list[str]]:
    inconnus = set(demandes) - set(REGLAGES_GLPI)
    if inconnus:
        raise ValueError("Réglage non modifiable par l'API : " + ", ".join(sorted(inconnus)))
    nouveaux = {**actuels, **demandes}
    return nouveaux, [c for c in REGLAGES_GLPI if nouveaux[c] != actuels[c]]


def texte_reglage(valeur) -> str | None:
    """Valeur lisible sur la carte (listes et correspondances jointes)."""
    if isinstance(valeur, dict):
        return ", ".join(f"{k} -> {v}" for k, v in sorted(valeur.items())) or None
    if isinstance(valeur, list):
        return ", ".join(valeur) or None
    return valeur


def repartition(etats: list[str]) -> str:
    """"nouveau=3, correspondance=1" : la carte compte les situations, sans nommer personne."""
    comptes: dict[str, int] = {}
    for etat in etats:
        comptes[etat] = comptes.get(etat, 0) + 1
    return ", ".join(f"{etat}={n}" for etat, n in sorted(comptes.items())) or "aucun"


def apercu_import(propositions: dict) -> dict:
    return {"actifs": [{c: a.get(c) for c in CHAMPS_APERCU_ACTIF} for a in propositions["actifs"]],
            "salaries": [{c: u.get(c) for c in CHAMPS_APERCU_SALARIE} for u in propositions["salaries"]]}


def apercu_export(salaries: list[dict]) -> list[dict]:
    return [{**{c: u.get(c) for c in CHAMPS_EXPORT_SALARIE},
             "actifs": [{c: a.get(c) for c in CHAMPS_EXPORT_ACTIF} for a in u["actifs"]]} for u in salaries]


def bilan(outcome: dict) -> str:
    """Trace de fin de synchronisation : compteurs par resultat, sans message (il peut citer un nom ou un serveur)."""
    return ", ".join(f"{k}={v}" for k, v in sorted((outcome.get("resume") or {}).items())) or "rien"
