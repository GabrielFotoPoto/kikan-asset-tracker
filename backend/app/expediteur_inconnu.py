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

"""Mail d'une adresse qui ne correspond a aucun salarie : le ticket est cree sans demandeur, a qualifier par l'informatique.

L'adresse n'est gardee qu'une fois, dans une note interne du ticket : visible de la seule informatique et effacee avec les
commentaires a l'anonymisation du ticket (tickets.anonymiser_ticket). Ni journal ni audit ne la citent.
"""
from __future__ import annotations

from sqlmodel import Session

from .models import TicketComment

_INTERDITS = frozenset('<>,;"\x00')


def normaliser_adresse(brut: str) -> str:
    """Minuscules, sauf pour un caractere non ASCII dont la minuscule est ASCII (signe Kelvin -> « k ») : il designerait sinon
    un autre expediteur que celui ecrit dans le mail."""
    return "".join(c if not c.isascii() and c.lower().isascii() else c.lower() for c in brut.strip())


def est_cherchable(adresse: str) -> bool:
    """Faux pour un caractere NUL ou un demi-code isole : PostgreSQL les refuse, la requete finirait en erreur 500."""
    return "\x00" not in adresse and not any("\ud800" <= c <= "\udfff" for c in adresse)


def est_une_adresse(adresse: str) -> bool:
    local, _, domaine = adresse.partition("@")
    return bool(local and domaine) and "@" not in domaine and not any(c.isspace() or c in _INTERDITS for c in adresse)


def noter(session: Session, ticket_id: int, adresse: str) -> None:
    """Note interne. Un caractere non ASCII ou invisible est montre en echappement : une adresse qui imite celle d'un salarie
    ne doit pas se lire comme la sienne."""
    lisible = adresse.encode("unicode_escape").decode("ascii")
    alerte = "" if lisible == adresse else " Attention : caractères non ASCII, imitation possible."
    session.add(TicketComment(
        ticket_id=ticket_id, auteur_account_id=None, interne=True,
        contenu=f"Expéditeur inconnu, à qualifier. Adresse annoncée (non vérifiée) : {lisible}.{alerte}"))
