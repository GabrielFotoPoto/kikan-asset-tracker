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

"""Acces simple a la table des reglages (cle / valeur texte)."""
import re

from sqlmodel import Session, select

from .models import Setting


def get(session: Session, key: str, default: str | None = None) -> str | None:
    row = session.get(Setting, key)
    return row.value if row is not None and row.value is not None else default


def verrouiller(session: Session, cles) -> list[Setting]:
    """Verrouille les lignes existantes de `setting` par cle croissante et rafraichit le cache de session."""
    return list(
        session.exec(
            select(Setting).where(Setting.key.in_(cles)).order_by(Setting.key).with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )


def put(session: Session, key: str, value: str | None) -> None:
    row = session.get(Setting, key)
    if row is None:
        row = Setting(key=key, value=value)
    else:
        row.value = value
    session.add(row)


def lire_entier(valeur: str | None, defaut: int, minimum: int, maximum: int, *,
                illisible: int | None = None) -> int:
    """Lit un entier decimal borne d'un reglage, sans jamais lever sur une valeur corrompue.

    Absent (None) : defaut. Valeur illisible (non numerique, negative, vide, trop longue) ou hors bornes :
    `illisible` s'il est fourni, sinon le defaut pour une valeur illisible et la borne la plus proche pour un nombre
    hors bornes. Une valeur valide garde son resultat d'origine."""
    if valeur is None:
        return defaut
    if not isinstance(valeur, str) or not re.fullmatch(r"[0-9]{1,9}", valeur):
        return defaut if illisible is None else illisible
    nombre = int(valeur)
    if minimum <= nombre <= maximum:
        return nombre
    if illisible is not None:
        return illisible
    return max(minimum, min(maximum, nombre))
