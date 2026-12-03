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

"""Routes internes de l'accueil et des compteurs de menu (session navigateur uniquement).

Le portail salarie (role demandeur) n'y a pas acces : sa liste blanche dans auth.py le refuse (403 journalise) ;
tout autre role hors ROLES_ACCUEIL recoit 404.
"""
from fastapi import APIRouter, Depends
from sqlmodel import Session

from ..accueil_service import compteurs_accueil, tableau_de_bord_accueil
from ..auth import require_roles_or_404
from ..db import get_session
from ..models import Account
from ..scope import Scope, scope_dep

# Roles admis sur /accueil et /accueil/compteurs (minimisation par cle selon le role).
ROLES_ACCUEIL = ("informatique", "rh", "lecture")

router = APIRouter(prefix="/accueil", tags=["accueil"])


@router.get("")
def lire_accueil(
    account: Account = Depends(require_roles_or_404(*ROLES_ACCUEIL)),
    session: Session = Depends(get_session),
    scope: Scope = Depends(scope_dep),
):
    """Page Aujourd'hui agregee (audit UX E9, lot 1) : comptages SQL et departs bornes a 50 lignes, minimises par role."""
    role = getattr(account.role, "value", account.role)
    return tableau_de_bord_accueil(session, scope, role)


@router.get("/compteurs")
def lire_compteurs(
    account: Account = Depends(require_roles_or_404(*ROLES_ACCUEIL)),
    session: Session = Depends(get_session),
    scope: Scope = Depends(scope_dep),
):
    """Compteurs legers des badges du menu, filtres par portee et minimises par role.

    `informatique` recoit `besoins`, `retard`, `arrivees` et `departs` ;
    `rh` recoit `arrivees` et `departs` (`besoins` et `retard` absents) ;
    `lecture` recoit `besoins` seul (`retard`, `arrivees` et `departs` absents).
    """
    role = getattr(account.role, "value", account.role)
    return compteurs_accueil(session, scope, role)
