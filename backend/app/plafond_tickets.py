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

"""Plafond de creations de tickets par jeton d'API et par canal (lot 1 anti-hameconnage de masse, A3).

Un envoi de masse (des centaines de mails vers la boite de support) ne doit pas se transformer en des centaines de tickets :
au-dela du plafond, la creation par l'API est refusee (429 avec Retry-After) et le mail reste a l'ecart, rejouable. Le plafond
vient de la configuration (variables d'environnement, voir plafond()) ; le canal email est plafonne par defaut.

Ce qui est compte : les tickets crees (liens externes de la source du jeton, canal du ticket) sur la derniere heure, lus en base :
le compte survit a un redemarrage et vaut pour plusieurs instances. Un rejeu d'un id_externe deja cree ne cree rien : il n'est ni
compte ni refuse (il rend « inchange »). Une simulation (dry_run) ne cree rien : elle n'est pas comptee, mais elle est refusee
quand le plafond est atteint, comme la vraie creation.

Ce qui est trace : au plus une ligne d'audit par heure, jeton et canal (identifiant du jeton, canal, plafond, nombre de refus non
traces depuis la derniere ligne) ; jamais d'adresse, de sujet, de texte ni de nom. Aucun verrou propre : le compte exact est relu
apres la numerotation du ticket, que la base serialise deja (verrou de ligne du compteur annuel).
"""
import logging
import math
import os
import threading
import time
from collections import defaultdict
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import func
from sqlmodel import Session, select

from .audit import audit
from .models import ExternalLink, Ticket, utcnow

log = logging.getLogger("kikan.plafond_tickets")

FENETRE = timedelta(hours=1)
INTERVALLE_TRACE_SEC = 3600
PLAFOND_MAX = 100_000
# canal -> (variable d'environnement, valeur par defaut). 0 = pas de plafond pour ce canal.
CANAUX = {
    "email": ("KIKAN_TICKETS_PLAFOND_EMAIL_PAR_HEURE", 60),
    "api": ("KIKAN_TICKETS_PLAFOND_API_PAR_HEURE", 0),
}

_verrou = threading.Lock()  # protege seulement les deux tables ci-dessous (aucun appel sous ce verrou)
_dernieres_traces: dict[tuple[int, str], float] = {}
_refus_non_traces: dict[tuple[int, str], int] = defaultdict(int)


def plafond(canal: str) -> int:
    """Nombre de creations par heure et par jeton pour ce canal (0 = illimite). Valeur absente ou invalide (non entier, negatif, au-dela
    de PLAFOND_MAX) : la valeur par defaut, avec un avertissement qui ne cite pas la valeur lue."""
    nom, defaut = CANAUX[canal]
    brut = (os.environ.get(nom) or "").strip()
    if not brut:
        return defaut
    try:
        valeur = int(brut)
    except ValueError:
        valeur = -1
    if not 0 <= valeur <= PLAFOND_MAX:
        log.warning("%s invalide (entier de 0 a %d attendu) : valeur par defaut %d", nom, PLAFOND_MAX, defaut)
        return defaut
    return valeur


def creations_recentes(session: Session, systeme: str, canal: str) -> tuple[int, object]:
    """(nombre de tickets crees sur la derniere heure par ce systeme sur ce canal, date du plus ancien ou None)."""
    ligne = session.exec(
        select(func.count(Ticket.id), func.min(Ticket.cree_le))
        .join(ExternalLink, (ExternalLink.kikan_id == Ticket.id) & (ExternalLink.objet == "ticket") & (ExternalLink.systeme == systeme))
        .where(Ticket.canal == canal, Ticket.cree_le > utcnow() - FENETRE)
    ).one()
    return int(ligne[0] or 0), ligne[1]


def refuser_si_atteint(session: Session, auth, canal: str, *, creation_en_cours: bool = False) -> None:
    """429 (Retry-After : secondes avant que la plus ancienne creation sorte de l'heure) si le plafond du canal est atteint.
    `creation_en_cours` : la creation de ce ticket est deja dans la transaction (lien compris) : elle compte, donc le plafond est
    depasse au-dela de sa valeur et non a sa valeur."""
    limite = plafond(canal)
    if limite <= 0 or canal not in CANAUX:
        return
    nombre, plus_ancienne = creations_recentes(session, auth.systeme, canal)
    if nombre <= limite - (0 if creation_en_cours else 1):
        return
    attente = 1
    if plus_ancienne is not None:
        attente = min(int(FENETRE.total_seconds()), max(1, math.ceil((plus_ancienne + FENETRE - utcnow()).total_seconds())))
    _tracer(auth, canal, limite)
    raise HTTPException(
        429, f"Plafond de {limite} création(s) de tickets par heure atteint pour ce jeton (canal {canal}) : réessayez plus tard",
        headers={"Retry-After": str(attente)},
    )


def _tracer(auth, canal: str, limite: int) -> None:
    cle = (auth.token.id, canal)
    maintenant = time.monotonic()
    with _verrou:
        derniere = _dernieres_traces.get(cle)
        if derniere is not None and maintenant - derniere < INTERVALLE_TRACE_SEC:
            _refus_non_traces[cle] += 1
            return
        _dernieres_traces[cle] = maintenant
        non_traces = _refus_non_traces.pop(cle, 0)
    detail = f"canal={canal} plafond={limite} par heure"
    if non_traces:
        detail += f", {non_traces} refus non trace(s) depuis la trace precedente (une trace par heure)"
    audit(auth.actor, "ticket_creation_plafond_refusee", target=str(auth.token.id), status=429, detail=detail)
