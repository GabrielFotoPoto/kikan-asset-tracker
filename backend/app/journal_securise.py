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
"""Journalisation d'une erreur interne AVEC sa pile d'appels mais SANS le message de l'exception.

Le message d'une exception peut contenir des donnees (chemin, nom de salarie, requete SQL et ses valeurs) ; la pile, elle, ne
contient que des noms de fichiers du code, des numeros de ligne et des noms de fonctions. Le diagnostic d'un administrateur
garde donc la pile et le type de chaque erreur de la chaine de causes, sans jamais le texte des exceptions.
"""
import logging
import traceback

_PROFONDEUR_MAX = 5


def pile_sans_message(exc: BaseException) -> str:
    """Pile d'appels et types de la chaine de causes de exc, sans aucun message d'exception ni ligne de code source."""
    blocs = []
    courante: BaseException | None = exc
    for _ in range(_PROFONDEUR_MAX):
        if courante is None:
            break
        cadres = [f'  {c.filename}:{c.lineno} dans {c.name}' for c in traceback.extract_tb(courante.__traceback__)]
        blocs.append(type(courante).__name__ + (" :\n" + "\n".join(cadres) if cadres else ""))
        courante = courante.__cause__ or courante.__context__
    return "\n".join(blocs)


def erreur(journal: logging.Logger, message: str, *args, exc: BaseException) -> None:
    """journal.error(message % args) suivi de la pile de exc sans message. Ne leve jamais : un journal ne doit pas faire echouer
    l'appelant (le message passe a message % args ne doit contenir que des types et des codes, jamais str(exc))."""
    try:
        pile = pile_sans_message(exc)
    except Exception:  # noqa: BLE001
        pile = type(exc).__name__
    journal.error(message + "\n%s", *args, pile)
