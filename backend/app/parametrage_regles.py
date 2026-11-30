# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Regles pures du parametrage et des referentiels en ecriture (lot 1a), sans base de donnees.

Toutes les ecritures de parametrage via /v1 sont reservees a l'informatique sous confirmation humaine prouvee (0c) :
un jeton outil (PROFIL_OUTIL) et les autres roles recoivent 403. Les validations de forme (noms, gammes, couts,
fusions) sont partagees entre les services et testees par backend/tests/test_parametrage_regles.py.
"""
import re
from decimal import Decimal

PROFIL_OUTIL = "outil"
PROFILS_ADMIN = ("informatique",)

LISTES_SOUPLES = ("types", "services", "categories-besoin")
CATALOGUES_FUSION = ("marques", "modeles")
MAX_NOM = 100
MAX_GAMMES = 10
MAX_GAMME_LEN = 40
MAX_SOURCES_FUSION = 200
MAX_MONTANT = Decimal("1000000")

ECRITURE_HUMAINE = (
    "Le paramétrage est réservé à l'informatique : dans l'interface, ou par un assistant dont la personne valide la demande"
)
PORTEE_GLOBALE_REQUISE = "Le paramétrage global exige un jeton de portée globale"
NOM_OBLIGATOIRE = "Le nom est obligatoire"
GAMME_TROP_LONGUE = f"Une gamme ne peut pas dépasser {MAX_GAMME_LEN} caractères"
COUT_EXCEPTION_INCOMPLETE = "Une exception vise un modèle précis : indiquez la marque et le modèle (ou ni l'un ni l'autre)"
COUT_MONTANT_INVALIDE = "Le montant doit être compris entre 0 et 1 000 000 €"
FUSION_SANS_SOURCES = "Aucune valeur à fusionner"
FUSION_MARQUE_OBLIGATOIRE = "La marque est obligatoire pour fusionner des modèles"
LISTE_INCONNUE = "Liste de paramétrage inconnue"


def refus_admin(profil: str | None, *, portee_globale: bool = True) -> tuple[int, str] | None:
    """Controle profil et portee globale : 403 pour tout profil hors informatique (jeton outil inclus) ou portee limitee."""
    if profil not in PROFILS_ADMIN:
        return 403, ECRITURE_HUMAINE
    if not portee_globale:
        return 403, PORTEE_GLOBALE_REQUISE
    return None


def nettoyer_nom(valeur: str | None, limite: int = MAX_NOM) -> tuple[str | None, tuple[int, str] | None]:
    """Reduit les espaces multiples et verifie que le nom n'est pas vide ni trop long."""
    nom = re.sub(r"\s+", " ", (valeur or "")).strip()
    if not nom:
        return None, (422, NOM_OBLIGATOIRE)
    if len(nom) > limite:
        return None, (422, f"Le nom ne peut pas dépasser {limite} caractères")
    return nom, None


def nettoyer_gammes(gammes: list[str] | None) -> tuple[list[str], tuple[int, str] | None]:
    """Nettoie, borne et dedoublonne (insensible a la casse) la liste des gammes d'une categorie de besoin."""
    if gammes is None:
        return [], None
    if len(gammes) > MAX_GAMMES:
        return [], (422, f"Au plus {MAX_GAMMES} gammes autorisées")
    propres: list[str] = []
    vus: set[str] = set()
    for brut in gammes:
        g = re.sub(r"[\x00-\x1f\x7f\s]+", " ", brut or "").strip()
        if not g:
            continue
        if len(g) > MAX_GAMME_LEN:
            return [], (422, GAMME_TROP_LONGUE)
        if g.lower() not in vus:
            vus.add(g.lower())
            propres.append(g)
    return propres, None


def valider_cout(marque: str | None, modele: str | None,
                 montant: Decimal) -> tuple[tuple[str | None, str | None, int] | None, tuple[int, str] | None]:
    """Valide une regle de cout de remplacement : marque et modele ensemble ou absents, montant 0..1 000 000, 2 decimales max."""
    m = re.sub(r"\s+", " ", marque or "").strip() or None
    mod = re.sub(r"\s+", " ", modele or "").strip() or None
    if bool(m) != bool(mod):
        return None, (422, COUT_EXCEPTION_INCOMPLETE)
    if not montant.is_finite() or montant < 0 or montant > MAX_MONTANT:
        return None, (422, COUT_MONTANT_INVALIDE)
    en_centimes = montant * 100
    if en_centimes != en_centimes.to_integral_value():
        return None, (422, "Le montant ne peut pas avoir plus de 2 décimales")
    return (m, mod, int(en_centimes)), None


def valider_fusion(catalogue: str, sources: list[str] | None, cible: str | None,
                   marque: str | None = None) -> tuple[tuple[list[str], str, str | None] | None, tuple[int, str] | None]:
    """Valide une demande de fusion de marques ou de modeles (memes regles que l'ecran)."""
    if catalogue not in CATALOGUES_FUSION:
        return None, (422, LISTE_INCONNUE)
    cible_propre, err = nettoyer_nom(cible)
    if err:
        return None, err
    uniques = sorted({s for s in (sources or []) if s and s.strip()})
    if not uniques:
        return None, (422, FUSION_SANS_SOURCES)
    if len(uniques) > MAX_SOURCES_FUSION:
        return None, (422, f"Au plus {MAX_SOURCES_FUSION} valeurs sources autorisées")
    if any(len(s) > MAX_NOM for s in uniques):
        return None, (422, f"Une valeur source ne peut pas dépasser {MAX_NOM} caractères")
    marque_propre = (marque or "").strip() or None
    if catalogue == "modeles" and not marque_propre:
        return None, (422, FUSION_MARQUE_OBLIGATOIRE)
    return (uniques, cible_propre, marque_propre), None
