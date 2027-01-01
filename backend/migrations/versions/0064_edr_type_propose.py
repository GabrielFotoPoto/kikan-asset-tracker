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
"""Lot Changements EDR (PR 6/10) : colonne type_propose_id sur edr_machines.

Migration additive (numero 0064 provisoire) :
- ajoute type_propose_id (INTEGER NULL REFERENCES asset_types(id) ON DELETE SET NULL) sur edr_machines
  et son index ix_edr_machines_type_propose_id
  pour proposer un type de materiel d'apres l'unite d'organisation sans jamais stocker d'OU en base.
Retour arriere : suppression de l'index, de la contrainte et de la colonne.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0064"
down_revision: Union[str, None] = "0063"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("edr_machines") as batch_op:
        batch_op.add_column(sa.Column("type_propose_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_edr_machines_type_propose_id",
            "asset_types",
            ["type_propose_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.create_index("ix_edr_machines_type_propose_id", "edr_machines", ["type_propose_id"])


def downgrade() -> None:
    op.drop_index("ix_edr_machines_type_propose_id", table_name="edr_machines")
    with op.batch_alter_table("edr_machines") as batch_op:
        batch_op.drop_constraint("fk_edr_machines_type_propose_id", type_="foreignkey")
        batch_op.drop_column("type_propose_id")
