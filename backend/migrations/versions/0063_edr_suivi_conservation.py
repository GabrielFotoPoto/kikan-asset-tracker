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
"""Lot Changements EDR (PR 2/10) : date derniere_vue_edr_le sur edr_suivi et edr_decisions.

Migration additive :
- ajoute derniere_vue_edr_le (nullable, indexe) sur edr_suivi et edr_decisions pour appliquer
  leur conservation reglable apres la purge de edr_machines (defaut 90 jours apres la derniere
  vue par l'EDR, jamais moins que la conservation des machines disparues).
Retour arriere : suppression des deux index et des deux colonnes.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0063"
down_revision: Union[str, None] = "0062"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("edr_suivi", sa.Column("derniere_vue_edr_le", sa.DateTime(), nullable=True))
    op.create_index("ix_edr_suivi_derniere_vue_edr_le", "edr_suivi", ["derniere_vue_edr_le"])

    op.add_column("edr_decisions", sa.Column("derniere_vue_edr_le", sa.DateTime(), nullable=True))
    op.create_index("ix_edr_decisions_derniere_vue_edr_le", "edr_decisions", ["derniere_vue_edr_le"])


def downgrade() -> None:
    op.drop_index("ix_edr_decisions_derniere_vue_edr_le", table_name="edr_decisions")
    with op.batch_alter_table("edr_decisions") as batch_op:
        batch_op.drop_column("derniere_vue_edr_le")

    op.drop_index("ix_edr_suivi_derniere_vue_edr_le", table_name="edr_suivi")
    with op.batch_alter_table("edr_suivi") as batch_op:
        batch_op.drop_column("derniere_vue_edr_le")
