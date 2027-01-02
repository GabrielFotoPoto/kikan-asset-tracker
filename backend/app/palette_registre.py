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

"""Registre des pages et des actions de la palette de commande (Ctrl K), filtre par role cote serveur.

Le serveur fait autorite : une page ou une action que le role ne peut pas utiliser n'est jamais envoyee au navigateur
(refus par defaut : une entree sans liste de roles n'est proposee a personne). Les pages reprennent la barre laterale
(frontend/src/nav.js) ; le test de contrat backend/tests/test_palette_registre.py verifie que les deux restent alignes.
Fonctions pures, sans base de donnees.
"""
from dataclasses import dataclass

from .asset_catalog import fold

INFORMATIQUE = frozenset({"informatique"})
RH_ET_INFORMATIQUE = frozenset({"rh", "informatique"})
TOUS_LES_AGENTS = frozenset({"rh", "informatique", "lecture"})  # le portail salarie (demandeur) n'a pas de palette


@dataclass(frozen=True)
class Entree:
    cle: str
    libelle: str
    vers: str
    roles: frozenset
    section: str = ""
    mots: str = ""  # synonymes cherches en plus du libelle, jamais affiches


PAGES = (
    Entree("page-accueil", "Aujourd'hui", "/", TOUS_LES_AGENTS, mots="accueil tableau de bord"),
    Entree("page-materiel", "Matériel", "/materiel", TOUS_LES_AGENTS, "Parc", "actif ordinateur poste inventaire renouvellements à renouveler prévisions budget échéance"),
    Entree("page-vm", "Machines virtuelles", "/machines-virtuelles", INFORMATIQUE, "Parc", "vm serveur"),
    Entree("page-besoins", "Besoins", "/besoins", TOUS_LES_AGENTS, "Parc"),
    Entree("page-remises", "Remises", "/remises", TOUS_LES_AGENTS, "Parc", "signature"),
    Entree("page-statistiques", "Rapports et statistiques", "/statistiques", TOUS_LES_AGENTS, "Parc", "chiffres export"),
    Entree("page-utilisateurs", "Salariés", "/utilisateurs", TOUS_LES_AGENTS, "Personnes", "utilisateur utilisateurs arrivee arrivees"),
    Entree("page-entites", "Entités", "/entites", TOUS_LES_AGENTS, "Personnes", "filiale site"),
    Entree("page-acces", "Accès et revues", "/acces", TOUS_LES_AGENTS, "Personnes", "application revue, applications, revues"),
    Entree("page-sorties", "Départs", "/sorties", TOUS_LES_AGENTS, "Personnes", "sortie sorties depart restitution"),
    Entree("page-chartes", "Chartes", "/chartes", TOUS_LES_AGENTS, "Personnes"),
    Entree("page-tickets", "Tickets", "/tickets", INFORMATIQUE, "Support", "support incident demande"),
    Entree("page-vulnerabilites", "Vulnérabilités", "/vulnerabilites", INFORMATIQUE, "Cybersécurité", "cert-fr avis cve veille securite"),
    Entree("page-fuites-fournisseurs", "Fuites fournisseurs", "/fuites-fournisseurs", INFORMATIQUE, "Cybersécurité", "fuites fournisseurs frenchbreaches veille rss"),
    Entree("page-correctifs", "Correctifs", "/correctifs", INFORMATIQUE, "Cybersécurité", "patch securite echeance"),
    Entree("page-parametres", "Paramétrage", "/parametres", INFORMATIQUE, "Administration", "reglages parametres"),
    Entree("page-comptes", "Comptes", "/comptes", INFORMATIQUE, "Administration", "jeton api"),
    Entree("page-rgpd", "RGPD", "/rgpd", INFORMATIQUE, "Administration", "conservation purge"),
    Entree("page-import", "Import", "/import", INFORMATIQUE, "Administration", "csv edr synchroniser"),
    Entree("page-journal", "Journal d'audit", "/journal", INFORMATIQUE, "Administration", "audit trace"),
    Entree("page-stockage", "Stockage et sauvegarde", "/stockage", INFORMATIQUE, "Administration", "documents pdf"),
    Entree("page-compte", "Mon compte", "/compte", TOUS_LES_AGENTS, mots="profil mot de passe raccourcis theme"),
)

# Actions : memes droits d'ecriture que le serveur applique sur les routes visees (frontend/src/auth.jsx canWrite).
ACTIONS = (
    Entree("action-ticket", "Créer un ticket", "/tickets?nouveau=1", INFORMATIQUE, mots="nouveau incident"),
    Entree("action-materiel", "Ajouter du matériel", "/materiel", INFORMATIQUE, mots="nouveau actif"),
    Entree("action-salarie", "Ajouter un salarié", "/utilisateurs", RH_ET_INFORMATIQUE, mots="nouveau arrivee embauche"),
    Entree("action-remise", "Créer une remise", "/remises", INFORMATIQUE, mots="nouvelle signature"),
    Entree("action-depart", "Déclarer un départ", "/sorties", RH_ET_INFORMATIQUE, mots="sortie"),
    Entree("action-import", "Importer un fichier", "/import", INFORMATIQUE, mots="csv"),
)

MAX_PAGES = 8


def _correspond(termes: list[str], entree: Entree) -> bool:
    meule = fold(f"{entree.libelle} {entree.section} {entree.mots}")
    return all(t in meule for t in termes)


def _forme(entree: Entree) -> dict:
    return {"cle": entree.cle, "libelle": entree.libelle, "vers": entree.vers, "section": entree.section}


def entrees_autorisees(role: str, termes: list[str]) -> dict:
    """Pages et actions que ce role peut utiliser, filtrees par les termes (tous exiges, casse et accents ignores)."""
    def garder(entree: Entree) -> bool:
        return role in entree.roles and (not termes or _correspond(termes, entree))

    return {
        "pages": [_forme(e) for e in PAGES if garder(e)][:MAX_PAGES],
        "actions": [_forme(e) for e in ACTIONS if garder(e)],
    }
