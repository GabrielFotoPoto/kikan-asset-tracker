# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini).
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
"""Service metier du lot FB.3 : creation d'un ticket de securite depuis une proposition
de fuite fournisseur et suivi des 5 actions a cocher.

Module volontairement distinct de fuites_fournisseurs_service.py pour eviter tout couplage
avec les retouches en cours sur la veille.

Ordre des verrous (voir ordre_verrous.py) :
- creation depuis proposition : Account (rang 4, FOR KEY SHARE via tickets.retenir_comptes)
  -> FuiteProposition (rang 7, FOR UPDATE) -> TicketCompteur / Ticket / FuiteTicketAction (rang 7)
  -> audit_scelle (rang 8) ;
- mise a jour d'une action : Account (rang 4, FOR KEY SHARE) -> Ticket (rang 7, FOR UPDATE)
  -> FuiteTicketAction (rang 7, FOR UPDATE) -> audit_scelle (rang 8).
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from fastapi import HTTPException
from sqlmodel import Session, select

from . import tickets as tickets_svc
from .audit import audit_scelle
from .models import Account, Entite, FuiteProposition, FuiteTicketAction, Ticket, TicketNature, utcnow

CODES_ACTIONS_FUITE: tuple[str, ...] = (
    "contacter_fournisseur",
    "verifier_donnees",
    "renouveler_acces",
    "prevenir_hameconnage",
    "saisir_dpo",
)

_NIVEAUX_CONFIRMES = frozenset({"confirmed", "confirmed_provider"})
_MENTIONS_NIVEAU: dict[str, str] = {
    "confirmed": "Confirmée",
    "confirmed_provider": "Prestataire confirmé",
    "credible": "Revendication, non confirmée (crédible)",
    "potential_provider": "Revendication, non confirmée (prestataire potentiel)",
    "non_confirme": "Revendication, non confirmée",
}


def _mention_niveau(niveau: str, confirme: bool) -> str:
    if niveau in _MENTIONS_NIVEAU:
        return _MENTIONS_NIVEAU[niveau]
    return _MENTIONS_NIVEAU["confirmed"] if confirme else _MENTIONS_NIVEAU["non_confirme"]


def _nature_par_defaut(session: Session) -> TicketNature:
    """Choisit la nature par defaut hors suivi de correctifs (prefere 'autre' active)."""
    autre = session.exec(
        select(TicketNature).where(
            TicketNature.code == "autre",
            TicketNature.actif == True,  # noqa: E712
            TicketNature.suivi_correctif == False,  # noqa: E712
        )
    ).first()
    if autre is not None:
        return autre
    nature = session.exec(
        select(TicketNature)
        .where(
            TicketNature.actif == True,  # noqa: E712
            TicketNature.suivi_correctif == False,  # noqa: E712
        )
        .order_by(TicketNature.ordre, TicketNature.id)
    ).first()
    if nature is None:
        raise HTTPException(409, "Aucune nature de ticket active disponible")
    return nature


def _valider_entite_active(session: Session, entite_id: int | None) -> int | None:
    if entite_id is None:
        return None
    ent = session.exec(
        select(Entite).where(Entite.id == entite_id, Entite.actif == True)  # noqa: E712
    ).first()
    if ent is None:
        raise HTTPException(404, "Entité introuvable")
    return ent.id


def _construire_titre_et_description(
    prop: FuiteProposition,
    *,
    titre_saisi: str | None = None,
    criticite_saisie: str | None = None,
) -> tuple[str, str, str]:
    """Construit titre (<= 200 car.), description sobre (gardant toujours le titre d'origine, sans texte d'article) et criticite."""
    est_confirme = bool(prop.confirme and prop.niveau in _NIVEAUX_CONFIRMES)
    mention = _mention_niveau(prop.niveau, est_confirme)
    prefixe = "Fuite fournisseur - " if est_confirme else "Revendication, non confirmée - "
    titre = titre_saisi if titre_saisi is not None else f"{prefixe}{prop.titre}"[:200]
    criticite = criticite_saisie if criticite_saisie is not None else ("haute" if est_confirme else "moyenne")
    date_pub = prop.publie_le.strftime("%d/%m/%Y") if prop.publie_le else ""
    lignes = [
        "Source : FrenchBreaches",
        f"Titre : {prop.titre}",
        f"Niveau : {mention}",
        f"Date de publication : {date_pub}",
        f"Fournisseur touché : {prop.fournisseur_touche}",
        f"Lien source : {prop.lien or 'Non disponible'}",
    ]
    return titre, "\n".join(lignes), criticite


def _action_out(action: FuiteTicketAction, accounts_map: dict[int, Account]) -> dict:
    acc = accounts_map.get(action.fait_par_account_id) if action.fait_par_account_id else None
    return {
        "id": action.id,
        "code": action.code,
        "fait": bool(action.fait),
        "fait_le": action.fait_le,
        "fait_par": (acc.nom_affiche or acc.username) if acc else None,
    }


def _charger_comptes(session: Session, actions: list[FuiteTicketAction]) -> dict[int, Account]:
    ids = {a.fait_par_account_id for a in actions if a.fait_par_account_id is not None}
    if not ids:
        return {}
    return {a.id: a for a in session.exec(select(Account).where(Account.id.in_(ids))).all()}


def creer_ticket_depuis_proposition(
    session: Session,
    proposition_id: int,
    account: Account,
    *,
    titre: str | None = None,
    entite_id: int | None = None,
    criticite: str | None = None,
    ip: str | None = None,
) -> tuple[Ticket, bool]:
    """Cree un ticket de securite (signale) avec les 5 actions a cocher depuis une proposition.

    Idempotent sous verrou : si la proposition est deja en 'ticket_cree', renvoie (ticket, True)
    en ignorant le corps du second appel, sans doublon ni nouvelle trace d'audit. Ne valide pas
    la transaction (commit a la charge de l'appelant) mais scelle l'audit dans la meme transaction.
    """
    # Rang 4 avant rang 7 (ordre_verrous.py) : l'INSERT du ticket et l'UPDATE de proposition citent accounts.id.
    tickets_svc.retenir_comptes(session, account.id)

    prop = session.exec(
        select(FuiteProposition)
        .where(FuiteProposition.id == proposition_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if prop is None:
        raise HTTPException(404, "Proposition introuvable")

    if prop.statut == "ticket_cree":
        if prop.ticket_id is None:
            raise HTTPException(409, "Le ticket associé à cette proposition n'existe plus")
        existant = session.get(Ticket, prop.ticket_id)
        if existant is None:
            raise HTTPException(409, "Le ticket associé à cette proposition n'existe plus")
        return existant, True

    if prop.statut != "a_valider":
        raise HTTPException(409, "Impossible de créer un ticket pour une proposition écartée")

    entite_valide = _valider_entite_active(session, entite_id)
    nature = _nature_par_defaut(session)
    titre_ticket, description, criticite_ticket = _construire_titre_et_description(
        prop, titre_saisi=titre, criticite_saisie=criticite
    )

    ticket = tickets_svc.creer_ticket(
        session,
        account,
        nature_code=nature.code,
        titre=titre_ticket,
        description=description,
        criticite=criticite_ticket,
        user_id=None,
        asset_id=None,
        assignment_id=None,
        assigne_a_account_id=None,
        canal="it",
        demandeur_verifie=True,
        signaler_securite=True,
        entite_id_override=entite_valide,
        commit=False,
    )

    for ordre, code in enumerate(CODES_ACTIONS_FUITE, start=1):
        session.add(
            FuiteTicketAction(
                ticket_id=ticket.id,
                code=code,
                ordre=ordre,
                fait=False,
                fait_le=None,
                fait_par_account_id=None,
            )
        )

    prop.statut = "ticket_cree"
    prop.ticket_id = ticket.id
    prop.traite_par_account_id = account.id
    prop.traite_le = utcnow()
    session.add(prop)
    session.flush()

    audit_scelle(
        session,
        account.username,
        "fuites_proposition_ticket_cree",
        target=f"fuites-fournisseurs/propositions/{prop.id}",
        ip=ip,
        detail=f"ticket_id={ticket.id} ref={ticket.reference} nature={ticket.nature_code} criticite={ticket.criticite}",
    )
    return ticket, False


def lister_actions_ticket(session: Session, ticket_id: int) -> list[dict]:
    """Liste les actions a cocher d'un ticket dans leur ordre fixe (liste vide si ticket sans liste)."""
    ticket = session.exec(
        select(Ticket).where(Ticket.id == ticket_id, Ticket.anonymise_le == None)  # noqa: E711
    ).first()
    if ticket is None:
        raise HTTPException(404, "Ticket introuvable")

    actions = list(
        session.exec(
            select(FuiteTicketAction)
            .where(FuiteTicketAction.ticket_id == ticket.id)
            .order_by(FuiteTicketAction.ordre, FuiteTicketAction.id)
        ).all()
    )
    accounts_map = _charger_comptes(session, actions)
    return [_action_out(a, accounts_map) for a in actions]


def mettre_a_jour_action(
    session: Session,
    ticket_id: int,
    action_id: int,
    fait: bool,
    account: Account,
    *,
    ip: str | None = None,
) -> dict:
    """Coche ou decoche une action d'un ticket.

    Idempotent : si 'fait' a deja la valeur demandee, aucune modification ni nouvelle trace d'audit.
    """
    tickets_svc.retenir_comptes(session, account.id)

    ticket = session.exec(
        select(Ticket)
        .where(Ticket.id == ticket_id, Ticket.anonymise_le == None)  # noqa: E711
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if ticket is None:
        raise HTTPException(404, "Ticket introuvable")

    action = session.exec(
        select(FuiteTicketAction)
        .where(FuiteTicketAction.id == action_id, FuiteTicketAction.ticket_id == ticket.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if action is None:
        raise HTTPException(404, "Action introuvable")

    if bool(action.fait) == bool(fait):
        accounts_map = _charger_comptes(session, [action])
        return _action_out(action, accounts_map)

    action.fait = bool(fait)
    if action.fait:
        action.fait_le = utcnow()
        action.fait_par_account_id = account.id
    else:
        action.fait_le = None
        action.fait_par_account_id = None
    session.add(action)
    session.flush()

    audit_scelle(
        session,
        account.username,
        "fuites_ticket_action_maj",
        target=f"tickets/{ticket.id}/actions/{action.id}",
        ip=ip,
        detail=f"code={action.code} fait={action.fait}",
    )
    accounts_map = _charger_comptes(session, [action])
    return _action_out(action, accounts_map)


def anonymiser_actions_ticket(
    session: Session,
    ticket_id: int,
    debut_mois_fn: Callable[[datetime | None], datetime | None],
) -> None:
    """Efface le lien au compte (fait_par_account_id) et arrondit fait_le au premier du mois."""
    actions = session.exec(
        select(FuiteTicketAction).where(FuiteTicketAction.ticket_id == ticket_id)
    ).all()
    for action in actions:
        action.fait_par_account_id = None
        action.fait_le = debut_mois_fn(action.fait_le)
        session.add(action)
