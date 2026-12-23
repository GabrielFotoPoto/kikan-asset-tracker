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

"""Anti-inondation (lot 3 du chantier phishing de masse) : creations de tickets par e-mail et notifications.

Deux mecanismes :
- plafond de creations par expediteur (canal e-mail) : compte les tickets en base (donc survit au redemarrage et vaut pour
  toutes les instances), refus 429 avec Retry-After ;
- notifications (accuse par salarie, un e-mail par ticket/campagne et destinataire, seaux horaires par categorie) : persistees
  dans `echeance_notification` (fin de fenetre de deduplication) et `compteur_envoi` (seau horaire par categorie, fenetre fixe
  alignee sur l'epoque Unix, pas glissante : volontairement sobre, cf. docs/TICKETS.md). Survivent a un redemarrage et valent
  pour toutes les instances. Cle opaque (HMAC-SHA-256, cle secrete `KIKAN_SECRET_KEY` comme auth._cle_hmac) : jamais une
  adresse ni un contenu de mail en clair, et non re-identifiable sans la cle secrete de l'installation.

Le seau horaire est incremente par une seule instruction SQL atomique (INSERT ... ON CONFLICT DO UPDATE ... WHERE nombre <
plafond ... RETURNING), qui ne depasse jamais le plafond meme sous forte concurrence. L'emplacement d'une alerte partagee
par plusieurs destinataires (cle_alerte) est reclame par la meme technique : le premier reclamant consomme le seau, les
suivants reutilisent l'emplacement sans le consommer de nouveau. Les cooldowns par ticket/campagne et par salarie (accuse)
restent une simple verification puis ecriture (sans verrou) : une collision exacte entre deux notifications du meme ticket
et du meme destinataire au meme instant est un cas rarissime et sans consequence de securite (au plus un e-mail en double),
contrairement au seau qui doit rester un plafond strict.

Aucune adresse e-mail ni contenu de message dans le journal d'audit : seulement le nom du seau ou l'identifiant interne
du salarie, au plus une fois par heure et par cible (les refus supplementaires sont comptes et cites dans la trace suivante).
"""
from __future__ import annotations

import hashlib
import hmac
import math
import os
import threading
import time
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import delete, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlmodel import Session, select

from .audit import audit
from .auth import SECRET
from .db import engine_annexe
from .models import CompteurEnvoi, EcheanceNotification, Ticket, User, utcnow

HEURE_SEC = 3600
CAMPAGNE_FENETRE_SEC = 24 * HEURE_SEC  # une alerte par campagne qualifiee et par categorie : voir regroupement
COOLDOWN_TICKET_SEC = 600              # un e-mail par ticket, destinataire et categorie toutes les 10 minutes
REFUS_PAR_EXPEDITEUR = "Trop de tickets créés par e-mail pour cet expéditeur : réessayez plus tard"
PLAFOND_PAR_ADRESSE_INCONNUE = 5
PURGE_SEUIL = 2000                     # au-dela, les traces d'audit (en memoire) sont purgees (empreinte bornee)
PURGE_INTERVALLE_SEC = 60              # au plus un balayage par minute : le verrou ne reste pas tenu a chaque envoi
PURGE_LOT_COMPTEURS = 500              # lignes supprimees au plus par appel de purger_compteurs_notification
_EPOQUE = datetime(1970, 1, 1)

# Categories de notification : chacune a son propre seau, donc son propre quota.
ACCUSE = "accuse"          # "Ticket cree" envoye au demandeur
SALARIE = "salarie"        # autres e-mails vers un salarie (reponse, resolution)
BRUIT_IT = "bruit_it"      # alertes informatiques courantes (reponse d'un salarie...)
SIGNALE = "signale"        # alerte securite : evenement signale
INCIDENT = "incident"      # alerte securite : incident confirme
CATEGORIES_IT = (BRUIT_IT, SIGNALE, INCIDENT)

# Reglages (variables d'environnement, valeur par defaut, minimum, maximum). Lus a chaque appel.
REGLAGES = {
    "tickets_email": ("KIKAN_TICKETS_EMAIL_MAX_PAR_HEURE", 20, 0, 1000),   # 0 = pas de plafond par expediteur
    "accuse_fenetre": ("KIKAN_ACCUSE_FENETRE_MIN", 60, 1, 1440),           # un accuse par salarie et par fenetre
    ACCUSE: ("KIKAN_ACCUSES_MAX_PAR_HEURE", 100, 1, 10000),                # global, tous salaries
    SALARIE: ("KIKAN_MAIL_SALARIES_MAX_PAR_HEURE", 300, 1, 10000),         # global, tous salaries
    BRUIT_IT: ("KIKAN_ALERTES_BRUIT_MAX_PAR_HEURE", 30, 1, 10000),
    SIGNALE: ("KIKAN_ALERTES_SIGNALE_MAX_PAR_HEURE", 30, 1, 10000),
    INCIDENT: ("KIKAN_ALERTES_INCIDENT_MAX_PAR_HEURE", 30, 1, 10000),
    "recherches_minute": ("KIKAN_RECHERCHES_MAX_PAR_MINUTE", 300, 0, 100000),  # par compte, 0 = pas de plafond (lot 3a)
    "recherches_heure": ("KIKAN_RECHERCHES_MAX_PAR_HEURE", 3000, 0, 1000000),  # par compte, 0 = pas de plafond (lot 3a)
}

_VERROU = threading.Lock()
_TRACES: dict[tuple[str, str], tuple[float, int]] = {}  # (action, cible) -> (dernier audit, refus depuis)
_DERNIERE_PURGE_TRACES = [0.0]


def reglage(nom: str) -> int:
    """Valeur entiere bornee ; une valeur absente ou invalide donne le defaut (jamais d'arret du service)."""
    variable, defaut, mini, maxi = REGLAGES[nom]
    brut = (os.environ.get(variable) or "").strip()
    try:
        valeur = int(brut) if brut else defaut
    except ValueError:
        return defaut
    return max(mini, min(maxi, valeur))


def reinitialiser(*, db_engine=None) -> None:
    """Vide les traces en memoire et les compteurs persistes (tests, tickets.reset_mail_limits)."""
    with _VERROU:
        _TRACES.clear()
        _DERNIERE_PURGE_TRACES[0] = 0.0
    eng = db_engine or engine_annexe
    with Session(eng) as session:
        session.exec(delete(EcheanceNotification))
        session.exec(delete(CompteurEnvoi))
        session.commit()


def tracer_plafond(action: str, cible: str, detail: str, *, acteur: str = "systeme") -> bool:
    """Ecrit l'evenement d'audit au plus une fois par heure et par (action, cible) ; renvoie True si ecrit.

    Les refus survenus entre deux traces sont comptes et cites (refus_non_traces) : l'inondation reste visible."""
    maintenant = time.monotonic()
    with _VERROU:
        dernier, supprimes = _TRACES.get((action, cible), (None, 0))
        if dernier is not None and maintenant - dernier < HEURE_SEC:
            _TRACES[(action, cible)] = (dernier, supprimes + 1)
            return False
        _TRACES[(action, cible)] = (maintenant, 0)
        if len(_TRACES) > PURGE_SEUIL and maintenant - _DERNIERE_PURGE_TRACES[0] >= PURGE_INTERVALLE_SEC:
            _DERNIERE_PURGE_TRACES[0] = maintenant
            for cle in [c for c, (t, _) in _TRACES.items() if maintenant - t >= HEURE_SEC and c != (action, cible)]:
                del _TRACES[cle]
    suite = f" refus_non_traces={supprimes}" if supprimes else ""
    audit(acteur, action, target=cible, detail=detail + suite)
    return True


def cle_echeance(*parties: object) -> str:
    """Condensat HMAC-SHA-256 opaque (cle secrete applicative, comme auth._cle_hmac) identifiant une fenetre de
    deduplication : jamais l'adresse ni le contenu en clair, et non re-identifiable sans la cle secrete de
    l'installation (contrairement a un simple SHA-256, devinable par dictionnaire d'adresses)."""
    brut = "|".join(str(p) for p in parties)
    return hmac.new(SECRET.encode(), brut.encode(), hashlib.sha256).hexdigest()


def _fenetre_debut(maintenant: datetime) -> datetime:
    """Debut de la fenetre horaire fixe (alignee sur l'epoque Unix, pas glissante) contenant `maintenant`."""
    secondes = int((maintenant - _EPOQUE).total_seconds())
    return _EPOQUE + timedelta(seconds=(secondes // HEURE_SEC) * HEURE_SEC)


def _upsert(session: Session, modele):
    bind = session.get_bind()
    return sqlite_insert(modele) if bind.dialect.name == "sqlite" else pg_insert(modele)


def _echeance_active(session: Session, cle: str, maintenant: datetime) -> bool:
    """Lecture simple (sans verrou) : une collision exacte entre deux appels concurrents sur la meme cle est tolerable
    (au plus un e-mail en double par ticket/salarie, jamais un depassement de seau)."""
    expire_le = session.exec(select(EcheanceNotification.expire_le).where(EcheanceNotification.cle == cle)).first()
    return expire_le is not None and expire_le > maintenant


def _fixer_echeance(session: Session, cle: str, expire_le: datetime) -> None:
    """Ecrit (sans condition) la nouvelle fin de fenetre : appele uniquement sur le chemin de succes."""
    stmt = _upsert(session, EcheanceNotification).values(cle=cle, expire_le=expire_le)
    stmt = stmt.on_conflict_do_update(index_elements=["cle"], set_={"expire_le": expire_le})
    session.exec(stmt)


def _reclamer_echeance(session: Session, cle: str, maintenant: datetime, expire_le: datetime) -> bool:
    """Reclame atomiquement une cle libre (ou expiree) : True si elle etait libre et desormais reservee jusqu'a expire_le,
    False si une reservation active existe deja (un autre destinataire detient l'emplacement)."""
    stmt = _upsert(session, EcheanceNotification).values(cle=cle, expire_le=expire_le)
    stmt = (
        stmt.on_conflict_do_update(
            index_elements=["cle"], set_={"expire_le": expire_le},
            where=EcheanceNotification.__table__.c.expire_le <= maintenant,
        ).returning(EcheanceNotification.cle)
    )
    return session.exec(stmt).first() is not None


def _incrementer_seau(session: Session, categorie: str, fenetre_debut: datetime, plafond: int) -> bool:
    """Incremente atomiquement le seau de la categorie pour cette fenetre si strictement sous le plafond (une seule
    instruction SQL : jamais de depassement, meme sous forte concurrence)."""
    stmt = _upsert(session, CompteurEnvoi).values(categorie=categorie, fenetre_debut=fenetre_debut, nombre=1)
    stmt = (
        stmt.on_conflict_do_update(
            index_elements=["categorie", "fenetre_debut"],
            set_={"nombre": CompteurEnvoi.__table__.c.nombre + 1},
            where=CompteurEnvoi.__table__.c.nombre < plafond,
        ).returning(CompteurEnvoi.nombre)
    )
    return session.exec(stmt).first() is not None


def consommer(categorie: str, plafond: int) -> bool:
    """Compte un appel dans le seau horaire de la categorie ; False quand le plafond de l'heure est atteint."""
    with Session(engine_annexe) as session:
        accorde = _incrementer_seau(session, categorie, _fenetre_debut(utcnow()), plafond)
        session.commit()
    return accorde


def purger_compteurs_notification(now: datetime | None = None, *, db_engine=None, lot: int = PURGE_LOT_COMPTEURS) -> int:
    """Supprime par lots bornes les echeances expirees et les seaux de fenetres closes (planificateur, reminders.tick).

    FOR UPDATE SKIP LOCKED (comme auth._supprimer_lot_jetons_revoques_expires), ordre stable (cle, puis categorie et
    fenetre_debut) : une purge concurrente ne bloque jamais sur une ligne verrouillee par autoriser_notification (cle_alerte
    puis cle_ticket ou cle_accuse) et ne peut donc jamais former d'interblocage (40P01) avec elle ; elle saute la ligne et la
    reprend au prochain passage. Ne manipule que des cles opaques et des horodatages (aucune adresse ni contenu de mail)."""
    maintenant = now or utcnow()
    limite_seau = maintenant - timedelta(seconds=HEURE_SEC)
    eng = db_engine or engine_annexe
    with Session(eng) as session:
        a_purger_e = (
            select(EcheanceNotification.cle).where(EcheanceNotification.expire_le <= maintenant)
            .order_by(EcheanceNotification.cle).limit(lot).with_for_update(skip_locked=True)
        )
        n1 = session.exec(
            delete(EcheanceNotification).where(EcheanceNotification.cle.in_(a_purger_e))
            .execution_options(synchronize_session=False)
        ).rowcount or 0
        a_purger_c = (
            select(CompteurEnvoi.categorie, CompteurEnvoi.fenetre_debut)
            .where(CompteurEnvoi.fenetre_debut <= limite_seau)
            .order_by(CompteurEnvoi.categorie, CompteurEnvoi.fenetre_debut).limit(lot).with_for_update(skip_locked=True)
        )
        cles_c = [tuple(ligne) for ligne in session.exec(a_purger_c).all()]
        n2 = 0
        if cles_c:
            n2 = session.exec(
                delete(CompteurEnvoi).where(tuple_(CompteurEnvoi.categorie, CompteurEnvoi.fenetre_debut).in_(cles_c))
                .execution_options(synchronize_session=False)
            ).rowcount or 0
        session.commit()
        return int(n1) + n2


def reserver_place_expediteur_inconnu(session: Session, adresse: str, acteur: str) -> None:
    """Plafond par expediteur d'une adresse sans fiche salarie (5 par heure glissante, ou celui des salaries s'il est plus
    bas) : sous le total des inconnus, pour qu'une seule adresse ne l'epuise pas.

    Aucune ligne salarie a compter ni a verrouiller : chaque creation reserve une des N places de l'adresse dans
    `echeance_notification`, cle HMAC (jamais l'adresse en clair), dans la transaction de l'appelant : abandonnee, la place
    est rendue. Les places sont prises par rang croissant (pas d'interblocage) et purgees avec les autres echeances."""
    maximum = min(reglage("tickets_email") or PLAFOND_PAR_ADRESSE_INCONNUE, PLAFOND_PAR_ADRESSE_INCONNUE)
    maintenant = utcnow()
    empreinte = cle_echeance("inconnu", adresse)
    cles = [cle_echeance("inconnu", adresse, rang) for rang in range(maximum)]
    prises = dict(session.exec(select(EcheanceNotification.cle, EcheanceNotification.expire_le).where(
        EcheanceNotification.cle.in_(cles), EcheanceNotification.expire_le > maintenant)).all())
    for cle in cles:
        if cle not in prises and _reclamer_echeance(session, cle, maintenant, maintenant + timedelta(seconds=HEURE_SEC)):
            return
    session.rollback()
    fin = min(prises.values(), default=maintenant + timedelta(seconds=HEURE_SEC))
    reste = max(1, min(HEURE_SEC, math.ceil((fin - maintenant).total_seconds())))
    tracer_plafond("ticket_plafond_email_inconnu", f"expediteur#{empreinte[:12]}", f"plafond={maximum}/h", acteur=acteur)
    raise HTTPException(429, REFUS_PAR_EXPEDITEUR, headers={"Retry-After": str(reste)})


def autoriser_notification(
    ticket_id: int, destinataire: str, categorie: str, *, regroupement: str | None = None, db_engine=None,
) -> bool:
    """Decide si un e-mail de notification part : toutes les conditions sont verifiees puis consommees d'une seule traite.

    - un e-mail par (ticket, destinataire, categorie) toutes les 10 minutes ; avec `regroupement` (identifiant opaque d'une
      campagne qualifiee, fourni par le regroupement de campagne), un seul par (campagne, destinataire, categorie) et par
      24 h, quel que soit le ticket : point d'accroche du lot de regroupement ;
    - accuse : un par salarie et par fenetre (KIKAN_ACCUSE_FENETRE_MIN) ;
    - un plafond horaire par categorie (seau), compte **par alerte** (ticket ou campagne) et non par destinataire : une alerte
      envoyee a dix comptes informatique use un seul emplacement, et le refus d'un seau ne touche jamais les autres.

    Persiste dans `echeance_notification` et `compteur_envoi` (survit a un redemarrage, vaut pour toutes les instances)."""
    dest = destinataire.strip().lower()
    maintenant = utcnow()
    if regroupement:
        cle_ticket, duree_ticket = cle_echeance("campagne", regroupement, dest, categorie), CAMPAGNE_FENETRE_SEC
    else:
        cle_ticket, duree_ticket = cle_echeance("ticket", ticket_id, dest, categorie), COOLDOWN_TICKET_SEC
    cle_accuse = cle_echeance("accuse", dest) if categorie == ACCUSE else None
    cle_alerte = cle_echeance("alerte", categorie, regroupement or ticket_id)
    plafond = reglage(categorie)
    fenetre_debut = _fenetre_debut(maintenant)

    eng = db_engine or engine_annexe
    with Session(eng) as session:
        if _echeance_active(session, cle_ticket, maintenant):
            return False
        if cle_accuse and _echeance_active(session, cle_accuse, maintenant):
            return False

        reclame = _reclamer_echeance(session, cle_alerte, maintenant, maintenant + timedelta(seconds=duree_ticket))
        envoye = True
        if reclame and not _incrementer_seau(session, categorie, fenetre_debut, plafond):
            session.rollback()
            envoye = False
        if envoye:
            _fixer_echeance(session, cle_ticket, maintenant + timedelta(seconds=duree_ticket))
            if cle_accuse:
                _fixer_echeance(session, cle_accuse, maintenant + timedelta(minutes=reglage("accuse_fenetre")))
            session.commit()
            return True
    tracer_plafond("notifications_plafond", categorie, f"seau={categorie} plafond={plafond}/h")
    return False


def _debut_fenetre_pleine(session: Session, user_id: int, maximum: int, maintenant):
    """Date du `maximum`-ieme ticket e-mail le plus recent de l'heure (None si le plafond n'est pas atteint)."""
    return session.exec(
        select(Ticket.cree_le)
        .where(Ticket.user_id == user_id, Ticket.canal == "email", Ticket.cree_le > maintenant - timedelta(seconds=HEURE_SEC))
        .order_by(Ticket.cree_le.desc())
        .offset(maximum - 1)
        .limit(1)
    ).first()


def _refuser_plafond_tickets(session: Session, user_id: int, acteur: str, maximum: int, n_ieme, maintenant) -> None:
    # La transaction est close avant l'audit (connexion annexe) : ni verrou ni connexion du pool ne restent retenus.
    session.rollback()
    reste = max(1, min(HEURE_SEC, math.ceil((n_ieme + timedelta(seconds=HEURE_SEC) - maintenant).total_seconds())))
    tracer_plafond("ticket_plafond_email", f"salarie#{user_id}", f"plafond={maximum}/h", acteur=acteur)
    raise HTTPException(429, REFUS_PAR_EXPEDITEUR, headers={"Retry-After": str(reste)})


def verifier_plafond_tickets_email(session: Session, user_id: int, acteur: str) -> None:
    """429 si cet expediteur (salarie resolu par son adresse) a deja cree le maximum de tickets par e-mail sur la derniere heure.

    Le compte se fait sur les tickets enregistres : il survit au redemarrage et vaut pour toutes les instances. Un autre
    expediteur n'est jamais touche. Premier controle sans verrou : une rafale deja au plafond ne se serialise pas sur la fiche
    du salarie. Sous le plafond, la ligne du salarie est verrouillee (rang 3 de ordre_verrous.py) jusqu'a la fin de la
    transaction de creation et le compte est refait : deux mails simultanes du meme expediteur ne passent pas ensemble."""
    maximum = reglage("tickets_email")
    if maximum <= 0:
        return
    maintenant = utcnow()
    n_ieme = _debut_fenetre_pleine(session, user_id, maximum, maintenant)
    if n_ieme is not None:
        _refuser_plafond_tickets(session, user_id, acteur, maximum, n_ieme, maintenant)
    session.exec(select(User.id).where(User.id == user_id).with_for_update()).all()
    maintenant = utcnow()
    n_ieme = _debut_fenetre_pleine(session, user_id, maximum, maintenant)
    if n_ieme is not None:
        _refuser_plafond_tickets(session, user_id, acteur, maximum, n_ieme, maintenant)
