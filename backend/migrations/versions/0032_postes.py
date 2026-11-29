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

"""Postes (lot 0b-2) : table postes (liste fermee, geree par le role informatique) et champ users.code_poste.

users.code_poste est facultatif et ne peut porter qu'un code de la table : la cle etrangere suit un changement de code
(ON UPDATE CASCADE) et interdit de supprimer un poste encore porte. Une installation neuve ne recoit aucun poste.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0032"
down_revision: Union[str, None] = "0031"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "postes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(length=30), nullable=False),
        sa.Column("libelle", sa.String(length=100), nullable=False),
        sa.Column("alias", sa.JSON(), nullable=True),
        sa.Column("actif", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("cree_le", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("maj_le", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_postes_code", "postes", ["code"], unique=True)
    op.add_column("users", sa.Column("code_poste", sa.String(length=30), nullable=True))
    op.create_foreign_key("fk_users_code_poste", "users", "postes", ["code_poste"], ["code"],
                          onupdate="CASCADE", ondelete="RESTRICT")
    op.create_index("ix_users_code_poste", "users", ["code_poste"])


def downgrade() -> None:
    op.drop_index("ix_users_code_poste", table_name="users")
    op.drop_constraint("fk_users_code_poste", "users", type_="foreignkey")
    op.drop_column("users", "code_poste")
    op.drop_index("ix_postes_code", table_name="postes")
    op.drop_table("postes")
