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
"""Periode de revue propre a une application (#238, etape 2) : colonne applications.revue_periode_mois.

Vide = la periode globale de Parametrage > Revue des acces s'applique (comportement de l'etape 1, aucune donnee a migrer).
Liste fermee 1, 3, 6 ou 12 mois, verifiee aussi par une contrainte CHECK. Aucune donnee personnelle.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0035"
down_revision: Union[str, None] = "0034"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("applications", sa.Column("revue_periode_mois", sa.Integer(), nullable=True))
    op.create_check_constraint("ck_applications_revue_periode_mois", "applications", "revue_periode_mois IN (1, 3, 6, 12)")


def downgrade() -> None:
    op.drop_constraint("ck_applications_revue_periode_mois", "applications", type_="check")
    op.drop_column("applications", "revue_periode_mois")
