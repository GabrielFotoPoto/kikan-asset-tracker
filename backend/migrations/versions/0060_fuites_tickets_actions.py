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
"""Lot FB.3 : table des actions a cocher sur un ticket de fuite fournisseur.

Migration additive : creation de fuites_tickets_actions, supprimee en cascade avec le ticket
(ON DELETE CASCADE), avec fait_par_account_id en ON DELETE SET NULL pour l'anonymisation des comptes.
Retour arriere : suppression de la table.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0060"
down_revision: Union[str, None] = "0059"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "fuites_tickets_actions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "ticket_id",
            sa.Integer(),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("ordre", sa.Integer(), nullable=False),
        sa.Column("fait", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("fait_le", sa.DateTime(), nullable=True),
        sa.Column(
            "fait_par_account_id",
            sa.Integer(),
            sa.ForeignKey("accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.UniqueConstraint("ticket_id", "code", name="uq_fuites_tickets_actions_ticket_code"),
    )
    op.create_index("ix_fuites_tickets_actions_ticket_id", "fuites_tickets_actions", ["ticket_id"])
    op.create_index("ix_fuites_tickets_actions_fait_par_account_id", "fuites_tickets_actions", ["fait_par_account_id"])


def downgrade() -> None:
    op.drop_table("fuites_tickets_actions")
