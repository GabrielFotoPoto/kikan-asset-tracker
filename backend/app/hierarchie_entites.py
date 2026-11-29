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

"""Hierarchie des entites : controle de l'entite parente, commun a la creation et a la modification a l'ecran et a l'import
(fonction pure : la recherche d'une entite par son code est fournie par l'appelant)."""
from collections.abc import Callable
from typing import Protocol


class EntiteHierarchie(Protocol):
    id: int | None
    code: str
    code_parent: str | None


PROPRE_PARENT = "Une entite ne peut pas etre son propre parent"
BOUCLE = "Cette parente creerait une boucle dans la hierarchie des entites"


def motif_parent_invalide(
    code: str, code_parent: str | None, own_id: int | None, par_code: Callable[[str], EntiteHierarchie | None],
) -> str | None:
    """Motif de refus si l'entite parente n'existe pas ou cree une boucle, sinon None.

    own_id : id de l'entite modifiee (None a la creation). La boucle est aussi reconnue a son code : une entite existante
    peut deja designer comme parent un code encore inconnu (donnees anciennes) ; creer ce code sous elle fermerait la boucle."""
    if not code_parent:
        return None
    if code_parent == code:
        return PROPRE_PARENT
    current = par_code(code_parent)
    if current is None:
        return f"Entite parente inconnue : {code_parent}"
    seen: set[int | None] = set()
    while current is not None and current.id not in seen:
        if current.code_parent == code or (own_id is not None and current.id == own_id):
            return BOUCLE
        seen.add(current.id)
        current = par_code(current.code_parent) if current.code_parent else None
    return None
