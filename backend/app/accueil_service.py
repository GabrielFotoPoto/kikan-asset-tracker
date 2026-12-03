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

"""Agregats SQL legers pour l'accueil et les badges du menu (audit UX E9)."""
from datetime import date

from sqlalchemy import func
from sqlmodel import Session, select

from .docname import jour_local
from .echeance_regles import A_RENOUVELER
from .models import Asset, AssetStatus, Besoin, Role, User
from .scope import Scope

BESOINS_A_TRAITER = ("demande", "en_preparation")
STATUTS_A_RENOUVELER = tuple(AssetStatus(s) for s in A_RENOUVELER)


def compter_besoins(session: Session, scope: Scope) -> int:
    """Nombre de besoins a traiter (demande ou en_preparation) dans la portee du compte."""
    return int(session.exec(
        scope.users(
            select(func.count())
            .select_from(Besoin)
            .join(User, User.id == Besoin.user_id)
            .where(Besoin.statut.in_(BESOINS_A_TRAITER))
        )
    ).one())


def compter_retard(session: Session, scope: Scope, aujourd_hui: date | None = None) -> int:
    """Nombre de materiels a renouveler dont l'echeance est strictement depassee, dans la portee du compte."""
    jour = aujourd_hui or jour_local()
    return int(session.exec(
        scope.where(
            select(func.count())
            .select_from(Asset)
            .where(
                Asset.echeance_renouvellement.is_not(None),
                Asset.echeance_renouvellement < jour,
                Asset.statut.in_(STATUTS_A_RENOUVELER),
            ),
            Asset.entite_id,
        )
    ).one())


def compteurs_accueil(session: Session, scope: Scope, role: str, *, aujourd_hui: date | None = None) -> dict[str, int]:
    """Compteurs des badges du menu, calcules par count SQL dans la portee effective du compte.

    - `besoins` : renvoye aux roles `informatique` et `lecture` (absent pour `rh`).
    - `retard` : renvoye uniquement au role `informatique` (absent pour `rh` et `lecture`,
      comme `GET /renouvellements`, pour eviter un COUNT inutile et minimiser les donnees).
    """
    resultat: dict[str, int] = {}
    if role != Role.rh.value:
        resultat["besoins"] = compter_besoins(session, scope)
    if role == Role.informatique.value:
        resultat["retard"] = compter_retard(session, scope, aujourd_hui)
    return resultat
