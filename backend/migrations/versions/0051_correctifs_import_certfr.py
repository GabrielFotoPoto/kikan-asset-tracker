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
"""Import CERT-FR (etape 3 des correctifs) : reference, copie datee de l'avis et exploitation sur ticket_correctifs.

Migration additive. Retour arriere : les quatre colonnes sont supprimees avec les references, les copies d'avis et les
exploitations saisies ; le lien de l'avis, deja present depuis 0049, reste.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0051"
down_revision: Union[str, None] = "0050"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "ticket_correctifs"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("reference_certfr", sa.String(length=30), nullable=True))
    op.add_column(TABLE, sa.Column("avis_copie", sa.Text(), nullable=True))
    op.add_column(TABLE, sa.Column("avis_copie_le", sa.DateTime(), nullable=True))
    op.add_column(TABLE, sa.Column("exploitation", sa.String(length=16), nullable=True))


def downgrade() -> None:
    for colonne in ("exploitation", "avis_copie_le", "avis_copie", "reference_certfr"):
        op.drop_column(TABLE, colonne)
