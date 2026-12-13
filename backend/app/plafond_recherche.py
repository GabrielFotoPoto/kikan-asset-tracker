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
KIKAN_RECHERCHES_MAX_PAR_HEURE (3000), 0 = desactive. Le plafond s'applique apres toute verification de droit ou de portee : un compte sans droit ou hors perimetre
recoit toujours son refus habituel (403, 404), jamais un 429. Verifier et compter sont une seule operation sous un meme verrou.
"""
import threading
import time

from fastapi import Depends, HTTPException

from . import anti_flood
from .auth import get_current_account
from .models import Account

TROP_DE_RECHERCHES = "Trop de recherches : réessayez dans quelques instants"
ACTION_JOURNAL = "recherche_plafond"
FENETRE_MINUTE = 60
FENETRE_HEURE = 3600
_PURGE_INTERVALLE = 60  # secondes entre deux balayages des comptes inactifs

_verrou = threading.Lock()
_horodatages: dict[str, list[float]] = {}  # une entree par compte : jamais de compteur global
_derniere_purge = [0.0]


def _maintenant() -> float:
    return time.time()


def reinitialiser() -> None:
    """Vide les compteurs (tests)."""
    with _verrou:
        _horodatages.clear()
        _derniere_purge[0] = 0.0


def nombre_comptes_suivis() -> int:
    with _verrou:
        return len(_horodatages)


def _seuils() -> list[tuple[int, int]]:
    """(fenetre en secondes, plafond) des limites actives, plafonds lus a chaque appel (0 = desactive)."""
    seuils = [(FENETRE_MINUTE, anti_flood.reglage("recherches_minute")), (FENETRE_HEURE, anti_flood.reglage("recherches_heure"))]
    return [(fenetre, plafond) for fenetre, plafond in seuils if plafond > 0]


def _purger(instant: float) -> None:
    """Retire les horodatages de plus d'une heure et les comptes devenus vides ; appele sous le verrou, au plus une fois par minute."""
    if instant - _derniere_purge[0] < _PURGE_INTERVALLE:
        return
    _derniere_purge[0] = instant
    for cle in list(_horodatages):
        recents = [t for t in _horodatages[cle] if instant - t < FENETRE_HEURE]
        if recents:
            _horodatages[cle] = recents
        else:
            del _horodatages[cle]


def _tenter(cle: str, instant: float) -> int:
    """Verifie et compte en une seule operation atomique : renvoie 0 (compte) ou les secondes a attendre (refus, rien n'est compte)."""
    seuils = _seuils()
    with _verrou:
        _purger(instant)
        recents = [t for t in _horodatages.get(cle, ()) if instant - t < FENETRE_HEURE]
        attente = 0
        for fenetre, plafond in seuils:
            dans_la_fenetre = [t for t in recents if instant - t < fenetre]
            if len(dans_la_fenetre) >= plafond:
                attente = max(attente, int(fenetre - (instant - dans_la_fenetre[-plafond])) + 1)
        if attente:
            if recents:
                _horodatages[cle] = recents
            else:
                _horodatages.pop(cle, None)
            return attente
        if seuils:
            _horodatages[cle] = recents + [instant]
        return 0


def appliquer_plafond(account: Account) -> None:
    """Refuse en 429 (Retry-After) au-dela du plafond du compte ; sinon compte la recherche.

    A appeler apres toute verification de droit et de portee (garde de role, revue visible...)."""
    cle = str(account.id)
    attente = _tenter(cle, _maintenant())
    if attente:
        cible = f"compte#{cle}"
        anti_flood.tracer_plafond(ACTION_JOURNAL, cible, "plafond de recherches atteint", acteur=cible)
        raise HTTPException(429, TROP_DE_RECHERCHES, headers={"Retry-After": str(attente)})


def plafond_recherche(account: Account = Depends(get_current_account)) -> None:
    """Dependance FastAPI : a placer apres la garde de role de la route."""
    appliquer_plafond(account)
