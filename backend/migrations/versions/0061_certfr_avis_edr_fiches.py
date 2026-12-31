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
"""Lot E5 : cache minimal des fiches JSON CERT-FR sur certfr_avis_proposes.

Migration additive : ajoute uniquement les CVE, les produits, l'indicateur de troncature,
la date de lecture et le compteur d'essais (aucune autre donnee de la fiche). Ces donnees
partent avec la purge existante de certfr_avis_proposes.
Retour arriere : suppression des cinq colonnes.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0061"
down_revision: Union[str, None] = "0060"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("certfr_avis_proposes", sa.Column("fiche_cves", sa.Text(), nullable=True))
    op.add_column("certfr_avis_proposes", sa.Column("fiche_produits", sa.Text(), nullable=True))
    op.add_column(
        "certfr_avis_proposes",
        sa.Column("fiche_tronquee", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("certfr_avis_proposes", sa.Column("fiche_lue_le", sa.DateTime(), nullable=True))
    op.add_column(
        "certfr_avis_proposes",
        sa.Column("fiche_essais", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    with op.batch_alter_table("certfr_avis_proposes") as batch_op:
        batch_op.drop_column("fiche_essais")
        batch_op.drop_column("fiche_lue_le")
        batch_op.drop_column("fiche_tronquee")
        batch_op.drop_column("fiche_produits")
        batch_op.drop_column("fiche_cves")
