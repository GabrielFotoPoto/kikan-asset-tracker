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

"""Palette de commande (Ctrl K) : pages, actions et recherche, filtrees cote serveur selon le role et la portee du compte.

Route interne de l'interface. La recherche est aussi disponible via /v1/recherche. POST et non GET : le terme cherche
(souvent un nom ou un matricule) voyage dans le corps de la requete, jamais dans l'URL ni dans les journaux d'acces.
Le portail salarie (role demandeur) n'a pas de palette : sa liste blanche le refuse (404 journalise, auth.py) ; tout autre
role hors TOUS_LES_AGENTS recoit 404.
"""
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session

from ..asset_catalog import fold
from ..auth import require_roles_or_404
from ..db import get_session
from ..models import Account
from ..plafond_recherche import plafond_recherche
from ..palette_registre import TOUS_LES_AGENTS, entrees_autorisees
from ..recherche import rechercher, rechercher_pour_choisir, termes_de
from ..scope import Scope, scope_dep

router = APIRouter(prefix="/palette", tags=["palette"])


class DemandePalette(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str = Field(default="", max_length=80)
    limit: int = Field(default=5, ge=1, le=10)
    # Recherche pour choisir (formulaire de ticket) : seuls ces groupes sont cherches et renvoyes, sans pages, actions ni tickets.
    groupes: list[Literal["utilisateurs", "materiel"]] | None = Field(default=None, min_length=1, max_length=2)


@router.post("")
def palette(
    demande: DemandePalette,
    account: Account = Depends(require_roles_or_404(*TOUS_LES_AGENTS)),
    _plafond: None = Depends(plafond_recherche),  # apres la garde de role : un compte sans droit garde son 404
    session: Session = Depends(get_session),
    scope: Scope = Depends(scope_dep),
):
    if demande.groupes is not None:
        return {"resultats": rechercher_pour_choisir(session, scope, termes_de(demande.q), demande.limit, set(demande.groupes))}
    role = getattr(account.role, "value", account.role)
    termes = [t for t in fold(demande.q).split(" ") if t]  # les pages se filtrent des la premiere lettre
    return {
        **entrees_autorisees(role, termes),
        "resultats": rechercher(session, scope, role, termes_de(demande.q), demande.limit),
    }
