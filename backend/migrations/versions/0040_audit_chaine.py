# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Chainage du journal d'audit (HMAC-SHA-256) et table des ancres de purge RGPD (issue #164).

Ajoute trois colonnes nullables sur audit_log (chaine_seq, chaine_precedent, chaine_empreinte)
pour ne pas modifier les lignes anterieures a la migration : le chainage demarre a la premiere
ligne ecrite apres mise a jour. Cree la table audit_ancres qui enregistre un point d'ancrage
signe a chaque purge RGPD du journal d'audit afin de maintenir une chaine verifiable apres purge.

Retour arriere : la table audit_ancres ainsi que les trois colonnes et l'index de chainage sur
audit_log sont supprimes sans toucher aux entrees d'audit existantes.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0040"
down_revision: Union[str, None] = "0039"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("audit_log", sa.Column("chaine_seq", sa.BigInteger(), nullable=True))
    op.add_column("audit_log", sa.Column("chaine_precedent", sa.String(length=64), nullable=True))
    op.add_column("audit_log", sa.Column("chaine_empreinte", sa.String(length=64), nullable=True))
    op.create_index("ix_audit_log_chaine_seq", "audit_log", ["chaine_seq"])

    op.create_table(
        "audit_ancres",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("ts", sa.DateTime(), nullable=False),
        sa.Column("motif", sa.String(length=40), nullable=False),
        sa.Column("date_limite", sa.String(length=10), nullable=True),
        sa.Column("nb_supprimees", sa.Integer(), nullable=False),
        sa.Column("dernier_seq_purge", sa.BigInteger(), nullable=False),
        sa.Column("dernier_empreinte_purgee", sa.String(length=64), nullable=False),
        sa.Column("prochain_seq", sa.BigInteger(), nullable=False),
        sa.Column("ancre_precedente", sa.String(length=64), nullable=False),
        sa.Column("ancre_empreinte", sa.String(length=64), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("audit_ancres")
    op.drop_index("ix_audit_log_chaine_seq", table_name="audit_log")
    op.drop_column("audit_log", "chaine_empreinte")
    op.drop_column("audit_log", "chaine_precedent")
    op.drop_column("audit_log", "chaine_seq")
