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
"""Lot 16a : proposition de l'IA locale sur un ticket (une ligne par ticket).

Migration additive. Retour arriere : la table et les propositions sont supprimees, les tickets ne changent pas.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0053"
down_revision: Union[str, None] = "0052"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "ticket_propositions_ia"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("ticket_id", sa.Integer(), sa.ForeignKey("tickets.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("statut", sa.String(length=16), nullable=False),
        sa.Column("nature_code", sa.String(length=40), nullable=True),
        sa.Column("nature_securite_code", sa.String(length=40), nullable=True),
        sa.Column("criticite", sa.String(length=16), nullable=True),
        sa.Column("titre", sa.String(length=200), nullable=True),
        sa.Column("modele", sa.String(length=80), nullable=True),
        sa.Column("recue_le", sa.DateTime(), nullable=False),
        sa.Column("traitee_par_account_id", sa.Integer(), sa.ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("traitee_le", sa.DateTime(), nullable=True),
        sa.Column("champs_appliques", sa.String(length=64), nullable=False),
        sa.Column("titre_precedent", sa.String(length=200), nullable=True),
    )
    op.create_index("ix_ticket_propositions_ia_traitee_par_account_id", TABLE, ["traitee_par_account_id"])


def downgrade() -> None:
    op.drop_table(TABLE)
