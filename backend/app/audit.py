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
- `audit_lecture(...)` trace une lecture de donnees personnelles au journal ou en file, avant l'envoi ; sinon 503.
- `ecrire_dans_session(session, ...)` ecrit dans une transaction metier existante (atomicite avec l'action),
  en respectant le rang 8 de `ordre_verrous.py`.
- `sceller` ecrit les entrees d'une action en dernier dans sa transaction, avec une attente bornee ; `traces_reportees` retient
  jusque-la celles que les services ecriraient plus tot.
- Ecritures /v1 : `jeton=<id>` termine le detail des entrees `api` et `api:<nom>` (deux jetons peuvent porter le meme nom).
"""
from collections.abc import Iterable, Iterator
import contextlib
from contextvars import ContextVar
from datetime import datetime
import logging

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlmodel import Session

from . import audit_attente, audit_chaine, journal_securise
from .db import engine_annexe
from .models import AuditLog, utcnow

log = logging.getLogger("kikan.audit")


ATTENTE_SCELLEE_SEC = 2
ATTENTE_LOT_SEC = 10   # imports : attendre le journal plus longtemps plutot que de tout refaire
TRACES_REPORTEES = "audit_traces_reportees"
ATTENTE_SCELLEE_APRES_REFUS_MS = 100
JOURNAL_OCCUPE = "Journal d'audit occupé : rien n'a été enregistré, réessayez dans quelques instants"
LECTURE_NON_TRACEE = "Journal d'audit occupé : la donnée n'a pas été rendue, réessayez dans quelques instants"

# Porteur de l'identifiant du jeton de la requete d'ecriture en cours. Rempli par Kikan seul (jeton authentifie ou carte
# validee), jamais par une donnee du client. On modifie l'objet porte : un `ContextVar.set` fait dans un fil du pool serait perdu.
_porteur_jeton: ContextVar[dict[str, int] | None] = ContextVar("kikan_porteur_jeton", default=None)


def ouvrir_porteur_jeton(ecriture: bool) -> None:
    """A chaque requete : un porteur neuf pour une ecriture, aucun pour une lecture."""
    _porteur_jeton.set({} if ecriture else None)


def porter_jeton(token_id: int) -> None:
    porteur = _porteur_jeton.get()
    if porteur is not None:
        porteur["id"] = token_id


def _avec_jeton(actor: str, detail: str | None) -> str | None:
    """Detail d'une entree d'un jeton, termine par `jeton=<id>` sauf s'il le donne deja (traces de lecture)."""
    porteur = _porteur_jeton.get()
    if not porteur or not (actor == "api" or actor.startswith("api:")):
        return detail
    mention = f"jeton={porteur['id']}"
    if not detail:
        return mention
    deja = detail == mention or detail.startswith(f"{mention} ") or detail.endswith(f" {mention}")
    return detail if deja else f"{detail} {mention}"


class JournalOccupe(HTTPException):
    def __init__(self, message: str = JOURNAL_OCCUPE) -> None:
        super().__init__(503, message, headers={"Retry-After": str(audit_attente.PASSAGE_DIRECT_SEC)})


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
) -> AuditLog | None:
    """Insere une entree chainee dans une transaction metier existante (rang 8 dans ordre_verrous.py). Sous `traces_reportees`,
    l'entree est seulement retenue (None) : l'appelant l'ecrit en dernier."""
    reportees = session.info.get(TRACES_REPORTEES)
    if reportees is not None:
        reportees.append(trace(actor, action, target=target, status=status, ip=ip, detail=detail, confirme_par=confirme_par,
                               **({"ts": ts} if ts else {})))
        return None
    return audit_chaine.ecrire_entree(
        session,
        actor,
        action,
        target=target,
        status=status,
        ip=ip,
        detail=_avec_jeton(actor, detail),
        confirme_par=confirme_par,
        ts=ts,
    )


def trace(actor: str, action: str, **champs) -> dict:
    """Description d'une entree pas encore ecrite (`sceller`, `ranger_dans_la_transaction`)."""
    return {"actor": actor, "action": action, **champs}


def ecrire_lot_dans_session(session: Session, actor: str, action: str, details: Iterable[str | None], *,
                            target: str | None = None, confirme_par: str | None = None) -> None:
    """`ecrire_dans_session` pour chaque detail, avec une seule lecture de la tete de chaine."""
    reportees = session.info.get(TRACES_REPORTEES)
    if reportees is None:
        audit_chaine.ecrire_lot(session, actor, action, [_avec_jeton(actor, d) for d in details], target=target,
                                confirme_par=confirme_par)
        return
    reportees.extend(trace(actor, action, target=target, detail=detail, confirme_par=confirme_par) for detail in details)


@contextlib.contextmanager
def traces_reportees(session: Session) -> Iterator[list[dict]]:
    """Retient les entrees que les services ecriraient au milieu de la transaction : le verrou de la chaine (rang 8) ne se
    prend alors qu'a la fin, avec une attente bornee."""
    session.info[TRACES_REPORTEES] = reportees = []
    try:
        yield reportees
    finally:
        session.info.pop(TRACES_REPORTEES, None)


def audit(actor: str, action: str, *, target: str | None = None, status: int | None = None,
          ip: str | None = None, detail: str | None = None, confirme_par: str | None = None, sans_attendre: bool = False,
          verrou_sans_attente: bool = False) -> None:
    """confirme_par : compte qui a valide une ecriture proposee par un jeton assistant (lot 0c), jamais fourni par l'appelant.
    Ne fait jamais echouer la requete : le journal occupe ou en echec, l'entree part en file d'attente (`audit_attente`)."""
    entree = _entree(actor, action, target=target, status=status, ip=ip, detail=detail, confirme_par=confirme_par)
    try:
        ecrire_ou_ranger(engine_annexe, entree, sans_attendre=sans_attendre, verrou_sans_attente=verrou_sans_attente)
    except Exception as exc:  # noqa: BLE001
        audit_attente.compter_perte(exc)


def _entree(actor: str, action: str, *, target: str | None = None, status: int | None = None, ip: str | None = None,
            detail: str | None = None, confirme_par: str | None = None) -> dict:
    return {"ts": utcnow().replace(tzinfo=None), "actor": actor, "action": action, "target": target, "status": status, "ip": ip,
            "detail": _avec_jeton(actor, detail), "confirme_par": confirme_par}


def audit_lecture(actor: str, action: str, *, target: str | None = None, ip: str | None = None, detail: str | None = None,
                  perte_admise: bool = False) -> None:
    """Trace d'une lecture de donnees personnelles, reponse prete et avant son envoi : au journal ou, s'il refuse, en file
    d'attente. La base refuse les deux : JournalOccupe (503), la donnee n'est pas rendue et rien n'est compte en entree perdue.
    La trace dit « reponse produite », pas « recue ».
    perte_admise (controle d'integrite et lectures d'etat/reglages connecteurs sans donnee personnelle ni secret) : trace
    impossible, la reponse est rendue dans le delai borne et l'entree comptee perdue."""
    try:
        ecrire_ou_ranger(engine_annexe, _entree(actor, action, target=target, status=200, ip=ip, detail=detail), borner_file=True)
    except (DBAPIError, PoolTimeoutError) as exc:
        if perte_admise:
            audit_attente.compter_perte(exc)
            return
        journal_securise.erreur(log, "Lecture refusee, trace impossible (action=%s, erreur=%s)", action, type(exc).__name__, exc=exc)
        raise JournalOccupe(LECTURE_NON_TRACEE) from None


def audit_en_file(session: Session, actor: str, action: str, *, target: str | None = None, status: int | None = None,
                  ip: str | None = None, detail: str | None = None, confirme_par: str | None = None) -> None:
    """Entree en file d'attente DANS la transaction de l'action : les deux validees ensemble, sans attendre le verrou de la chaine.
    Reservee aux gestes qui doivent aboutir journal bloque (SECURITY.md) ; le versement l'ecrit au journal a sa date."""
    audit_attente.ajouter(session, _entree(actor, action, target=target, status=status, ip=ip, detail=detail,
                                           confirme_par=confirme_par))


def ranger_dans_la_transaction(session: Session, traces: Iterable[dict]) -> None:
    """`audit_en_file` pour des entrees retenues."""
    for entree in traces:
        audit_en_file(session, **entree)


def audit_scelle(session: Session, actor: str, action: str, *, target: str | None = None, status: int | None = None,
                 ip: str | None = None, detail: str | None = None) -> None:
    """`sceller` pour une seule entree."""
    sceller(session, [trace(actor, action, target=target, status=status, ip=ip, detail=detail)])


def sceller(session: Session, traces: Iterable[dict], *, attente_sec: float = ATTENTE_SCELLEE_SEC) -> None:
    """Entrees chainees dans la transaction de l'action, a appeler en DERNIERE ecriture, avant le commit. Verrou de la chaine
    tenu plus de `attente_sec` : JournalOccupe (503), et l'appelant n'a rien valide. Juste apres un refus, l'attente tombe a
    ATTENTE_SCELLEE_APRES_REFUS_MS : l'appelant tient des lignes verrouillees, et les gestes suivants les attendent."""
    session.flush()   # les verrous des lignes se prennent avant de borner l'attente, et avant celui de la chaine (rang 8)
    if session.get_bind().dialect.name == "postgresql":
        delai_ms = ATTENTE_SCELLEE_APRES_REFUS_MS if audit_attente.passage_direct() else int(attente_sec * 1000)
        session.execute(text("SELECT set_config('lock_timeout', :delai, true)"), {"delai": f"{delai_ms}ms"})
    # Point de sauvegarde : un refus n'annule que lui. Les lignes restent verrouillees jusqu'a l'annulation de la transaction,
    # apres noter_refus : le geste suivant, qui les attend, sait deja qu'il ne doit attendre la chaine que brievement.
    point = session.begin_nested()
    try:
        for entree in traces:
            ecrire_dans_session(session, **entree)
    except DBAPIError as exc:
        if getattr(exc.orig, "pgcode", None) != audit_attente.VERROU_REFUSE:
            raise
        audit_attente.noter_refus(exc)   # la trace generale du 503 part aussi en file sans attendre a son tour
        raise JournalOccupe() from None
    point.commit()


def ecrire_ou_ranger(moteur, *entrees: dict, sans_attendre: bool = False, borner_file: bool = False,
                    verrou_sans_attente: bool = False) -> None:
    """Hors transaction metier : les entrees vont au journal en une transaction ou, s'il refuse, toutes en file d'attente.
    Leve si la base refuse aussi ; chaque entree porte les champs `audit_attente.CHAMPS`, date comprise.
    verrou_sans_attente : tente le verrou de la chaine sans attendre, dans la transaction d'ecriture.
    borner_file : la mise en file n'attend pas non plus un verrou sans fin, elle leve (lectures, qui refusent alors) ; sinon
    elle attend, pour ne pas perdre la trace d'une action deja faite."""
    with Session(moteur) as session:
        session.connection()  # la place dans le pool s'attend avant de juger si le verrou vaut d'etre demande
        if not (sans_attendre or audit_attente.passage_direct()):
            try:
                audit_attente.borner(session)
                if not verrou_sans_attente or audit_chaine.tenter_verrou_chaine(session):
                    for entree in entrees:
                        audit_chaine.ecrire_entree(session, **entree)
                    session.commit()
                    return
                session.rollback()  # le delai du verrou de chaine ne doit pas borner la mise en file
            except Exception as exc:  # noqa: BLE001
                session.rollback()
                audit_attente.noter_refus(exc)
        if borner_file:
            audit_attente.borner(session)   # le rollback ci-dessus a annule le reglage pose pour le journal
        audit_attente.ranger(session, *entrees)


def audit_obligatoire(session: Session, actor: str, action: str, *, attente_sec: float, target: str | None = None,
                      status: int | None = None, detail: str | None = None) -> None:
    """Ecrit l'entree dans une transaction a elle et la valide, ou leve une exception au bout de `attente_sec` si le verrou de la
    chaine est tenu. La connexion est celle que la requete (en lecture seule) tient deja : aucune seconde connexion a attendre."""
    session.rollback()
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("SELECT set_config('lock_timeout', :delai, true)"), {"delai": f"{max(1, int(attente_sec * 1000))}ms"})
    audit_chaine.ecrire_entree(session, actor, action, target=target, status=status, detail=_avec_jeton(actor, detail))
    session.commit()
