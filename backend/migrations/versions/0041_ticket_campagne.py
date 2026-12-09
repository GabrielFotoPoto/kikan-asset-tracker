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

"""Regroupement de campagne : tickets.empreinte_campagne (HMAC hexadecimal), tickets.nb_mails et la table
ticket_mails_regroupes (un mail de plus d'une campagne, sans expediteur, objet ni texte).

Migration additive. Les tickets existants prennent nb_mails = 1 et aucune empreinte : ils ne sont jamais regroupes apres coup.
L'index sur l'empreinte est partiel (lignes qui en ont une seulement). Retour arriere : la table, l'index et les deux colonnes
sont retires (les mails regroupes et les compteurs saisis depuis sont perdus ; les tickets parents restent).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0041"
down_revision: Union[str, None] = "0040"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tickets", sa.Column("empreinte_campagne", sa.String(length=64), nullable=True))
    op.add_column("tickets", sa.Column("nb_mails", sa.Integer(), nullable=False, server_default="1"))
    op.create_index("ix_tickets_empreinte_campagne", "tickets", ["empreinte_campagne"],
                    postgresql_where=sa.text("empreinte_campagne IS NOT NULL"))
    op.create_table(
        "ticket_mails_regroupes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ticket_id", sa.Integer(), sa.ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("systeme", sa.String(length=100), nullable=False),
        sa.Column("externe_id", sa.String(length=100), nullable=False),
        sa.Column("recu_le", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("systeme", "externe_id"),
    )
    op.create_index("ix_ticket_mails_regroupes_ticket_id", "ticket_mails_regroupes", ["ticket_id"])


def downgrade() -> None:
    op.drop_index("ix_ticket_mails_regroupes_ticket_id", table_name="ticket_mails_regroupes")
    op.drop_table("ticket_mails_regroupes")
    op.drop_index("ix_tickets_empreinte_campagne", table_name="tickets")
    op.drop_column("tickets", "nb_mails")
    op.drop_column("tickets", "empreinte_campagne")
