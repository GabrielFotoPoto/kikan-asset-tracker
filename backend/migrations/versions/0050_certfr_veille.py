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

"""Veille CERT-FR (lot 9b) : table certfr_avis_proposes (avis lus et proposes a l'informatique).

Migration additive. Retour arriere : la table est supprimee avec les propositions et les decisions d'ecarter ; les avis du
dernier mois seront proposes de nouveau si la veille reprend.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0050"
# Tete presente au moment du lot. 0048 (#673) et 0049 (#683) sont reservees : reparenter a la fusion.
down_revision: Union[str, None] = "0047"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "certfr_avis_proposes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("reference", sa.String(length=30), nullable=False),
        sa.Column("type", sa.String(length=8), nullable=False),
        sa.Column("titre", sa.String(length=300), nullable=False),
        sa.Column("resume", sa.String(length=500), nullable=False),
        sa.Column("publie_le", sa.Date(), nullable=False),
        sa.Column("lu_le", sa.DateTime(), nullable=False),
        sa.Column("statut", sa.String(length=16), nullable=False),
        sa.Column("traite_par_account_id", sa.Integer(), sa.ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("traite_le", sa.DateTime(), nullable=True),
        sa.Column("ticket_id", sa.Integer(), sa.ForeignKey("tickets.id", ondelete="SET NULL"), nullable=True),
        sa.UniqueConstraint("reference", name="uq_certfr_avis_proposes_reference"),
    )
    op.create_index("ix_certfr_avis_proposes_statut", "certfr_avis_proposes", ["statut", "publie_le"])
    op.create_index("ix_certfr_avis_proposes_traite_par_account_id", "certfr_avis_proposes", ["traite_par_account_id"])
    op.create_index("ix_certfr_avis_proposes_ticket_id", "certfr_avis_proposes", ["ticket_id"])


def downgrade() -> None:
    op.drop_table("certfr_avis_proposes")
