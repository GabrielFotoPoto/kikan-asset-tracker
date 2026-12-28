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

"""Regles du report (ou de l'avancement) de l'echeance de renouvellement d'un materiel, sans base de donnees (lot 0d-5) :
communes a l'interface (routers/renouvellements.py, par echeance_service) et a l'API /v1 (echeance_api.py), testees par
backend/tests/test_echeance_regles.py.

L'informatique est seule a decider du renouvellement : l'echeance n'est qu'un repere. Seul le materiel en stock ou affecte est
concerne : un materiel rendu ou reforme n'est plus a renouveler. Codes : 403 (profil), 409 (etat), 400 (donnee : l'API /v1
repond 422 avec le meme message).
"""
import calendar
from datetime import date

from . import durees_reglages

PROFIL_OUTIL = "outil"
PROFILS_REPORT = ("informatique",)   # comme l'ecran Renouvellements ; un jeton outil ne reporte pas
A_RENOUVELER = ("stock", "affecte")
HORIZON_MAX_MOIS = durees_reglages.ECHEANCE_MAX_DEFAUT   # une nouvelle echeance au-dela de 5 ans par defaut
DONNEE_INVALIDE = 400

REPORT_HUMAIN = ("Le report d'une échéance de renouvellement est réservé à l'informatique : dans l'interface, ou par un "
                 "assistant dont la personne valide la demande")
PLUS_A_RENOUVELER = "Ce matériel n'est plus à renouveler (rendu ou réformé)"
DANS_LE_PASSE = "La nouvelle échéance ne peut pas être dans le passé"
TROP_LOIN = f"La nouvelle échéance ne peut pas dépasser {HORIZON_MAX_MOIS // 12} ans"
DEJA_CETTE_ECHEANCE = "Cette échéance est déjà celle du matériel"


def ajouter_mois(jour: date, n: int) -> date:
    """Meme jour n mois plus tard (dernier jour du mois s'il n'existe pas : 31 janvier + 1 mois = 28 ou 29 fevrier)."""
    index = jour.year * 12 + jour.month - 1 + n
    annee, mois = index // 12, index % 12 + 1
    return date(annee, mois, min(jour.day, calendar.monthrange(annee, mois)[1]))


def echeance_max(aujourd_hui: date, max_mois: int | None = None) -> date:
    return ajouter_mois(aujourd_hui, HORIZON_MAX_MOIS if max_mois is None else max_mois)


def _message_trop_loin(max_mois: int) -> str:
    if max_mois == HORIZON_MAX_MOIS:
        return TROP_LOIN
    return f"La nouvelle échéance ne peut pas dépasser {max_mois} mois"


def est_refus_saisie(message: str | None) -> bool:
    """Vrai si `message` est un refus de saisie d'echeance (passee ou au-dela du maximum regle)."""
    if message == DANS_LE_PASSE:
        return True
    return any(message == _message_trop_loin(max_mois)
               for max_mois in range(1, durees_reglages.ECHEANCE_MAX_MAX + 1))


def refus_saisie(nouvelle: date | None, aujourd_hui: date, max_mois: int | None = None) -> tuple[int, str] | None:
    """Echeance saisie (report, ou creation d'un materiel par /v1) : ni passee, ni au-dela du maximum regle."""
    maximum = HORIZON_MAX_MOIS if max_mois is None else max_mois
    if nouvelle is not None and nouvelle < aujourd_hui:
        return DONNEE_INVALIDE, DANS_LE_PASSE
    if nouvelle is not None and nouvelle > echeance_max(aujourd_hui, maximum):
        return DONNEE_INVALIDE, _message_trop_loin(maximum)
    return None


def refus_report(statut: str | None, ancienne: date | None, nouvelle: date | None, aujourd_hui: date,
                 profil: str | None, max_mois: int | None = None) -> tuple[int, str] | None:
    """(code HTTP, message) du refus, ou None si le report est permis. statut None : materiel pas encore lu (seul le profil
    est controle). nouvelle None : plus aucun renouvellement prevu (ecran, ou assistant sous carte avec motif)."""
    if profil not in PROFILS_REPORT:   # refus par defaut, jeton outil compris
        return 403, REPORT_HUMAIN
    if statut is None:
        return None
    if statut not in A_RENOUVELER:
        return 409, PLUS_A_RENOUVELER
    saisie = refus_saisie(nouvelle, aujourd_hui, max_mois)
    if saisie:
        return saisie
    if nouvelle == ancienne:
        return 409, DEJA_CETTE_ECHEANCE
    return None
