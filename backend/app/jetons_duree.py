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
"""Duree de vie des jetons d'API (outil et assistant) : 365 jours au plus apres la creation.

Duree maximale validee par le DPO du projet le 01/12/2026 (registre des traitements, fiche T-06). Fonctions pures :
la route de creation (routers/integrations.py), la garde du modele (models.py, toute ecriture d'un ApiToken) et la
migration 0037 (jetons existants) appliquent la meme regle. Prolonger un jeton = en creer un nouveau.
"""
from datetime import date, datetime, timedelta

DUREE_MAX_JOURS = 365
DUREE_PAR_DEFAUT_JOURS = 90
# Migration 0037 : un jeton existant qui depasse la borne garde au moins ce delai, pour ne pas couper net une integration.
DELAI_GRACE_JOURS = 30
DUREE_HORS_BORNES = f"Durée de validité : 1 à {DUREE_MAX_JOURS} jours"


class EcheanceInterdite(ValueError):
    """Echeance d'un jeton au-dela de la duree maximale."""


def _jour_de_creation(cree_le: datetime) -> date:
    """Jour de l'organisation de l'instant de creation (UTC naif) : meme jour que celui de la verification (#542, #489)."""
    from . import docname   # import tardif : docname importe models, qui importe ce module
    return docname.jour_local(cree_le)


def message_hors_bornes(max_jours: int = DUREE_MAX_JOURS) -> str:
    return f"Durée de validité : 1 à {max_jours} jours"


def echeance_max(cree_le: datetime, max_jours: int = DUREE_MAX_JOURS) -> date:
    return _jour_de_creation(cree_le) + timedelta(days=max_jours)


def duree_valide(jours: object, max_jours: int = DUREE_MAX_JOURS) -> bool:
    return isinstance(jours, int) and not isinstance(jours, bool) and 1 <= jours <= max_jours


def echeance(cree_le: datetime, jours: object, max_jours: int = DUREE_MAX_JOURS) -> date:
    """Echeance (jour de l'organisation) d'un jeton cree a cree_le pour `jours` jours, ou EcheanceInterdite hors de 1 a max_jours."""
    if not duree_valide(jours, max_jours=max_jours):
        raise EcheanceInterdite(message_hors_bornes(max_jours))
    return _jour_de_creation(cree_le) + timedelta(days=jours)


def echeance_acceptable(cree_le: datetime, nouvelle: date, ancienne: date | None = None) -> bool:
    """A la creation (ancienne None), l'echeance ne depasse pas la borne. A la modification, elle peut aussi rester
    sous l'ancienne : raccourcir un jeton laisse en delai de grace par la migration 0037 reste possible."""
    return nouvelle <= echeance_max(cree_le) or (ancienne is not None and nouvelle <= ancienne)


def echeance_migree(cree_le: datetime, expire_le: date, aujourdhui: date) -> date | None:
    """Nouvelle echeance d'un jeton existant (migration 0037) : max(creation + 365 j, aujourd'hui + 30 j), jamais plus
    tard que l'echeance actuelle. None si rien ne change (jeton sous la borne, deja expire ou proche de son terme)."""
    borne = echeance_max(cree_le)
    if expire_le <= borne:
        return None
    cible = max(borne, aujourdhui + timedelta(days=DELAI_GRACE_JOURS))
    return cible if cible < expire_le else None
