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

"""Trace obligatoire des fichiers de donnees personnelles rendus a l'ecran : qui a sorti quoi, sans aucune donnee des salaries.

A appeler une fois le fichier entierement genere et juste avant de le rendre : l'entree veut donc dire « fichier produit et
remis a l'envoi ». Une generation qui echoue ne laisse pas d'entree ; une entree impossible a ecrire ne laisse sortir aucun octet."""
import logging
import time
from contextvars import ContextVar

from fastapi import HTTPException
from sqlmodel import Session

from . import journal_securise
from .audit import audit_obligatoire
from .models import Account
from .scope import Scope

log = logging.getLogger("kikan.audit")

EXPORT_NON_TRACE = "Export impossible à tracer : aucun fichier n'a été remis, réessayez dans quelques instants"
RETRY_AFTER_SEC = 5
# De l'arrivee de la requete a la reponse, generation du fichier comprise : nginx coupe a 60 s (proxy_read_timeout par defaut), et une
# entree ecrite apres cette coupure annoncerait un fichier jamais recu.
LIMITE_SEC = 45
debut_requete: ContextVar[float | None] = ContextVar("debut_requete", default=None)   # pose par main.py


def _portee(scope: Scope) -> str:
    return "globale" if scope.globale else ",".join(map(str, sorted(scope.ids))) or "aucune"


def tracer_export(session: Session, account: Account, scope: Scope, action: str, *, format: str, lignes: int | None,
                  filtre: bool = False, cible: str | None = None) -> None:
    """`filtre` dit seulement qu'un filtre etait actif, jamais lequel ni sa valeur. `lignes` : None si le nombre est inconnu."""
    detail = (f"format={format} lignes={'inconnu' if lignes is None else lignes} filtre={'oui' if filtre else 'non'} "
              f"portee={_portee(scope)}")
    debut = debut_requete.get()
    reste = LIMITE_SEC if debut is None else debut + LIMITE_SEC - time.monotonic()
    try:
        if reste <= 0:
            raise TimeoutError("limite atteinte avant la trace")
        audit_obligatoire(session, account.username, action, attente_sec=reste, target=cible, status=200, detail=detail)
    except Exception as exc:  # noqa: BLE001  (quelle que soit la cause : pas de trace, pas de fichier)
        journal_securise.erreur(log, "Export refuse, trace impossible (action=%s, erreur=%s)", action, type(exc).__name__, exc=exc)
        raise HTTPException(503, EXPORT_NON_TRACE, headers={"Retry-After": str(RETRY_AFTER_SEC)}) from exc
