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

Deux mecanismes, volontairement sobres :
- plafond de creations par expediteur (canal e-mail) : compte les tickets en base (donc survit au redemarrage et vaut pour
  toutes les instances), refus 429 avec Retry-After ;
- seaux d'envoi d'e-mails en memoire (fenetre glissante d'une heure) : un seau par categorie de notification, pour qu'un
  flot de messages sans gravite ne prive jamais un vrai incident de son alerte. Les compteurs sont vides au redemarrage
  (et propres a chaque instance) : c'est une limite connue, documentee dans docs/TICKETS.md.

Aucune adresse e-mail ni contenu de message dans le journal d'audit : seulement le nom du seau ou l'identifiant interne
du salarie, au plus une fois par heure et par cible (les refus supplementaires sont comptes et cites dans la trace suivante).
"""
from __future__ import annotations

import math
import os
import threading
import time
from collections import deque
from datetime import timedelta

from fastapi import HTTPException
from sqlmodel import Session, select

from .audit import audit
from .models import Ticket, User, utcnow

HEURE_SEC = 3600
CAMPAGNE_FENETRE_SEC = 24 * HEURE_SEC  # une alerte par campagne qualifiee et par categorie : voir regroupement
COOLDOWN_TICKET_SEC = 600              # un e-mail par ticket, destinataire et categorie toutes les 10 minutes
PURGE_SEUIL = 2000                     # au-dela, les entrees expirees sont purgees (empreinte memoire bornee)
PURGE_INTERVALLE_SEC = 60              # au plus un balayage par minute : le verrou ne reste pas tenu a chaque envoi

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
}

_VERROU = threading.Lock()
_ECHEANCES: dict[tuple, float] = {}              # cle -> instant (monotonic) de fin de la fenetre
_SEAUX: dict[str, deque[float]] = {}             # categorie -> instants des envois de la derniere heure
_TRACES: dict[tuple[str, str], tuple[float, int]] = {}  # (action, cible) -> (dernier audit, refus depuis)
_DERNIERE_PURGE = [0.0]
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


def reinitialiser() -> None:
    """Vide tous les compteurs (tests)."""
    with _VERROU:
        _ECHEANCES.clear()
        _SEAUX.clear()
        _TRACES.clear()
        _DERNIERE_PURGE[0] = 0.0
        _DERNIERE_PURGE_TRACES[0] = 0.0


def _purger(maintenant: float) -> None:
    if maintenant - _DERNIERE_PURGE[0] < PURGE_INTERVALLE_SEC:
        return
    _DERNIERE_PURGE[0] = maintenant
    for cle in [c for c, fin in _ECHEANCES.items() if fin <= maintenant]:
        del _ECHEANCES[cle]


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


def autoriser_notification(
    ticket_id: int, destinataire: str, categorie: str, *, regroupement: str | None = None,
) -> bool:
    """Decide si un e-mail de notification part : toutes les conditions sont verifiees puis consommees d'un seul bloc.

    - un e-mail par (ticket, destinataire, categorie) toutes les 10 minutes ; avec `regroupement` (identifiant opaque d'une
      campagne qualifiee, fourni par le regroupement de campagne), un seul par (campagne, destinataire, categorie) et par
      24 h, quel que soit le ticket : point d'accroche du lot de regroupement ;
    - accuse : un par salarie et par fenetre (KIKAN_ACCUSE_FENETRE_MIN) ;
    - un plafond horaire par categorie (seau), compte **par alerte** (ticket ou campagne) et non par destinataire : une alerte
      envoyee a dix comptes informatique use un seul emplacement, et le refus d'un seau ne touche jamais les autres."""
    dest = destinataire.strip().lower()
    maintenant = time.monotonic()
    if regroupement:
        cle_ticket, duree_ticket = ("campagne", regroupement, dest, categorie), CAMPAGNE_FENETRE_SEC
    else:
        cle_ticket, duree_ticket = ("ticket", ticket_id, dest, categorie), COOLDOWN_TICKET_SEC
    cle_accuse = ("accuse", dest)
    cle_alerte = ("alerte", categorie, regroupement or ticket_id)
    plafond = reglage(categorie)
    with _VERROU:
        if len(_ECHEANCES) > PURGE_SEUIL:
            _purger(maintenant)
        if _ECHEANCES.get(cle_ticket, 0.0) > maintenant:
            return False
        if categorie == ACCUSE and _ECHEANCES.get(cle_accuse, 0.0) > maintenant:
            return False
        seau = _SEAUX.setdefault(categorie, deque())
        while seau and seau[0] <= maintenant - HEURE_SEC:
            seau.popleft()
        emplacement_deja_pris = _ECHEANCES.get(cle_alerte, 0.0) > maintenant   # un autre destinataire de la meme alerte
        plein = len(seau) >= plafond and not emplacement_deja_pris
        if not plein:
            if not emplacement_deja_pris:
                seau.append(maintenant)
                _ECHEANCES[cle_alerte] = maintenant + duree_ticket
            _ECHEANCES[cle_ticket] = maintenant + duree_ticket
            if categorie == ACCUSE:
                _ECHEANCES[cle_accuse] = maintenant + reglage("accuse_fenetre") * 60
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
    raise HTTPException(
        429, "Trop de tickets créés par e-mail pour cet expéditeur : réessayez plus tard",
        headers={"Retry-After": str(reste)},
    )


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
