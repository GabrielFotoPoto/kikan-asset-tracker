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
"""Issue #745 : tables preparations_mouvement et preparation_actifs (echange et restitution a signer).

Migration additive :
- cree `preparations_mouvement` pour memoriser une preparation en attente de signature sans muter le stock ;
- cree `preparation_actifs` pour indexer les actifs impliques (prevention des doublons et badge sur le stock).
Retour arriere : suppression des deux tables et de leurs index.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0064"
down_revision: Union[str, None] = "0063"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "preparations_mouvement",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("statut", sa.String(), nullable=False, server_default="a_signer"),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("entite_id", sa.Integer(), sa.ForeignKey("entite.id"), nullable=True),
        sa.Column("nouveaux_ids_json", sa.JSON(), nullable=False),
        sa.Column("anciens_json", sa.JSON(), nullable=False),
        sa.Column("besoin_ids_json", sa.JSON(), nullable=False),
        sa.Column("joindre_charte", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("policy_id", sa.Integer(), sa.ForeignKey("policies.id"), nullable=True),
        sa.Column("note", sa.String(), nullable=True),
        sa.Column("empreinte_etat", sa.String(), nullable=False),
        sa.Column("cree_par", sa.String(), nullable=False),
        sa.Column("cree_le", sa.DateTime(), nullable=False),
        sa.Column("expire_le", sa.DateTime(), nullable=False),
        sa.Column("traite_le", sa.DateTime(), nullable=True),
        sa.Column("traite_par", sa.String(), nullable=True),
        sa.Column("assignment_id", sa.Integer(), sa.ForeignKey("assignments.id"), nullable=True),
    )
    op.create_index("ix_preparations_mouvement_type", "preparations_mouvement", ["type"])
    op.create_index("ix_preparations_mouvement_statut", "preparations_mouvement", ["statut"])
    op.create_index("ix_preparations_mouvement_user_id", "preparations_mouvement", ["user_id"])
    op.create_index("ix_preparations_mouvement_entite_id", "preparations_mouvement", ["entite_id"])
    op.create_index("ix_preparations_mouvement_expire_le", "preparations_mouvement", ["expire_le"])
    op.create_index("ix_preparations_mouvement_assignment_id", "preparations_mouvement", ["assignment_id"])

    op.create_table(
        "preparation_actifs",
        sa.Column("preparation_id", sa.Integer(), sa.ForeignKey("preparations_mouvement.id"), primary_key=True, nullable=False),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("assets.id"), primary_key=True, nullable=False),
        sa.Column("role", sa.String(), nullable=False),
        sa.Column("destination", sa.String(), nullable=True),
    )
    op.create_index("ix_preparation_actifs_asset_id", "preparation_actifs", ["asset_id"])


def downgrade() -> None:
    op.drop_index("ix_preparation_actifs_asset_id", table_name="preparation_actifs")
    op.drop_table("preparation_actifs")

    op.drop_index("ix_preparations_mouvement_assignment_id", table_name="preparations_mouvement")
    op.drop_index("ix_preparations_mouvement_expire_le", table_name="preparations_mouvement")
    op.drop_index("ix_preparations_mouvement_entite_id", table_name="preparations_mouvement")
    op.drop_index("ix_preparations_mouvement_user_id", table_name="preparations_mouvement")
    op.drop_index("ix_preparations_mouvement_statut", table_name="preparations_mouvement")
    op.drop_index("ix_preparations_mouvement_type", table_name="preparations_mouvement")
    op.drop_table("preparations_mouvement")
