# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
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

"""Reglages globaux des durees de previsions, statistiques et renouvellements (lot 6).

Lecture tolerante (valeur absente, illisible ou hors bornes : repli au defaut, jamais 500).
Les plafonds absolus de protection du serveur restent dans le code et ne sont jamais depasses par un reglage.
"""
from fastapi import HTTPException
from sqlmodel import Session

from . import appsettings


# A23 : periode maximale des previsions.
PREVISIONS_MAX_KEY = "previsions_max_mois"
PREVISIONS_MAX_DEFAUT = 60
PREVISIONS_MAX_MIN = 12
PREVISIONS_MAX_MAX = 120
PREVISIONS_MAX_ABSOLU = 240   # protection serveur : liste mensuelle et exports bornes

# A24 : fenetre par defaut des statistiques et previsions sans dates.
FENETRE_DEFAUT_KEY = "previsions_fenetre_defaut_mois"
FENETRE_DEFAUT_DEFAUT = 12
FENETRE_DEFAUT_MIN = 1
FENETRE_DEFAUT_MAX = 60

# A26 : echeance maximale de renouvellement a la saisie.
ECHEANCE_MAX_KEY = "renouvellement_echeance_max_mois"
ECHEANCE_MAX_DEFAUT = 60
ECHEANCE_MAX_MIN = 12
ECHEANCE_MAX_MAX = 120
ECHEANCE_ABSOLU_MOIS = 240    # protection serveur : aucune date au-dela de 20 ans

# A27 : horizon par defaut et maximal de la liste des renouvellements.
HORIZON_DEFAUT_KEY = "renouvellement_horizon_defaut_mois"
HORIZON_DEFAUT_DEFAUT = 3
HORIZON_DEFAUT_MIN = 1
HORIZON_DEFAUT_MAX = 12

HORIZON_MAX_KEY = "renouvellement_horizon_max_mois"
HORIZON_MAX_DEFAUT = 24
HORIZON_MAX_MIN = 12
HORIZON_MAX_MAX = 60
HORIZON_ABSOLU_MOIS = 120     # protection serveur : lecture de liste bornee

MSG_PREVISIONS_MAX_HORS_BORNES = "Période maximale des prévisions hors bornes (12 à 120 mois)"
MSG_FENETRE_DEFAUT_HORS_BORNES = "Fenêtre par défaut des prévisions et statistiques hors bornes (1 à 60 mois)"
MSG_ECHEANCE_MAX_HORS_BORNES = "Échéance maximale de renouvellement hors bornes (12 à 120 mois)"
MSG_HORIZON_DEFAUT_HORS_BORNES = "Horizon par défaut des renouvellements hors bornes (1 à 12 mois)"
MSG_HORIZON_MAX_HORS_BORNES = "Horizon maximal des renouvellements hors bornes (12 à 60 mois)"


def _lire(session: Session | None, cle: str, defaut: int, minimum: int, maximum: int) -> int:
    valeur = appsettings.get(session, cle) if session is not None else None
    return appsettings.lire_entier(valeur, defaut, minimum, maximum, illisible=defaut)


def lire_previsions_max_mois(session: Session | None) -> int:
    return min(_lire(session, PREVISIONS_MAX_KEY, PREVISIONS_MAX_DEFAUT, PREVISIONS_MAX_MIN,
                      PREVISIONS_MAX_MAX), PREVISIONS_MAX_ABSOLU)


def lire_fenetre_defaut_mois(session: Session | None) -> int:
    return _lire(session, FENETRE_DEFAUT_KEY, FENETRE_DEFAUT_DEFAUT, FENETRE_DEFAUT_MIN, FENETRE_DEFAUT_MAX)


def lire_echeance_max_mois(session: Session | None) -> int:
    return min(_lire(session, ECHEANCE_MAX_KEY, ECHEANCE_MAX_DEFAUT, ECHEANCE_MAX_MIN, ECHEANCE_MAX_MAX),
               ECHEANCE_ABSOLU_MOIS)


def lire_horizon_defaut_mois(session: Session | None) -> int:
    return _lire(session, HORIZON_DEFAUT_KEY, HORIZON_DEFAUT_DEFAUT, HORIZON_DEFAUT_MIN, HORIZON_DEFAUT_MAX)


def lire_horizon_max_mois(session: Session | None) -> int:
    return min(_lire(session, HORIZON_MAX_KEY, HORIZON_MAX_DEFAUT, HORIZON_MAX_MIN, HORIZON_MAX_MAX),
               HORIZON_ABSOLU_MOIS)


def lire_horizon_renouvellement(session: Session | None) -> tuple[int, int]:
    maximum = lire_horizon_max_mois(session)
    defaut = min(lire_horizon_defaut_mois(session), maximum)
    return defaut, maximum


def bornes_previsions() -> dict:
    return {
        "previsions_max_mois": {"min": PREVISIONS_MAX_MIN, "max": PREVISIONS_MAX_MAX, "defaut": PREVISIONS_MAX_DEFAUT},
        "fenetre_defaut_mois": {"min": FENETRE_DEFAUT_MIN, "max": FENETRE_DEFAUT_MAX, "defaut": FENETRE_DEFAUT_DEFAUT},
    }


def bornes_renouvellements() -> dict:
    return {
        "echeance_max_mois": {"min": ECHEANCE_MAX_MIN, "max": ECHEANCE_MAX_MAX, "defaut": ECHEANCE_MAX_DEFAUT},
        "horizon_defaut_mois": {"min": HORIZON_DEFAUT_MIN, "max": HORIZON_DEFAUT_MAX, "defaut": HORIZON_DEFAUT_DEFAUT},
        "horizon_max_mois": {"min": HORIZON_MAX_MIN, "max": HORIZON_MAX_MAX, "defaut": HORIZON_MAX_DEFAUT},
    }


def reglages_previsions(session: Session | None) -> dict:
    return {
        "previsions_max_mois": lire_previsions_max_mois(session),
        "fenetre_defaut_mois": lire_fenetre_defaut_mois(session),
        "bornes": bornes_previsions(),
    }


def reglages_renouvellements(session: Session | None) -> dict:
    defaut, maximum = lire_horizon_renouvellement(session)
    return {
        "echeance_max_mois": lire_echeance_max_mois(session),
        "horizon_defaut_mois": defaut,
        "horizon_max_mois": maximum,
        "bornes": bornes_renouvellements(),
    }


def valider_previsions(previsions_max_mois: object, fenetre_defaut_mois: object) -> tuple[int, int]:
    from .arrivees import Refus

    if (isinstance(previsions_max_mois, bool) or not isinstance(previsions_max_mois, int)
            or not PREVISIONS_MAX_MIN <= previsions_max_mois <= PREVISIONS_MAX_MAX):
        raise Refus(422, MSG_PREVISIONS_MAX_HORS_BORNES)
    if (isinstance(fenetre_defaut_mois, bool) or not isinstance(fenetre_defaut_mois, int)
            or not FENETRE_DEFAUT_MIN <= fenetre_defaut_mois <= FENETRE_DEFAUT_MAX):
        raise Refus(422, MSG_FENETRE_DEFAUT_HORS_BORNES)
    if fenetre_defaut_mois > previsions_max_mois:
        raise Refus(422, f"La fenêtre par défaut ({fenetre_defaut_mois} mois) ne peut pas dépasser "
                         f"le maximum des prévisions ({previsions_max_mois} mois)")
    return previsions_max_mois, fenetre_defaut_mois


def valider_renouvellements(echeance_max_mois: object, horizon_defaut_mois: object,
                            horizon_max_mois: object) -> tuple[int, int, int]:
    from .arrivees import Refus

    if (isinstance(echeance_max_mois, bool) or not isinstance(echeance_max_mois, int)
            or not ECHEANCE_MAX_MIN <= echeance_max_mois <= ECHEANCE_MAX_MAX):
        raise Refus(422, MSG_ECHEANCE_MAX_HORS_BORNES)
    if (isinstance(horizon_defaut_mois, bool) or not isinstance(horizon_defaut_mois, int)
            or not HORIZON_DEFAUT_MIN <= horizon_defaut_mois <= HORIZON_DEFAUT_MAX):
        raise Refus(422, MSG_HORIZON_DEFAUT_HORS_BORNES)
    if (isinstance(horizon_max_mois, bool) or not isinstance(horizon_max_mois, int)
            or not HORIZON_MAX_MIN <= horizon_max_mois <= HORIZON_MAX_MAX):
        raise Refus(422, MSG_HORIZON_MAX_HORS_BORNES)
    if horizon_defaut_mois > horizon_max_mois:
        raise Refus(422, f"L'horizon par défaut ({horizon_defaut_mois} mois) ne peut pas dépasser "
                         f"le maximum des renouvellements ({horizon_max_mois} mois)")
    return echeance_max_mois, horizon_defaut_mois, horizon_max_mois


def verifier_horizon(horizon_mois: object, maximum: int) -> int:
    if (isinstance(horizon_mois, bool) or not isinstance(horizon_mois, int)
            or horizon_mois < 0 or horizon_mois > maximum):
        raise HTTPException(422, f"Horizon de renouvellement hors bornes (0 à {maximum} mois)")
    return horizon_mois
