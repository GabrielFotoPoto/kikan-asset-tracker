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

"""Table login_attempts pour le limiteur de tentatives de connexion partage entre instances.

Ne conserve aucune donnee personnelle en clair : chaque cle est un condensat HMAC-SHA256
(cle serveur) et chaque ligne est purgee a expiration de la fenetre glissante.
Retour arriere : la table login_attempts et ses index sont supprimes (les compteurs en cours
sont remis a zero, sans impact sur les comptes ni les sessions).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0039"
down_revision: Union[str, None] = "0038"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "login_attempts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("cle", sa.String(length=64), nullable=False),
        sa.Column("horodatage", sa.DateTime(), nullable=False),
        sa.Column("expire_le", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_login_attempts_cle_horodatage", "login_attempts", ["cle", "horodatage"])
    op.create_index("ix_login_attempts_expire_le", "login_attempts", ["expire_le"])


def downgrade() -> None:
    op.drop_index("ix_login_attempts_expire_le", table_name="login_attempts")
    op.drop_index("ix_login_attempts_cle_horodatage", table_name="login_attempts")
    op.drop_table("login_attempts")
