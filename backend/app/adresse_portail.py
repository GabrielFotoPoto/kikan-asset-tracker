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

"""Compte du portail salarie : la fiche porte l'adresse, `accounts.email` celle que l'informatique a confirmee."""
from sqlmodel import Session

from .models import Account, User


def _normale(adresse: str | None) -> str:
    return (adresse or "").strip().lower()


def meme_adresse(une: str | None, autre: str | None) -> bool:
    """Casse et espaces ignores ; deux valeurs vides sont identiques."""
    return _normale(une) == _normale(autre)


def adresse_fiche(session: Session, compte: Account) -> str:
    """Adresse actuelle de la fiche du salarie, relue en base ; vide sans fiche ou sans adresse."""
    fiche = session.get(User, compte.user_id, populate_existing=True) if compte.user_id is not None else None
    return (fiche.email or "").strip() if fiche else ""
