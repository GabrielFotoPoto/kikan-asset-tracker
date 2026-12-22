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

"""Plafond de creations de tickets par source de jeton d'API et par canal (lot 1 anti-hameconnage de masse, A3).

Un envoi de masse (des centaines de mails vers la boite de support) ne doit pas se transformer en des centaines de tickets :
au-dela du plafond, la creation par l'API est refusee (429 avec Retry-After) et le mail reste a l'ecart, rejouable. Le plafond
vient de la configuration (variables d'environnement, voir plafond()) ; le canal email est plafonne par defaut.

Ce qui est compte : les tickets crees sur la derniere heure par la SOURCE du jeton (ses liens externes) sur ce canal, lus en
base : le compte survit a un redemarrage et vaut pour plusieurs instances. Deux jetons de la meme source partagent donc leur
compte ; deux sources distinctes sont independantes. Un ticket supprime ou purge ne compte plus. Un rejeu d'un id_externe deja
cree ne cree rien : il n'est ni compte ni refuse (il rend « inchange »). Une simulation (dry_run) ne cree rien : elle n'est pas
comptee, mais elle est refusee quand le plafond est atteint, comme la vraie creation.

Expediteurs inconnus (ticket e-mail sans demandeur) : plafond propre, toutes sources confondues, qui ne consomme pas celui
des salaries (KIKAN_TICKETS_PLAFOND_INCONNUS_PAR_HEURE, 20).

Limite assumee : le canal est declare par l'appelant (canal=api ou email). Le plafond protege le flux de messagerie ; il ne protege
pas d'un jeton vole utilise sur l'autre canal, a plafonner a part (KIKAN_TICKETS_PLAFOND_API_PAR_HEURE) ou a revoquer.

Ce qui est trace : au plus une ligne d'audit par heure, source et canal (et par processus : l'etat est en memoire) avec l'identifiant
du jeton, le canal, le plafond et le nombre de refus non traces depuis la derniere ligne ; jamais d'adresse, de sujet, de texte
ni de nom. Le nombre de refus supprimes ne se lit que dans la ligne suivante (une heure plus tard, au refus suivant). La trace s'ecrit apres l'abandon de la transaction, jamais sous le verrou du compteur annuel de tickets. Aucun verrou
propre : le compte exact est relu apres la numerotation du ticket, que la base serialise deja (verrou de ligne de ce compteur).
"""
import logging
import math
import os
import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache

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
    # Canal e-mail sans demandeur (expediteur inconnu) : compte a part, toutes sources confondues.
    "email_inconnu": ("KIKAN_TICKETS_PLAFOND_INCONNUS_PAR_HEURE", 20),
}

_verrou = threading.Lock()  # protege seulement les deux tables ci-dessous (aucun appel sous ce verrou)
_dernieres_traces: dict[tuple[str, str], float] = {}
_refus_non_traces: dict[tuple[str, str], int] = defaultdict(int)


@dataclass(frozen=True)
class Identite:
    """Ce que la trace cite du jeton, lu avant un rollback (qui expire les objets de la session)."""
    systeme: str
    actor: str
    token_id: int


def identite(auth) -> Identite:
    return Identite(systeme=auth.systeme, actor=auth.actor, token_id=auth.token.id)


class PlafondCreationsAtteint(HTTPException):
    """429 : le plafond de creations du canal est atteint. Levee sans trace d'audit : l'appelant trace apres avoir abandonne sa
    transaction (voir tracer)."""

    def __init__(self, canal: str, limite: int, attente: int):
        super().__init__(
            429, f"Plafond de {limite} création(s) de tickets par heure atteint pour la source de ce jeton (canal {canal}) : réessayez plus tard",
            headers={"Retry-After": str(attente)},
        )
        self.canal = canal
        self.limite = limite


@lru_cache(maxsize=64)
def _lire(nom: str, brut: str, defaut: int) -> int:
    """Valeur de la variable (par valeur lue : un avertissement par valeur invalide, pas un par requete)."""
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


def plafond(canal: str) -> int:
    """Nombre de creations par heure et par source de jeton pour ce canal (0 = illimite ; canal inconnu : 0). Valeur absente ou
    invalide (non entier, negatif, au-dela de PLAFOND_MAX) : la valeur par defaut, avec un avertissement qui ne cite pas la valeur."""
    if canal not in CANAUX:
        return 0
    nom, defaut = CANAUX[canal]
    return _lire(nom, (os.environ.get(nom) or "").strip(), defaut)


def _jointure(systeme: str, canal: str):
    """`canal` est une cle de CANAUX : « email » (avec demandeur) et « email_inconnu » (sans) ne se comptent jamais ensemble."""
    lien = (ExternalLink.kikan_id == Ticket.id) & (ExternalLink.objet == "ticket")
    canal_ticket, filtres = canal, []
    if canal == "email":
        filtres = [ExternalLink.systeme == systeme, Ticket.user_id.is_not(None)]
    elif canal == "email_inconnu":
        canal_ticket, filtres = "email", [Ticket.user_id.is_(None)]
    else:
        filtres = [ExternalLink.systeme == systeme]
    return (
        select(Ticket.cree_le)
        .join(ExternalLink, lien)
        .where(Ticket.canal == canal_ticket, Ticket.cree_le > utcnow() - FENETRE, *filtres)
    )


def creations_recentes(session: Session, systeme: str, canal: str) -> int:
    """Nombre de tickets crees sur la derniere heure par ce systeme sur ce canal."""
    return int(session.exec(select(func.count()).select_from(_jointure(systeme, canal).subquery())).one())


def _secondes_avant_une_place(session: Session, systeme: str, canal: str, a_liberer: int) -> int:
    """Secondes avant que la creation de rang `a_liberer` (1 = la plus ancienne) sorte de la fenetre : le temps qu'il faut
    attendre pour que `a_liberer` places se libèrent (1 a 3600 s)."""
    cree_le = session.exec(_jointure(systeme, canal).order_by(Ticket.cree_le).offset(max(a_liberer, 1) - 1).limit(1)).first()
    if cree_le is None:
        return 1
    return min(int(FENETRE.total_seconds()), max(1, math.ceil((cree_le + FENETRE - utcnow()).total_seconds())))


def controler(session: Session, auth, canal: str, *, inconnu: bool = False, creation_en_cours: bool = False) -> None:
    """Leve PlafondCreationsAtteint si le plafond du canal est atteint (sans rien tracer). `creation_en_cours` : la creation de ce
    ticket est deja dans la transaction (lien compris) : elle compte, donc le plafond est depasse au-dela de sa valeur et non a
    sa valeur. Retry-After : le temps de liberer assez de places pour que cette creation passe. `inconnu` : ticket sans
    demandeur, qui ne vise sur le canal email que le plafond des expediteurs inconnus."""
    if inconnu and canal == "email":
        canal = "email_inconnu"
    limite = plafond(canal)
    if limite <= 0:
        return
    nombre = creations_recentes(session, auth.systeme, canal)
    deja = nombre - (1 if creation_en_cours else 0)  # creations des autres, sans celle de cette requete
    if deja < limite:
        return
    raise PlafondCreationsAtteint(canal, limite, _secondes_avant_une_place(session, auth.systeme, canal, deja - limite + 1))


def tracer(qui: Identite, refus: PlafondCreationsAtteint) -> None:
    """Une ligne d'audit par heure, source et canal ; les refus suivants sont comptes et cites dans la ligne suivante.
    A appeler hors de toute transaction qui tient un verrou."""
    cle = (qui.systeme, refus.canal)
    maintenant = time.monotonic()
    with _verrou:
        derniere = _dernieres_traces.get(cle)
        if derniere is not None and maintenant - derniere < INTERVALLE_TRACE_SEC:
            _refus_non_traces[cle] += 1
            return
        _dernieres_traces[cle] = maintenant
        non_traces = _refus_non_traces.pop(cle, 0)
    detail = f"canal={refus.canal} plafond={refus.limite} par heure"
    if non_traces:
        detail += f", {non_traces} refus non trace(s) depuis la trace precedente (une trace par heure)"
    audit(qui.actor, "ticket_creation_plafond_refusee", target=str(qui.token_id), status=429, detail=detail)
