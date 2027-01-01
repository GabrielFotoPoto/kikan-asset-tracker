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
"""Lot Changements EDR (PR 1/10) : colonnes systeme sur edr_machines, tables edr_suivi et edr_decisions.

Migration additive :
- ajoute os_type et os_version sur edr_machines (aucune donnee personnelle) ;
- cree edr_suivi (rattachement et valeurs de reference, indexe par id_edr pour survivre a la purge) ;
- cree edr_decisions (decisions ignore / plus_tard avec empreinte et auteur).
Aucun champ de dernier utilisateur dans cette migration.
Retour arriere : suppression de edr_decisions, edr_suivi, puis os_version et os_type.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0062"
down_revision: Union[str, None] = "0061"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("edr_machines", sa.Column("os_type", sa.String(length=64), nullable=True))
    op.add_column("edr_machines", sa.Column("os_version", sa.String(length=120), nullable=True))

    op.create_table(
        "edr_suivi",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("edr_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("id_edr", sa.String(length=120), nullable=False),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("assets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("nom_reference", sa.String(length=200), nullable=True),
        sa.Column("serie_reference", sa.String(length=120), nullable=True),
        sa.Column("rattache_le", sa.DateTime(), nullable=True),
        sa.Column("cree_le", sa.DateTime(), nullable=False),
        sa.Column("maj_le", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("source_id", "id_edr", name="uq_edr_suivi_source_id_edr"),
    )
    op.create_index("ix_edr_suivi_source_id", "edr_suivi", ["source_id"])
    op.create_index("ix_edr_suivi_asset_id", "edr_suivi", ["asset_id"])

    op.create_table(
        "edr_decisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("edr_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("id_edr", sa.String(length=120), nullable=False),
        sa.Column("genre", sa.String(length=32), nullable=False),
        sa.Column("empreinte", sa.String(length=64), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("jusqu_au", sa.DateTime(), nullable=True),
        sa.Column("auteur_account_id", sa.Integer(), sa.ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("decide_le", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("source_id", "id_edr", "genre", name="uq_edr_decisions_source_id_edr_genre"),
        sa.CheckConstraint(
            "genre IN ('nouvelle_machine', 'nom_change', 'serie_changee', 'rattachement', 'serie_double', 'plus_vue')",
            name="ck_edr_decisions_genre",
        ),
        sa.CheckConstraint("decision IN ('ignore', 'plus_tard')", name="ck_edr_decisions_decision"),
    )
    op.create_index("ix_edr_decisions_source_id", "edr_decisions", ["source_id"])
    op.create_index("ix_edr_decisions_jusqu_au", "edr_decisions", ["jusqu_au"])
    op.create_index("ix_edr_decisions_auteur_account_id", "edr_decisions", ["auteur_account_id"])


def downgrade() -> None:
    op.drop_table("edr_decisions")
    op.drop_table("edr_suivi")
    with op.batch_alter_table("edr_machines") as batch_op:
        batch_op.drop_column("os_version")
        batch_op.drop_column("os_type")
