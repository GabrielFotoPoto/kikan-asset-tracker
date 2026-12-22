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

"""Inventaire des machines virtuelles (lot A1) : tables vm_sources et machines_virtuelles.

Ajout pur, sans donnee reprise. Retour arriere : les deux tables sont supprimees avec leur contenu.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0048"
down_revision: Union[str, None] = "0047"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "vm_sources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("nom", sa.String(length=120), nullable=False, unique=True),
        sa.Column("genre", sa.String(length=12), nullable=False),
        sa.Column("ref_externe", sa.String(length=100), nullable=True),
        sa.Column("cree_le", sa.DateTime(), nullable=False),
        sa.Column("dernier_import_le", sa.DateTime(), nullable=True),
        sa.CheckConstraint("genre IN ('fichier', 'proxmox', 'vcenter')", name="ck_vm_sources_genre"),
    )
    op.create_table(
        "machines_virtuelles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("vm_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("id_externe", sa.String(length=100), nullable=False),
        sa.Column("uuid_materiel", sa.String(length=100), nullable=True),
        sa.Column("nom", sa.String(length=200), nullable=False),
        sa.Column("genre", sa.String(length=12), nullable=False),
        sa.Column("etat", sa.String(length=12), nullable=False),
        sa.Column("systeme", sa.String(length=200), nullable=True),
        sa.Column("vcpu", sa.Integer(), nullable=True),
        sa.Column("ram_mo", sa.Integer(), nullable=True),
        sa.Column("hote", sa.String(length=200), nullable=True),
        sa.Column("grappe", sa.String(length=200), nullable=True),
        sa.Column("note", sa.String(length=2000), nullable=True),
        sa.Column("cree_le", sa.DateTime(), nullable=False),
        sa.Column("vue_le", sa.DateTime(), nullable=False),
        sa.Column("disparue_le", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("source_id", "id_externe", name="uq_machines_virtuelles_source_externe"),
        sa.CheckConstraint("genre IN ('vm', 'conteneur')", name="ck_machines_virtuelles_genre"),
        sa.CheckConstraint("etat IN ('marche', 'arret', 'suspendue', 'inconnu')", name="ck_machines_virtuelles_etat"),
    )


def downgrade() -> None:
    op.drop_table("machines_virtuelles")
    op.drop_table("vm_sources")
