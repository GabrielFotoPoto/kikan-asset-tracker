# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Plafond de recherches par compte (lot 3a).

Risque couvert : enumeration de l'annuaire et du parc par un compte legitime ou vole (deux caracteres suffisent a lancer une
recherche), et charge. Un compteur unique par compte, partage par les cinq routes de recherche de l'interface (palette Ctrl K
et formulaire de ticket, recherche de tickets, lignes de revue, marques et modeles du catalogue). Les imports (GLPI, CSV, XLSX,
/v1) n'appellent aucune de ces routes et ne sont jamais comptes : le plafond ne les penalise pas.

Fenetre glissante en memoire (un seul worker uvicorn livre : compteur exact, remis a zero au redemarrage). La cle est
l'identifiant du compte, jamais le terme cherche. Seuils : KIKAN_RECHERCHES_MAX_PAR_MINUTE (300) et
KIKAN_RECHERCHES_MAX_PAR_HEURE (3000), 0 = desactive. La dependance s'execute apres la garde de role : un compte sans droit
recoit toujours son refus habituel, jamais un 429.
"""
import time

from fastapi import Depends, HTTPException

from . import anti_flood
from .auth import LoginLimiter, get_current_account
from .models import Account

TROP_DE_RECHERCHES = "Trop de recherches : réessayez dans quelques instants"
ACTION_JOURNAL = "recherche_plafond"
_IP_UNIQUE = "-"  # LoginLimiter compte par couple (adresse, nom) : le compteur ici est par compte seul

_par_minute = LoginLimiter(max_per_account=300, max_per_ip=10**9, window=60)
_par_heure = LoginLimiter(max_per_account=3000, max_per_ip=10**9, window=3600)


def _maintenant() -> float:
    return time.time()


def reinitialiser() -> None:
    """Vide les compteurs (tests)."""
    for limiteur in (_par_minute, _par_heure):
        with limiteur._lock:
            limiteur._fails.clear()


def _limiteurs_actifs() -> list[LoginLimiter]:
    """Limiteurs dont le plafond est active, avec leur seuil du moment (lu a chaque appel)."""
    actifs = []
    for limiteur, reglage in ((_par_minute, "recherches_minute"), (_par_heure, "recherches_heure")):
        plafond = anti_flood.reglage(reglage)
        if plafond > 0:
            limiteur.max_per_account = plafond
            actifs.append(limiteur)
    return actifs


def plafond_recherche(account: Account = Depends(get_current_account)) -> None:
    """Refuse en 429 (Retry-After) au-dela du plafond du compte ; sinon compte la recherche."""
    cle = str(account.id)
    instant = _maintenant()
    limiteurs = _limiteurs_actifs()
    attente = max((l.retry_after(_IP_UNIQUE, cle, now=instant) for l in limiteurs), default=0)
    if attente:
        cible = f"compte#{cle}"
        anti_flood.tracer_plafond(ACTION_JOURNAL, cible, "plafond de recherches atteint", acteur=cible)
        raise HTTPException(429, TROP_DE_RECHERCHES, headers={"Retry-After": str(attente)})
    for limiteur in limiteurs:
        limiteur.fail(_IP_UNIQUE, cle, now=instant)
