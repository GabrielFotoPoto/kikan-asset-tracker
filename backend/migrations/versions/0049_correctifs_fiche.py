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
"""Etape 2 du lot T2 : fiche du correctif saisie a la main sur ticket_correctifs (lien de l'avis, titre, applicabilite, analyse,
contournement, correctif publie ou non).

Migration additive : les suivis existants passent a « a analyser », le reste vide. Retour arriere : ces colonnes et leur contenu
sont supprimes ; l'echeance et l'importance (0047) sont conservees.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0049"
down_revision: Union[str, None] = "0047"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("ticket_correctifs", sa.Column("lien", sa.String(length=500), nullable=True))
    op.add_column("ticket_correctifs", sa.Column("titre", sa.String(length=200), nullable=True))
    op.add_column("ticket_correctifs", sa.Column("applicabilite", sa.String(length=16), nullable=False, server_default="a_analyser"))
    op.add_column("ticket_correctifs", sa.Column("analyse", sa.Text(), nullable=True))
    op.add_column("ticket_correctifs", sa.Column("contournement", sa.Text(), nullable=True))
    op.add_column("ticket_correctifs", sa.Column("correctif_disponible", sa.Boolean(), nullable=True))


def downgrade() -> None:
    for colonne in ("correctif_disponible", "contournement", "analyse", "applicabilite", "titre", "lien"):
        op.drop_column("ticket_correctifs", colonne)
