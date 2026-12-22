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

"""Derniere activite d'un salarie, derivee des seuls evenements metier encore conserves."""
from sqlalchemy import func, union_all
from sqlmodel import select

from .models import Account, Assignment, AssignmentAsset, Besoin, Role, Signature, Ticket, User, UserApplication


def avec_derniere_activite(salaries):
    """Ajoute le dernier horodatage a la liste deja filtree, en un seul SELECT."""
    perimetre = salaries.with_only_columns(User.id).cte("salaries_visibles")
    ids = select(perimetre.c.id)

    # UNION ALL evite de multiplier les lignes entre sources independantes (remises, tickets, etc.).
    evenements = union_all(
        select(Assignment.user_id, Assignment.date_remise.label("date_evenement"))
        .where(Assignment.user_id.in_(ids)),
        select(Assignment.user_id, AssignmentAsset.date_retour.label("date_evenement"))
        .join_from(Assignment, AssignmentAsset, AssignmentAsset.assignment_id == Assignment.id)
        .where(Assignment.user_id.in_(ids), AssignmentAsset.date_retour.is_not(None)),
        select(Assignment.user_id, AssignmentAsset.non_restitue_le.label("date_evenement"))
        .join_from(Assignment, AssignmentAsset, AssignmentAsset.assignment_id == Assignment.id)
        .where(Assignment.user_id.in_(ids), AssignmentAsset.non_restitue_le.is_not(None)),
        select(Assignment.user_id, Signature.horodatage.label("date_evenement"))
        .join_from(Assignment, Signature, Signature.assignment_id == Assignment.id)
        .where(Assignment.user_id.in_(ids), Signature.horodatage.is_not(None)),
        select(Ticket.user_id, Ticket.cree_le.label("date_evenement")).where(Ticket.user_id.in_(ids)),
        select(Ticket.user_id, Ticket.maj_publique_le.label("date_evenement")).where(Ticket.user_id.in_(ids)),
        select(Besoin.user_id, Besoin.cree_le.label("date_evenement")).where(Besoin.user_id.in_(ids)),
        select(UserApplication.user_id, UserApplication.date_maj.label("date_evenement"))
        .where(UserApplication.user_id.in_(ids)),
        select(Account.user_id, Account.derniere_connexion.label("date_evenement"))
        .where(Account.user_id.in_(ids), Account.role == Role.demandeur, Account.derniere_connexion.is_not(None)),
    ).subquery()

    activites = (
        select(evenements.c.user_id, func.max(evenements.c.date_evenement).label("dernier_evenement"))
        .group_by(evenements.c.user_id)
        .subquery()
    )
    return (
        select(*salaries.selected_columns, activites.c.dernier_evenement)
        .join(perimetre, perimetre.c.id == User.id)
        .outerjoin(activites, activites.c.user_id == User.id)
        .order_by(User.id)
    )
