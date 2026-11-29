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

"""Demandes d'ajout de poste (lot 0b-2) : table poste_demandes.

Une demande vient d'un compte (rh, informatique) ou d'un jeton d'API (droit postes_demande) ; elle ne change rien a la liste
tant que le role informatique ne l'a pas acceptee. Elle ne memorise aucun salarie. Purge automatique 12 mois apres traitement.
Index unique partiel : une seule demande en attente par libelle (casse ignoree), filet de securite du controle applicatif.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0033"
down_revision: Union[str, None] = "0032"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "poste_demandes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("libelle_propose", sa.String(length=100), nullable=False),
        sa.Column("motif", sa.String(length=200), nullable=True),
        sa.Column("statut", sa.String(length=16), nullable=False, server_default="en_attente"),
        sa.Column("demande_par_account_id", sa.Integer(), nullable=True),
        sa.Column("demande_par_token_id", sa.Integer(), nullable=True),
        sa.Column("cree_le", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("traite_par_account_id", sa.Integer(), nullable=True),
        sa.Column("traite_le", sa.DateTime(), nullable=True),
        sa.Column("commentaire", sa.String(length=200), nullable=True),
        sa.Column("code_poste_cree", sa.String(length=30), nullable=True),
        sa.Column("vu_le", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["demande_par_account_id"], ["accounts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["demande_par_token_id"], ["api_tokens.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["traite_par_account_id"], ["accounts.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_poste_demandes_statut", "poste_demandes", ["statut"])
    op.create_index("ix_poste_demandes_demande_par_account_id", "poste_demandes", ["demande_par_account_id"])
    op.create_index("ix_poste_demandes_demande_par_token_id", "poste_demandes", ["demande_par_token_id"])
    op.create_index("ix_poste_demandes_traite_par_account_id", "poste_demandes", ["traite_par_account_id"])
    op.create_index("uq_poste_demandes_en_attente", "poste_demandes", [sa.text("lower(libelle_propose)")], unique=True,
                    postgresql_where=sa.text("statut = 'en_attente'"))


def downgrade() -> None:
    op.drop_index("uq_poste_demandes_en_attente", table_name="poste_demandes")
    op.drop_index("ix_poste_demandes_traite_par_account_id", table_name="poste_demandes")
    op.drop_index("ix_poste_demandes_demande_par_token_id", table_name="poste_demandes")
    op.drop_index("ix_poste_demandes_demande_par_account_id", table_name="poste_demandes")
    op.drop_index("ix_poste_demandes_statut", table_name="poste_demandes")
    op.drop_table("poste_demandes")
