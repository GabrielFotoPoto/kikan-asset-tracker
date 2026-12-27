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

"""Statut et commentaire public d'un ticket proposes par un assistant (#743) : simulation, ecriture au clic et lignes de la
carte. La personne qui valide est l'auteur, comme a l'ecran."""
from functools import partial

from sqlmodel import Session, select

from . import arrivees, confirmation_regles as regles, resultats, tickets
from .models import Account, Ticket, User

INTROUVABLE = "Ticket introuvable"


def _verrouiller(session: Session, condition, portee=None) -> Ticket:
    ticket = session.exec(select(Ticket).where(condition, Ticket.anonymise_le.is_(None)).with_for_update()
                          .execution_options(populate_existing=True)).first()
    if ticket is None or (portee is not None and not portee.allows(ticket.entite_id)):
        raise arrivees.Refus(404, INTROUVABLE)
    return ticket


def _salarie(session: Session, ticket: Ticket) -> User | None:
    return session.get(User, ticket.user_id) if ticket.user_id else None


def _etat(session: Session, ticket: Ticket) -> str:
    """Ce que la carte a montre : revu au clic sous verrou, tout ecart annule la demande."""
    user = _salarie(session, ticket)
    return regles.empreinte_etat({"statut": ticket.statut, "niveau_securite": ticket.niveau_securite,
                                  "entite_id": ticket.entite_id, "user_id": ticket.user_id,
                                  "courriel": bool(user and user.email)})


def _appliquer(session: Session, genre: str, ticket: Ticket, contenu: dict, account: Account | None, scope_appareils):
    """Ecriture sans validation en base : annulee a la simulation, validee avec les traces au clic."""
    if genre == "ticket_statut":
        return tickets.changer_statut(session, account, ticket.id, contenu["statut"], commit=False,
                                      scope_appareils=scope_appareils)
    ticket, _ = tickets.ajouter_commentaire(session, account, ticket.id, contenu=contenu["contenu"], commit=False)
    return ticket


def simuler(session: Session, genre: str, ticket_id: int, item: dict, scope_appareils) -> tuple[dict, str]:
    """(contenu de la confirmation, situation vue). L'appelant annule la transaction."""
    ticket = _verrouiller(session, Ticket.id == ticket_id)
    if ticket.niveau_securite in ("signale", "incident"):
        raise arrivees.Refus(403, "Ticket sécurité réservé à l'interface informatique")
    etat = _etat(session, ticket)
    contenu = {**item, "statut_precedent": ticket.statut} if genre == "ticket_statut" else item
    _appliquer(session, genre, ticket, contenu, None, scope_appareils)
    return contenu, etat


def ecrire(session: Session, genre: str, contenu: dict, portee, account: Account) -> dict:
    ticket = _verrouiller(session, Ticket.reference == contenu["reference"], portee)
    etat, ancien = _etat(session, ticket), ticket.statut
    ticket = _appliquer(session, genre, ticket, contenu, account, portee)
    if genre == "ticket_statut":
        detail = f"{ancien}->{ticket.statut}"
        avis = tickets.avis_resolution(session, ticket)
    else:
        detail = "public"
        avis = _avis_reponse(session, ticket)
    return {"resultat": resultats.MODIFIE, "id": ticket.id, "etat": etat, "journal": detail,
            "traces": [(genre, ticket.reference, detail)], "avis_ticket": avis}


def _avis_reponse(session: Session, ticket: Ticket):
    user = _salarie(session, ticket)
    if not user or not user.email:
        return None
    return partial(tickets.envoyer_notification_ticket, ticket.id, ticket.reference, ticket.criticite,
                   "Nouvelle réponse de l'informatique", user.email)


def contexte(session: Session, genre: str, contenu: dict, portee) -> dict:
    """Lignes de la carte relues dans le perimetre de la personne, jamais rendues a l'assistant."""
    ticket = session.exec(select(Ticket).where(Ticket.reference == contenu.get("reference"),
                                               Ticket.anonymise_le.is_(None))).first()
    if ticket is None or not portee.allows(ticket.entite_id):
        return {}
    user = _salarie(session, ticket)
    nom = f"{user.prenom} {user.nom}" if user and portee.allows(user.entite_id) else None
    courriel = bool(user and user.email)
    lignes = {"ticket": ticket.titre, "statut_ticket": ticket.statut, "salarie": nom or "aucun"}
    if genre == "ticket_statut":
        lignes["notification"] = ("oui (e-mail sobre de résolution, sans texte libre)"
                                  if courriel and contenu.get("statut") == "resolu" else "non")
    elif courriel:
        lignes["notification"] = f"Salarié ({nom or 'hors périmètre'}) - e-mail sobre sans le texte du commentaire"
    else:
        lignes["notification"] = ("Visible sur le portail (aucun e-mail envoyé)" if user
                                  else "Aucun salarié rattaché (aucun e-mail envoyé)")
    return lignes
