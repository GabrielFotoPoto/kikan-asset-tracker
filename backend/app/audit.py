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

"""Journal d'audit : point d'ecriture unique chaine (HMAC-SHA-256) et exporte au SIEM apres commit.

- `audit(...)` ecrit dans une session dediee (pool annexe, db.py) pour survivre a l'annulation de la requete ; journal occupe
  plus d'une seconde ou en echec, l'entree attend dans `audit_attente`.
- `audit_obligatoire(session, ...)` remonte l'echec, dans une attente bornee : l'appelant ne rend rien sans trace.
- `ecrire_dans_session(session, ...)` ecrit dans une transaction metier existante (atomicite avec l'action),
  en respectant le rang 8 de `ordre_verrous.py`.
"""
from datetime import datetime
import logging

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session

from . import audit_attente, audit_chaine
from .db import engine_annexe
from .models import AuditLog, utcnow

log = logging.getLogger("kikan.audit")


ATTENTE_SCELLEE_SEC = 2
ATTENTE_SCELLEE_APRES_REFUS_MS = 100
JOURNAL_OCCUPE = "Journal d'audit occupé : rien n'a été enregistré, réessayez dans quelques instants"


class JournalOccupe(HTTPException):
    def __init__(self) -> None:
        super().__init__(503, JOURNAL_OCCUPE, headers={"Retry-After": str(audit_attente.PASSAGE_DIRECT_SEC)})


def ecrire_dans_session(
    session: Session,
    actor: str,
    action: str,
    *,
    target: str | None = None,
    status: int | None = None,
    ip: str | None = None,
    detail: str | None = None,
    confirme_par: str | None = None,
    ts: datetime | None = None,
) -> AuditLog:
    """Insere une entree chainee dans une transaction metier existante (rang 8 dans ordre_verrous.py)."""
    return audit_chaine.ecrire_entree(
        session,
        actor,
        action,
        target=target,
        status=status,
        ip=ip,
        detail=detail,
        confirme_par=confirme_par,
        ts=ts,
    )


def audit(actor: str, action: str, *, target: str | None = None, status: int | None = None,
          ip: str | None = None, detail: str | None = None, confirme_par: str | None = None, sans_attendre: bool = False) -> None:
    """confirme_par : compte qui a valide une ecriture proposee par un jeton assistant (lot 0c), jamais fourni par l'appelant.
    Ne fait jamais echouer la requete : le journal occupe ou en echec, l'entree part en file d'attente (`audit_attente`)."""
    entree = _entree(actor, action, target=target, status=status, ip=ip, detail=detail, confirme_par=confirme_par)
    try:
        ecrire_ou_ranger(engine_annexe, entree, sans_attendre=sans_attendre)
    except Exception as exc:  # noqa: BLE001
        audit_attente.compter_perte(exc)


def _entree(actor: str, action: str, *, target: str | None = None, status: int | None = None, ip: str | None = None,
            detail: str | None = None, confirme_par: str | None = None) -> dict:
    return {"ts": utcnow().replace(tzinfo=None), "actor": actor, "action": action, "target": target, "status": status, "ip": ip,
            "detail": detail, "confirme_par": confirme_par}


def audit_en_file(session: Session, actor: str, action: str, *, target: str | None = None, status: int | None = None,
                  ip: str | None = None, detail: str | None = None) -> None:
    """Entree en file d'attente DANS la transaction de l'action : les deux validees ensemble, sans attendre le verrou de la chaine.
    Reservee aux gestes qui doivent aboutir journal bloque (SECURITY.md) ; le versement l'ecrit au journal a sa date."""
    audit_attente.ajouter(session, _entree(actor, action, target=target, status=status, ip=ip, detail=detail))


def audit_scelle(session: Session, actor: str, action: str, *, target: str | None = None, status: int | None = None,
                 ip: str | None = None, detail: str | None = None) -> None:
    """Entree chainee dans la transaction de l'action, a appeler en DERNIERE ecriture, avant le commit. Verrou de la chaine tenu
    plus de ATTENTE_SCELLEE_SEC : JournalOccupe (503), et l'appelant n'a rien valide. Juste apres un refus, l'attente tombe a
    ATTENTE_SCELLEE_APRES_REFUS_MS : l'appelant tient des comptes verrouilles, et les gestes suivants les attendent."""
    session.flush()   # les verrous des lignes se prennent avant de borner l'attente, et avant celui de la chaine (rang 8)
    if session.get_bind().dialect.name == "postgresql":
        delai_ms = ATTENTE_SCELLEE_APRES_REFUS_MS if audit_attente.passage_direct() else ATTENTE_SCELLEE_SEC * 1000
        session.execute(text("SELECT set_config('lock_timeout', :delai, true)"), {"delai": f"{delai_ms}ms"})
    # Point de sauvegarde : un refus n'annule que lui. Les lignes restent verrouillees jusqu'a l'annulation de la transaction,
    # apres noter_refus : le geste suivant, qui les attend, sait deja qu'il ne doit attendre la chaine que brievement.
    point = session.begin_nested()
    try:
        ecrire_dans_session(session, actor, action, target=target, status=status, ip=ip, detail=detail)
    except DBAPIError as exc:
        if getattr(exc.orig, "pgcode", None) != audit_attente.VERROU_REFUSE:
            raise
        audit_attente.noter_refus(exc)   # la trace generale du 503 part aussi en file sans attendre a son tour
        raise JournalOccupe() from None
    point.commit()


def ecrire_ou_ranger(moteur, *entrees: dict, sans_attendre: bool = False) -> None:
    """Hors transaction metier : les entrees vont au journal en une transaction ou, s'il refuse, toutes en file d'attente.
    Leve si la base refuse aussi ; chaque entree porte les champs `audit_attente.CHAMPS`, date comprise."""
    with Session(moteur) as session:
        session.connection()  # la place dans le pool s'attend avant de juger si le verrou vaut d'etre demande
        if not (sans_attendre or audit_attente.passage_direct()):
            try:
                audit_attente.borner(session)
                for entree in entrees:
                    audit_chaine.ecrire_entree(session, **entree)
                session.commit()
                return
            except Exception as exc:  # noqa: BLE001
                session.rollback()
                audit_attente.noter_refus(exc)
        audit_attente.ranger(session, *entrees)


def audit_obligatoire(session: Session, actor: str, action: str, *, attente_sec: float, target: str | None = None,
                      status: int | None = None, detail: str | None = None) -> None:
    """Ecrit l'entree dans une transaction a elle et la valide, ou leve une exception au bout de `attente_sec` si le verrou de la
    chaine est tenu. La connexion est celle que la requete (en lecture seule) tient deja : aucune seconde connexion a attendre."""
    session.rollback()
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("SELECT set_config('lock_timeout', :delai, true)"), {"delai": f"{max(1, int(attente_sec * 1000))}ms"})
    audit_chaine.ecrire_entree(session, actor, action, target=target, status=status, detail=detail)
    session.commit()
