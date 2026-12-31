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

"""Dossier de securite des tickets par l'API /v1 (lot 1c-tickets-securite).

Reutilise les fonctions metier de l'ecran (tickets.changer_niveau_securite, tickets.modifier_dossier_securite).
Toute ecriture passe par la confirmation humaine prouvee cote serveur (0c) par un compte informatique delegant ;
un jeton outil est refuse en ecriture (403), meme en simulation.
Minimisation RGPD : aucun identifiant interne de compte operateur (qualifie_par_account_id, escalade_par_account_id)
ni donnee nominative n'est expose dans /v1 ; le journal trace l'action et la reference du ticket sans contenu libre.
"""
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func
from sqlmodel import Session, select

from . import arrivees, parametrage_regles as regles, tickets
from .confirmation_regles import empreinte_etat
from .models import Account, Ticket, TicketSecurityDetail
from .resultats import INCHANGE, MODIFIE
from .scope import Scope

ECRITURE_SECURITE_HUMAINE = (
    "La qualification et l'instruction sécurité d'un ticket exigent une validation humaine par un compte informatique "
    "(jeton assistant sous délégation)"
)
TICKET_INTROUVABLE = "Ticket introuvable"

CHAMPS_DOSSIER = (
    "sous_categorie",
    "violation_donnees_potentielle",
    "date_decouverte_violation",
    "notification_dpo_le",
    "notification_cnil_requise",
    "confine_le",
    "cause_racine",
    "actions_correctives",
)


def _verifier_ecriture(profil: str) -> None:
    if profil not in regles.PROFILS_ADMIN:
        raise arrivees.RefusDeRole(403, ECRITURE_SECURITE_HUMAINE)


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


def _trouver_ticket(session: Session, scope: Scope, reference: str, *, verrou: bool = False) -> Ticket:
    ref = (reference or "").strip().upper()
    stmt = select(Ticket).where(func.upper(Ticket.reference) == ref, Ticket.anonymise_le.is_(None))
    ticket = session.exec(stmt).first()
    if ticket is None or not scope.allows(ticket.entite_id):   # avant tout verrou : hors portee, ni attente ni indice
        raise arrivees.Refus(404, TICKET_INTROUVABLE)
    if verrou:   # puis relu sous verrou : il a pu sortir de la portee pendant l'attente
        ticket = session.exec(stmt.with_for_update().execution_options(populate_existing=True)).first()
        if ticket is None or not scope.allows(ticket.entite_id):
            raise arrivees.Refus(404, TICKET_INTROUVABLE)
    return ticket


def _lire_dossier(session: Session, ticket_id: int, *, verrou: bool = False) -> TicketSecurityDetail | None:
    stmt = select(TicketSecurityDetail).where(TicketSecurityDetail.ticket_id == ticket_id)
    if verrou:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return session.exec(stmt).first()


def _vue_securite(ticket: Ticket, sec: TicketSecurityDetail | None) -> dict[str, Any]:
    return {
        "ticket_id": ticket.id,
        "reference": ticket.reference,
        "niveau_securite": ticket.niveau_securite,
        "dossier_present": sec is not None,
        "signale_le": sec.signale_le if sec else None,
        "signale_par": sec.signale_par if sec else None,
        "qualifie_le": sec.qualifie_le if sec else None,
        "qualification_sec": sec.qualification_sec if sec else None,
        "sous_categorie": sec.sous_categorie if sec else None,
        "escalade_le": sec.escalade_le if sec else None,
        "violation_donnees_potentielle": bool(sec.violation_donnees_potentielle) if sec else False,
        "date_decouverte_violation": sec.date_decouverte_violation if sec else None,
        "notification_dpo_le": sec.notification_dpo_le if sec else None,
        "notification_cnil_requise": sec.notification_cnil_requise if sec else None,
        "confine_le": sec.confine_le if sec else None,
        "cause_racine": sec.cause_racine if sec else None,
        "actions_correctives": sec.actions_correctives if sec else None,
        "nb_retrogradations": (sec.nb_retrogradations or 0) if sec else 0,
    }


def _situation(ticket: Ticket, sec: TicketSecurityDetail | None) -> dict[str, Any]:
    return {
        "ticket_id": ticket.id,
        "statut": ticket.statut,
        "niveau_securite": ticket.niveau_securite,
        "dossier_present": sec is not None,
        "sous_categorie": sec.sous_categorie if sec else None,
        "violation_donnees_potentielle": bool(sec.violation_donnees_potentielle) if sec else False,
        "date_decouverte_violation": _iso(sec.date_decouverte_violation) if sec else None,
        "notification_dpo_le": _iso(sec.notification_dpo_le) if sec else None,
        "notification_cnil_requise": sec.notification_cnil_requise if sec else None,
        "confine_le": _iso(sec.confine_le) if sec else None,
        "cause_racine": sec.cause_racine if sec else None,
        "actions_correctives": sec.actions_correctives if sec else None,
        "nb_retrogradations": (sec.nb_retrogradations or 0) if sec else 0,
    }


def lire_securite(session: Session, scope: Scope, reference: str) -> tuple[dict[str, Any], Ticket]:
    ticket = _trouver_ticket(session, scope, reference)
    sec = _lire_dossier(session, ticket.id)
    return _vue_securite(ticket, sec), ticket


def qualifier_niveau(
    session: Session,
    scope: Scope,
    reference: str,
    item: dict[str, Any],
    *,
    profil: str,
    account: Account | None,
    acteur: str,
    ecrire_audit: bool = False,
) -> dict[str, Any]:
    _verifier_ecriture(profil)
    tickets.retenir_comptes(session, account.id if account is not None else None)   # la demande le cite : avant le ticket
    ticket = _trouver_ticket(session, scope, reference, verrou=True)
    sec_avant = _lire_dossier(session, ticket.id, verrou=True)
    situation = _situation(ticket, sec_avant)
    niveau_avant = ticket.niveau_securite
    sous_cat_avant = sec_avant.sous_categorie if sec_avant else None
    try:
        ticket, sec = tickets.changer_niveau_securite(
            session,
            account,
            ticket.id,
            str(item.get("niveau_securite") or ""),
            sous_categorie=item.get("sous_categorie"),
            actor_name=acteur,
            commit=False,
            ecrire_audit=ecrire_audit,
        )
    except HTTPException as exc:
        raise arrivees.Refus(exc.status_code, str(exc.detail)) from exc

    alerte_securite = None
    evenement = tickets.evenement_montee_securite(niveau_avant, ticket.niveau_securite)
    if evenement:   # meme regle et meme libelle que l'ecran ; l'e-mail part au clic (confirmations.valider)
        destinataires = tickets.destinataires_alerte_securite(session)
        if destinataires:
            alerte_securite = {
                "ticket_id": ticket.id,
                "reference": ticket.reference,
                "criticite": ticket.criticite,
                "evenement": evenement,
                "destinataires": destinataires,
            }

    return {
        "resultat": MODIFIE,
        "id": ticket.id,
        "niveau_precedent": niveau_avant,
        "sous_categorie_precedente": sous_cat_avant,
        **_vue_securite(ticket, sec),
        "alerte_securite": alerte_securite,
        "etat": empreinte_etat(situation),
    }


def ecarter_suspicion(session: Session, scope: Scope, reference: str, *, profil: str, account: Account | None) -> dict[str, Any]:
    """Ecarte la suspicion active d'un ticket, sans le qualifier. Ne valide rien et n'ecrit aucune trace : la trace metier est
    rendue a l'appelant (« traces »), qui la scelle avec le clic de la personne. Sans suspicion active : inchange."""
    _verifier_ecriture(profil)
    ticket = _trouver_ticket(session, scope, reference, verrou=True)
    avant = ticket.suspicion_securite
    situation = {"ticket_id": ticket.id, "suspicion_securite": avant}
    try:
        ticket, _ = tickets.effacer_suspicion_securite(session, account, ticket.id, ecrire_audit=False, commit=False)
    except HTTPException as exc:
        raise arrivees.Refus(exc.status_code, str(exc.detail)) from exc
    apres = ticket.suspicion_securite
    return {
        "resultat": MODIFIE if apres != avant else INCHANGE,
        "id": ticket.id,
        "reference": ticket.reference,
        "suspicion_precedente": avant,
        "suspicion_securite": apres,
        "traces": [("ticket_suspicion_effacee", ticket.reference, tickets.detail_suspicion_effacee(avant, apres))]
        if apres != avant else [],
        "etat": empreinte_etat(situation),
    }


def modifier_dossier(
    session: Session,
    scope: Scope,
    reference: str,
    item: dict[str, Any],
    fields_set: set[str],
    *,
    profil: str,
    account: Account | None,
    acteur: str,
    ecrire_audit: bool = False,
) -> dict[str, Any]:
    _verifier_ecriture(profil)
    champs = set(fields_set) & set(CHAMPS_DOSSIER)
    if not champs:
        raise arrivees.Refus(422, "Aucun champ à modifier")
    ticket = _trouver_ticket(session, scope, reference, verrou=True)
    sec_avant = _lire_dossier(session, ticket.id, verrou=True)
    situation = _situation(ticket, sec_avant)
    try:
        sec = tickets.modifier_dossier_securite(
            session,
            account,
            ticket.id,
            fields_set=champs,
            sous_categorie=item.get("sous_categorie"),
            violation_donnees_potentielle=item.get("violation_donnees_potentielle"),
            date_decouverte_violation=item.get("date_decouverte_violation"),
            notification_dpo_le=item.get("notification_dpo_le"),
            notification_cnil_requise=item.get("notification_cnil_requise"),
            confine_le=item.get("confine_le"),
            cause_racine=item.get("cause_racine"),
            actions_correctives=item.get("actions_correctives"),
            actor_name=acteur,
            commit=False,
            ecrire_audit=ecrire_audit,
        )
    except HTTPException as exc:
        raise arrivees.Refus(exc.status_code, str(exc.detail)) from exc

    return {
        "resultat": MODIFIE,
        "id": ticket.id,
        **_vue_securite(ticket, sec),
        "etat": empreinte_etat(situation),
    }
