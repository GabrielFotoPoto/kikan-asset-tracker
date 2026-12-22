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
"""Regroupement de campagne : un hameconnage de masse arrive par dizaines de mails identiques, qui ne doivent pas devenir
autant de tickets. Dans une fenetre reglable (48 h par defaut, 24 a 72 h) et a partir d'un seuil reglable de tickets identiques
ouverts (5 par defaut), les mails suivants ne creent plus rien : ils rejoignent le PREMIER ticket de la campagne, incrementent
`tickets.nb_mails` et ajoutent une note interne. Sous le seuil, chaque mail garde son ticket.

Empreinte : HMAC-SHA-256 (cle derivee de KIKAN_SECRET_KEY, jamais stockee) de l'entite, du domaine de l'expediteur et de l'objet
normalise (prefixes RE/TR/FW retires, casse, accents et ponctuation ignores). Seule l'empreinte est gardee : ni l'objet, ni
l'adresse, ni le texte du mail ne sont ecrits, ni dans un journal. Le lien principal du mail n'entre pas dans l'empreinte (un
lien interne commun a des demandes sans rapport les fondrait en un seul ticket).

Prudence : seuil de 5 tickets avant tout regroupement, fenetre a 0 = desactive ; canal e-mail seulement ; jamais un signalement de securite (le mail garde son
propre ticket) ; l'entite fait partie de l'empreinte (aucun regroupement entre entites) ; un ticket resolu, clos ou hors fenetre
n'accueille plus rien et ne compte plus pour le seuil (sous le seuil, le mail suivant cree de nouveau son ticket). Rien n'est applique en nature securite : le regroupement ne
change ni la nature, ni la criticite, ni le niveau de securite du parent.

Concurrence : verrou consultatif de brique `pg_advisory_xact_lock(VERROU_BRIQUE, hashtext(empreinte))`, rang 1 de
`ordre_verrous.py`, pris avant toute ligne ; la ligne du parent (rang 7) est ensuite verrouillee.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import unicodedata
from datetime import datetime, timedelta

from sqlalchemy import func, text
from sqlmodel import Session, select

from . import appsettings, auth
from .models import Ticket, TicketComment, TicketMailRegroupe, TicketNature, utcnow
from .tickets import CRITICITES

FENETRE_KEY = "tickets_campagne_fenetre_h"
FENETRE_DESACTIVE = 0
FENETRE_MIN, FENETRE_MAX = 24, 72
FENETRE_DEFAUT = 48  # reglage jamais ecrit : actif, mais seulement au-dela du seuil
SEUIL_KEY = "tickets_campagne_seuil"
SEUIL_MIN, SEUIL_MAX, SEUIL_DEFAUT = 1, 50, 5
VERROU_BRIQUE = 4_100_851  # une cle par brique, voir ordre_verrous.py (rang 1)
STATUTS_OUVERTS = ("nouveau", "en_cours", "en_attente")
NOTES_MAX = 25  # au-dela, le compteur continue mais la fiche ne se remplit plus d'une note par mail
OBJET_MIN = 12  # un objet trop court ou generique ("Demande par e-mail") regrouperait des demandes sans rapport
OBJETS_GENERIQUES = frozenset({"demande par e mail", "demande par email", "sans objet", "no subject"})
_DOMAINE_CLE = b"kikan-campagne-v1"
_PREFIXES_RE = re.compile(r"^\s*(?:(?:re|tr|fw|fwd|rv|aw|wg)\s*:\s*)+", re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def fenetre_heures(session: Session) -> int:
    """Fenetre en heures : 48 si le reglage n'a jamais ete ecrit, 0 = desactive. Une valeur ecrite mais illisible ou hors bornes
    (reglage corrompu) vaut desactive : refus par defaut."""
    brut = appsettings.get(session, FENETRE_KEY)
    if brut is None:
        return FENETRE_DEFAUT
    if not brut.isdigit():
        return FENETRE_DESACTIVE
    h = int(brut)
    return h if h == FENETRE_DESACTIVE or FENETRE_MIN <= h <= FENETRE_MAX else FENETRE_DESACTIVE


def seuil_mails(session: Session) -> int:
    """Nombre de tickets de la campagne a partir duquel les mails suivants sont regroupes (5 par defaut). Illisible : defaut."""
    brut = appsettings.get(session, SEUIL_KEY)
    if brut is None or not brut.isdigit() or not SEUIL_MIN <= int(brut) <= SEUIL_MAX:
        return SEUIL_DEFAUT
    return int(brut)


def normaliser_objet(titre: str | None) -> str:
    sans_prefixe = _PREFIXES_RE.sub("", titre or "")
    sans_accent = "".join(c for c in unicodedata.normalize("NFKD", sans_prefixe) if not unicodedata.combining(c))
    return _NON_ALNUM_RE.sub(" ", sans_accent.casefold()).strip()


def objet_regroupable(objet_normalise: str) -> bool:
    return len(objet_normalise) >= OBJET_MIN and objet_normalise not in OBJETS_GENERIQUES


def domaine_expediteur(adresse: str | None) -> str | None:
    if not adresse or "@" not in adresse:
        return None
    domaine = adresse.rsplit("@", 1)[1].strip().lower()
    return domaine or None


def calculer_empreinte(entite_id: int | None, domaine: str, objet_normalise: str) -> str:
    cle = hmac.new(auth.SECRET.encode("utf-8"), _DOMAINE_CLE, hashlib.sha256).digest()
    charge = "\x1f".join((str(entite_id or 0), domaine, objet_normalise)).encode("utf-8")
    return hmac.new(cle, charge, hashlib.sha256).hexdigest()


def empreinte_du_mail(
    session: Session, *, canal: str, signaler_securite: bool, nature_code: str, criticite: str, titre: str | None,
    adresse_demandeur: str | None, entite_id: int | None, expediteur_inconnu: bool = False,
) -> str | None:
    """Empreinte du mail s'il peut etre regroupe, sinon None (le mail suit alors le chemin ordinaire, qui valide tout)."""
    if canal != "email" or signaler_securite or fenetre_heures(session) == FENETRE_DESACTIVE:
        return None
    domaine = domaine_expediteur(adresse_demandeur)
    objet = normaliser_objet(titre)
    if domaine is None or not objet_regroupable(objet):
        return None
    nature = session.exec(select(TicketNature).where(TicketNature.code == nature_code)).first()
    if nature is None or not nature.actif or nature.signale_securite:
        return None
    if criticite not in CRITICITES:
        return None
    if expediteur_inconnu:  # jamais fondu avec une campagne de salaries, qui perdraient leur ticket et leur accuse
        domaine = f"inconnu:{domaine}"
    return calculer_empreinte(entite_id, domaine, objet)


def verrouiller(session: Session, empreinte: str) -> None:
    session.execute(text("SELECT pg_advisory_xact_lock(:brique, hashtext(:e))"), {"brique": VERROU_BRIQUE, "e": empreinte})


def mail_deja_regroupe(session: Session, systeme: str, externe_id: str) -> TicketMailRegroupe | None:
    return session.exec(select(TicketMailRegroupe).where(
        TicketMailRegroupe.systeme == systeme, TicketMailRegroupe.externe_id == externe_id)).first()


def trouver_parent(session: Session, empreinte: str, now: datetime) -> Ticket | None:
    """Ticket qui accueille le mail, ou None (le mail cree alors son propre ticket).

    Les tickets de la campagne sont les tickets ouverts de meme empreinte crees dans la fenetre. Tant qu'il y en a moins que le
    seuil, chaque mail garde son ticket ; a partir du seuil, les mails suivants rejoignent le PREMIER ticket de la campagne (le
    plus ancien encore ouvert : celui qui ancre la fenetre, le meme pour tous les mails, donc stable). Les tickets deja crees ne
    sont pas fusionnes apres coup. Verrouille (rang 7). Limite connue : un agent peut resoudre un ticket de la campagne entre le decompte et la selection (le verrou consultatif ne le couvre pas) ; le mail est alors regroupe avec un ticket ouvert de moins que le seuil, sans perte ni double compte (SECURITY.md). Aucun parent si le regroupement vient d'etre desactive."""
    fenetre_h = fenetre_heures(session)
    if fenetre_h == FENETRE_DESACTIVE:
        return None
    criteres = (Ticket.empreinte_campagne == empreinte, Ticket.anonymise_le.is_(None),
                Ticket.statut.in_(STATUTS_OUVERTS), Ticket.cree_le >= now - timedelta(hours=fenetre_h))
    if session.exec(select(func.count()).select_from(Ticket).where(*criteres)).one() < seuil_mails(session):
        return None
    return session.exec(select(Ticket).where(*criteres).order_by(Ticket.cree_le, Ticket.id).limit(1).with_for_update()).first()


def regrouper(session: Session, parent: Ticket, *, systeme: str, externe_id: str, nature_code: str, criticite: str,
              suspicion: str = "aucune", now: datetime | None = None) -> int:
    """Compte un mail de plus dans `parent` (verrouille par l'appelant) et ajoute une note interne ; renvoie nb_mails.
    Ne cree aucun ticket et ne modifie ni nature, ni criticite, ni niveau de securite. Seule exception, vers plus de prudence : un mail
    suspect rejoignant un parent sans suspicion ni qualification la lui donne (le parent compte une fois dans « Securite a qualifier »,
    et la suspicion d'un mail ne se perd pas parce qu'un mail anodin l'a precede). Un parent dont l'informatique a ecarte la
    suspicion (« ecartee ») la garde : sa decision tient pour toute la campagne."""
    now = now or utcnow()
    parent.nb_mails += 1
    parent.maj_le = now
    if suspicion != "aucune" and parent.suspicion_securite == "aucune" and parent.niveau_securite == "aucun":
        parent.suspicion_securite = suspicion
    session.add(parent)
    session.add(TicketMailRegroupe(ticket_id=parent.id, systeme=systeme, externe_id=externe_id, recu_le=now))
    note = None
    if parent.nb_mails <= NOTES_MAX:
        note = (f"Mail n°{parent.nb_mails} de la même campagne reçu le {now:%Y-%m-%d %H:%M} UTC (nature annoncée : "
                f"{nature_code}, criticité annoncée : {criticite}). Aucun ticket créé.")
    elif parent.nb_mails == NOTES_MAX + 1:
        note = (f"Plus d'une note par mail au-delà de {NOTES_MAX} mails : le compteur nb_mails continue de croître, "
                "sans nouvelle note.")
    if note:
        session.add(TicketComment(ticket_id=parent.id, auteur_account_id=None, interne=True, contenu=note, cree_le=now))
    session.flush()
    return parent.nb_mails
