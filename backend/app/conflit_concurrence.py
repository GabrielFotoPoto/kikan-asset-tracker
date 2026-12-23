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

"""Ecritures simultanees que PostgreSQL annule (interblocage, echec de serialisation) : point commun a toutes les routes.

La transaction perdante est annulee par la base ; rien n'est rejoue ici (un nouvel essai pourrait repeter un effet externe :
e-mail, depot de fichier, rappel). L'appelant est prevenu et recommence s'il le souhaite.
"""
from sqlalchemy.exc import DBAPIError

MESSAGE = "Une autre modification était en cours, réessayez"
CODE = "modification_concurrente"
_SQLSTATES = frozenset({"40P01", "40001"})
_DONNEES_NON_TRAITABLES = "Données non traitables"


def est_conflit(exc: BaseException) -> bool:
    return isinstance(exc, DBAPIError) and getattr(exc.orig, "pgcode", None) in _SQLSTATES


def refus_element(exc: Exception) -> dict:
    """Motif d'un element de lot en echec : un conflit d'ecriture n'est pas une donnee invalide."""
    if est_conflit(exc):
        return {"message": MESSAGE, "code": CODE}
    return {"message": _DONNEES_NON_TRAITABLES}
