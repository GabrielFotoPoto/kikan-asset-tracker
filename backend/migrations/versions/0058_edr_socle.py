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
"""Lot E1 : tables tampons de la source d'inventaire et de vulnerabilites (EDR).

Migration additive : creation de edr_sources, edr_machines, edr_machine_cves et edr_machine_logiciels.
Minimisation RGPD stricte : aucune adresse IP, adresse MAC ni utilisateur.
Retour arriere : suppression des quatre tables et de leurs donnees tampons.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0058"
down_revision: Union[str, None] = "0057"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "edr_sources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("nom", sa.String(length=120), nullable=False, unique=True),
        sa.Column("mode", sa.String(length=12), nullable=False, server_default="csv"),
        sa.Column("cree_le", sa.DateTime(), nullable=False),
        sa.Column("derniere_lecture_le", sa.DateTime(), nullable=True),
        sa.Column("dernier_statut", sa.String(length=16), nullable=True),
        sa.Column("dernier_motif", sa.String(length=200), nullable=True),
        sa.CheckConstraint("mode IN ('csv', 'api')", name="ck_edr_sources_mode"),
        sa.CheckConstraint("dernier_statut IS NULL OR dernier_statut IN ('ok', 'erreur')", name="ck_edr_sources_statut"),
    )
    op.create_table(
        "edr_machines",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("edr_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("id_edr", sa.String(length=120), nullable=False),
        sa.Column("nom_hote", sa.String(length=200), nullable=False),
        sa.Column("numero_serie", sa.String(length=120), nullable=True),
        sa.Column("uuid_materiel", sa.String(length=64), nullable=True),
        sa.Column("os_nom", sa.String(length=200), nullable=True),
        sa.Column("derniere_vue_le", sa.DateTime(), nullable=False),
        sa.Column("disparue_le", sa.DateTime(), nullable=True),
        sa.Column("cree_le", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("source_id", "id_edr", name="uq_edr_machines_source_id_edr"),
    )
    op.create_index("ix_edr_machines_source_id", "edr_machines", ["source_id"])
    op.create_index("ix_edr_machines_derniere_vue_le", "edr_machines", ["derniere_vue_le"])
    op.create_index("ix_edr_machines_disparue_le", "edr_machines", ["disparue_le"])

    op.create_table(
        "edr_machine_cves",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("machine_id", sa.Integer(), sa.ForeignKey("edr_machines.id", ondelete="CASCADE"), nullable=False),
        sa.Column("cve_id", sa.String(length=32), nullable=False),
        sa.UniqueConstraint("machine_id", "cve_id", name="uq_edr_machine_cves_machine_cve"),
    )
    op.create_index("ix_edr_machine_cves_machine_id", "edr_machine_cves", ["machine_id"])
    op.create_index("ix_edr_machine_cves_cve_id", "edr_machine_cves", ["cve_id"])

    op.create_table(
        "edr_machine_logiciels",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("machine_id", sa.Integer(), sa.ForeignKey("edr_machines.id", ondelete="CASCADE"), nullable=False),
        sa.Column("editeur", sa.String(length=160), nullable=True),
        sa.Column("produit", sa.String(length=200), nullable=False),
        sa.Column("version", sa.String(length=100), nullable=True),
    )
    op.create_index("ix_edr_machine_logiciels_machine_id", "edr_machine_logiciels", ["machine_id"])


def downgrade() -> None:
    op.drop_table("edr_machine_logiciels")
    op.drop_table("edr_machine_cves")
    op.drop_table("edr_machines")
    op.drop_table("edr_sources")
