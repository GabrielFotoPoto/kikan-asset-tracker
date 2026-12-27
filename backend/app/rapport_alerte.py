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

"""Alerte sur un rapport de revue d'acces scelle altere (PDF dont l'empreinte ne correspond plus).

A chaque detection (ecran ou /v1) : une trace d'audit avec des identifiants techniques seulement (revue, compte ou jeton
qui lisait). Une fois par revue et par periode ANTI_RAFALE : un e-mail aux comptes informatique (memes destinataires que
les alertes de securite des tickets), sans aucune donnee de salarie. Un client qui relit le rapport en boucle n'envoie donc
qu'un e-mail par jour et par revue. L'appelant recoit toujours le meme 409 neutre.
"""
import logging
import threading
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlmodel import Session, func, select

from . import appsettings, journal_securise, mailer, revue_periode, tickets
from .audit import audit, ecrire_dans_session
from .docname import heure_locale
from .i18n import tr
from .langue import LANGUE_DEFAUT, LANGUES, langue_instance
from .models import AuditLog, utcnow

log = logging.getLogger("kikan.rapport_alerte")

ACTION_DETECTION = "revue_rapport_altere"
ACTION_ALERTE = "revue_rapport_altere_alerte"
ACTION_ECHEC = "revue_rapport_alerte_echec"
ANTI_RAFALE = timedelta(hours=24)
# Verrou consultatif (cle a deux entiers : domaine, revue) : deux detections simultanees n'envoient qu'une alerte.
VERROU_DOMAINE = 7301


def cible(revue_id: int) -> str:
    return f"revues/{revue_id}"


def alerte_due(derniere_alerte: datetime | None, maintenant: datetime, delai: timedelta = ANTI_RAFALE) -> bool:
    return derniere_alerte is None or maintenant - derniere_alerte >= delai


FORMAT_DATE_HEURE = {"fr": "%d/%m/%Y %H:%M", "en": "%d/%m/%Y %H:%M"}


def message(revue_id: int, detecte_le: datetime, base_url: str, langue: str = LANGUE_DEFAUT,
            heures: int | None = None) -> tuple[str, str]:
    """Sujet et corps de l'e-mail : numero de revue, date de detection et lien, rien d'autre (ni titre libre, ni salarie)."""
    langue = langue if langue in LANGUES else LANGUE_DEFAUT
    lien = f"{base_url}/revues" if base_url else "/revues"
    quand = heure_locale(detecte_le).strftime(FORMAT_DATE_HEURE[langue])
    heures_eff = int(ANTI_RAFALE.total_seconds() // 3600) if heures is None else heures
    sujet = tr("mails_exploitation.alerte_rapport.sujet", langue, revue_id=revue_id)
    corps = "\n".join([
        tr("mails_exploitation.alerte_rapport.intro", langue, revue_id=revue_id),
        "",
        tr("mails_exploitation.alerte_rapport.revue", langue, revue_id=revue_id),
        tr("mails_exploitation.alerte_rapport.detecte_le", langue, quand=quand),
        tr("mails_exploitation.alerte_rapport.consulter", langue, lien=lien),
        "",
        tr("mails_exploitation.alerte_rapport.detail", langue),
        tr("mails_exploitation.alerte_rapport.frequence", langue, heures=heures_eff),
        "",
        tr("mails_exploitation.alerte_rapport.pied", langue),
    ])
    return sujet, corps


def _derniere_alerte(session: Session, revue_id: int) -> datetime | None:
    return session.exec(select(func.max(AuditLog.ts)).where(AuditLog.action == ACTION_ALERTE,
                                                            AuditLog.target == cible(revue_id))).one()


def _reserver_alerte(session: Session, revue_id: int, nb_destinataires: int, maintenant: datetime,
                     delai: timedelta | None = None) -> bool:
    """Sous verrou : enregistre l'alerte si aucune n'est partie pendant le delai anti-rafale, et dit si l'e-mail doit partir."""
    session.execute(text("select pg_advisory_xact_lock(:d, :r)"), {"d": VERROU_DOMAINE, "r": revue_id})
    if delai is None:
        heures = (revue_periode.lire_rapport_alerte_heures(appsettings.get(session, revue_periode.CLE_RAPPORT_ALERTE))
                  if hasattr(session, "get") else revue_periode.RAPPORT_ALERTE_HEURES)
        delai = timedelta(hours=heures)
    if not alerte_due(_derniere_alerte(session, revue_id), maintenant, delai=delai):
        session.rollback()
        return False
    ecrire_dans_session(session, "systeme", ACTION_ALERTE, target=cible(revue_id),
                        detail=f"{nb_destinataires} destinataire(s)", ts=maintenant)
    session.commit()
    return True


def _envoyer(cfg: mailer.MailConfig, destinataires: list[str], sujet: str, corps: str, revue_id: int) -> None:
    for destinataire in destinataires:  # un message par compte : aucun destinataire ne voit les autres adresses
        try:
            mailer.send(cfg, [destinataire], sujet, corps)
        except Exception as exc:  # noqa: BLE001  (jamais d'adresse ni de message d'erreur dans le journal)
            log.warning("Alerte de rapport altere non envoyee pour la revue %s : %s", revue_id, type(exc).__name__)
            audit("systeme", ACTION_ECHEC, target=cible(revue_id), detail=type(exc).__name__)


def signaler(session: Session, revue_id: int, acteur: str, detail: str | None = None) -> bool:
    """Trace la detection puis, si l'anti-rafale le permet, envoie l'alerte en tache de fond. Vrai si un e-mail part."""
    maintenant = utcnow()
    audit(acteur, ACTION_DETECTION, target=cible(revue_id), status=409, detail=detail)
    heures = (revue_periode.lire_rapport_alerte_heures(appsettings.get(session, revue_periode.CLE_RAPPORT_ALERTE))
              if hasattr(session, "get") else revue_periode.RAPPORT_ALERTE_HEURES)
    try:
        cfg = mailer.load_config(session)
        destinataires = tickets.destinataires_alerte_securite(session)
        if not (cfg.actif and cfg.pret and destinataires):
            return False
        if not _reserver_alerte(session, revue_id, len(destinataires), maintenant):
            return False
    except Exception as exc:  # noqa: BLE001  (l'alerte ne doit jamais changer la reponse 409)
        session.rollback()
        journal_securise.erreur(log, "Alerte de rapport altere impossible a preparer (revue %s, %s)", revue_id,
                                type(exc).__name__, exc=exc)
        return False
    langue = langue_instance(session) if hasattr(session, "get") else LANGUE_DEFAUT
    sujet, corps = message(revue_id, maintenant, mailer.public_url(), langue=langue, heures=heures)
    threading.Thread(target=_envoyer, args=(cfg, destinataires, sujet, corps, revue_id), daemon=True,
                     name="kikan-alerte-rapport").start()
    return True
