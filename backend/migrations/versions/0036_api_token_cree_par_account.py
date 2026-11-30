# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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
"""Identifiant du compte createur d'un jeton API : colonne api_tokens.cree_par_account_id.

Remplace la recherche par identifiant textuel (cree_par) pour rattacher les demandes de poste d'un jeton outil :
si un compte est supprime puis que son identifiant est reutilise par un autre compte, ON DELETE SET NULL laisse
cree_par_account_id a NULL et le nouveau compte n'herite pas des demandes de l'ancien jeton.
Les jetons existants sont rattaches une seule fois a la migration depuis cree_par (insensible a la casse).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0036"
down_revision: Union[str, None] = "0035"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("api_tokens", sa.Column("cree_par_account_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_api_tokens_cree_par_account_id",
        "api_tokens",
        "accounts",
        ["cree_par_account_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_api_tokens_cree_par_account_id", "api_tokens", ["cree_par_account_id"])
    op.execute(sa.text(
        "UPDATE api_tokens AS t SET cree_par_account_id = a.id "
        "FROM accounts AS a "
        "WHERE t.cree_par_account_id IS NULL "
        "AND t.cree_par IS NOT NULL "
        "AND lower(t.cree_par) = lower(a.username)"
    ))


def downgrade() -> None:
    op.drop_index("ix_api_tokens_cree_par_account_id", table_name="api_tokens")
    op.drop_constraint("fk_api_tokens_cree_par_account_id", "api_tokens", type_="foreignkey")
    op.drop_column("api_tokens", "cree_par_account_id")
