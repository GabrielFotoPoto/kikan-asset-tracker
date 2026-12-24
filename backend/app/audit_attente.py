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

"""Entrees d'audit en attente : quand le journal chaine ne peut pas etre ecrit tout de suite, `audit()` range l'entree dans
`audit_attente`, sans le verrou de la chaine, puis un fil la verse au journal avec sa date d'origine.

Le versement prend le verrou de la chaine avant de lire la file (rang 8 de `ordre_verrous.py`), insere au journal et efface de la
file dans la meme transaction : plusieurs instances de l'API ne versent jamais deux fois la meme ligne. Le rang de chaine est celui
du versement. Chaque ligne est signee : une ligne modifiee en base ou a la date illisible n'est pas ecrite au journal, elle reste
dans la file et le journal en garde la mention. Une ligne deja au journal (recopie, reinsertion, connexion coupee a la validation)
est retiree de la file avec sa propre mention. Aucun acteur, cible ni detail ne va aux journaux techniques.
"""
from datetime import datetime
import logging
import threading
import time

from sqlalchemy import delete, func, text, update
from sqlmodel import Session, col, select

from . import audit_chaine, journal_securise
from .db import engine
from .models import AuditAttente, AuditLog, utcnow

log = logging.getLogger("kikan.audit")

ATTENTE_CHAINE_SEC = 1
PASSAGE_DIRECT_SEC = 5  # apres un refus du verrou, les entrees suivantes ne l'attendent plus
ACTION_PERTE = "audit_perte"
ACTION_ALTEREE = "audit_attente_alteree"
ACTION_DEJA_AU_JOURNAL = "audit_attente_deja_au_journal"
CHAMPS = ("ts", "actor", "action", "target", "status", "ip", "detail", "confirme_par")
_LOT = 50  # entrees par transaction : le verrou de la chaine n'est jamais tenu longtemps
_RYTHME_SEC = 1
_REPRISE_SEC = 10
_ARRET_MAX_SEC = 5
VERROU_REFUSE = "55P03"
# PostgreSQL accepte des dates que Python ne sait pas lire : une seule bloquerait le versement et le rapport d'integrite.
_DATE_LISIBLE = col(AuditAttente.ts).between(datetime.min, datetime.max)

_verrou = threading.Lock()
_direct_jusqu_a = 0.0
_pertes = 0  # depuis le demarrage de ce processus
_pertes_tracees = 0
_derniere_perte: datetime | None = None


def borner(session: Session) -> None:
    """Le verrou de la chaine n'est attendu que ATTENTE_CHAINE_SEC dans la transaction en cours."""
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("SELECT set_config('lock_timeout', :delai, true)"), {"delai": f"{ATTENTE_CHAINE_SEC}s"})


def passage_direct() -> bool:
    return time.monotonic() < _direct_jusqu_a


def noter_refus(exc: BaseException) -> None:
    global _direct_jusqu_a
    if getattr(getattr(exc, "orig", None), "pgcode", None) == VERROU_REFUSE:
        _direct_jusqu_a = time.monotonic() + PASSAGE_DIRECT_SEC


def ajouter(session: Session, entree: dict) -> None:
    """Pose une entree signee dans la file, a valider par l'appelant."""
    session.add(AuditAttente(**entree, signature=audit_chaine.signer_attente(entree)))


def ranger(session: Session, *entrees: dict) -> None:
    for entree in entrees:
        ajouter(session, entree)
    session.commit()
    log.warning("Journal d'audit occupe ou indisponible : %d entree(s) mise(s) en attente", len(entrees))


def compter_perte(exc: BaseException) -> None:
    global _pertes, _derniere_perte
    with _verrou:
        _pertes += 1
        _derniere_perte = utcnow()
        total = _pertes
    journal_securise.erreur(log, "Echec d'ecriture du journal d'audit : entree perdue (%d depuis le demarrage, erreur=%s)",
                            total, type(exc).__name__, exc=exc)


def tracer_pertes(moteur=None) -> None:
    """Au retour de la base : une entree porte le nombre d'entrees perdues, sans leur contenu."""
    global _pertes_tracees
    with _verrou:
        nombre = _pertes - _pertes_tracees
    if not nombre:
        return
    with Session(moteur or engine) as session:
        borner(session)
        audit_chaine.ecrire_entree(session, "systeme", ACTION_PERTE, target=f"nombre={nombre}")
        session.commit()
    with _verrou:
        _pertes_tracees += nombre


def verser(moteur=None) -> int:
    """Verse au journal les entrees en attente, par lots ; rend le nombre de lignes traitees."""
    intactes = col(AuditAttente.alteree).is_(False)
    a_verser = select(AuditAttente).where(intactes).order_by(col(AuditAttente.id))
    total = 0
    while True:
        with Session(moteur or engine) as session:
            if session.exec(select(AuditAttente.id).where(intactes).limit(1)).first() is None:  # file vide : le verrou de la chaine n'est pas pris
                return total
            borner(session)
            audit_chaine.verrouiller_chaine(session)
            ecartees = _ecarter_illisibles(session)
            lisibles = a_verser.where(_DATE_LISIBLE).limit(_LOT - ecartees)   # au plus _LOT lignes traitees sous le verrou
            lignes = session.exec(lisibles.execution_options(populate_existing=True)).all()
            for ligne in lignes:
                _verser_ligne(session, ligne)
            session.commit()
        total += len(lignes)
        if ecartees + len(lignes) < _LOT:
            return total


def _ecarter_illisibles(session: Session) -> int:
    illisibles = (select(AuditAttente.id).where(col(AuditAttente.alteree).is_(False), ~_DATE_LISIBLE)
                  .order_by(col(AuditAttente.id)).limit(_LOT))
    ecarter = (update(AuditAttente).where(col(AuditAttente.id).in_(illisibles)).values(alteree=True)
               .returning(col(AuditAttente.id)))
    ecartees = session.execute(ecarter).scalars().all()
    for ligne_id in ecartees:
        _mentionner(session, ACTION_ALTEREE, ligne_id)
    return len(ecartees)


def _verser_ligne(session: Session, ligne: AuditAttente) -> None:
    entree = {champ: getattr(ligne, champ) for champ in CHAMPS}
    if not audit_chaine.signature_attente_conforme(entree, ligne.signature):
        ligne.alteree = True
        session.add(ligne)
        _mentionner(session, ACTION_ALTEREE, ligne.id)
        return
    session.delete(ligne)
    if _deja_au_journal(session, entree):
        _mentionner(session, ACTION_DEJA_AU_JOURNAL, ligne.id)
    else:
        audit_chaine.ecrire_entree(session, entree.pop("actor"), entree.pop("action"), **entree)


def _deja_au_journal(session: Session, entree: dict) -> bool:
    """La date, indexee, designe les rares candidates ; les autres champs doivent concorder et l'empreinte etre valable,
    sinon une fausse ligne posee au journal ferait disparaitre la vraie entree."""
    memes = [col(getattr(AuditLog, champ)).is_not_distinct_from(entree[champ]) for champ in CHAMPS if champ != "ts"]
    candidates = session.exec(select(AuditLog).where(AuditLog.ts == entree["ts"], *memes))
    return any(audit_chaine.ligne_authentique(ligne) for ligne in candidates)


def _mentionner(session: Session, action: str, ligne_id: int) -> None:
    audit_chaine.ecrire_entree(session, "systeme", action, target=f"audit_attente/{ligne_id}")
    log.warning("Entree d'audit en attente ecartee (%s)", action)


def purger(session: Session, limite: datetime, *, siem_actif: bool) -> None:
    """Conservation du journal appliquee a la file (a valider par l'appelant). Avec un export SIEM, les entrees intactes attendent
    leur versement : supprimees ici, elles ne seraient jamais exportees."""
    conditions = [col(AuditAttente.ts) < limite]
    if siem_actif:
        conditions.append(col(AuditAttente.alteree).is_(True))
    if session.exec(select(AuditAttente.id).where(*conditions).limit(1)).first() is None:  # rien d'echu : verrou non pris
        return
    audit_chaine.verrouiller_chaine(session)
    session.exec(delete(AuditAttente).where(*conditions))


def etat(session: Session) -> dict:
    """Nombres et dates seulement."""
    def compter(alteree: bool):
        return session.exec(select(func.count(), func.min(AuditAttente.ts).filter(_DATE_LISIBLE))
                            .where(col(AuditAttente.alteree).is_(alteree))).one()

    en_attente, plus_ancienne = compter(False)
    with _verrou:
        perdues, derniere_perte = _pertes, _derniere_perte
    return {
        "en_attente": en_attente,
        "plus_ancienne": _iso(plus_ancienne),
        "perdues": perdues,
        "derniere_perte": _iso(derniere_perte),
        "alterees": compter(True)[0],
    }


def _iso(date: datetime | None) -> str | None:
    return date.replace(tzinfo=None, microsecond=0).isoformat() + "Z" if date else None


class Versement:
    def __init__(self) -> None:
        self._arret = threading.Event()
        self._fil: threading.Thread | None = None

    def passer(self) -> bool:
        """Faux si le journal ou la base refuse : tout reste en file pour le passage suivant."""
        try:
            tracer_pertes()
            verser()
            return True
        except Exception as exc:  # noqa: BLE001  (nouvel essai au passage suivant)
            journal_securise.erreur(log, "Versement du journal d'audit reporte (%s)", type(exc).__name__, exc=exc)
            return False

    def _boucle(self) -> None:
        attente = _RYTHME_SEC
        while not self._arret.wait(attente):
            attente = _RYTHME_SEC if self.passer() else _REPRISE_SEC
        self.passer()

    def demarrer(self) -> None:
        self._arret.clear()
        self._fil = threading.Thread(target=self._boucle, name="audit-attente", daemon=True)
        self._fil.start()

    def arreter(self) -> None:
        self._arret.set()
        if self._fil is not None:
            self._fil.join(timeout=_ARRET_MAX_SEC)


versement = Versement()
