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
"""Lot FB.2 : tables de la veille fuites fournisseurs (FrenchBreaches).

Migration additive : creation de fuites_fournisseurs_suivis et fuites_propositions.
Minimisation RGPD stricte : aucun corps d'article, aucun HTML, aucune image, aucune donnee personnelle de salarie.
Retour arriere : suppression des deux tables.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0059"
down_revision: Union[str, None] = "0058"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "fuites_fournisseurs_suivis",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("nom", sa.String(length=80), nullable=False),
        sa.Column("nom_cle", sa.String(length=120), nullable=False),
        sa.Column("alias_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("cree_le", sa.DateTime(), nullable=False),
        sa.Column("maj_le", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("nom_cle", name="uq_fuites_fournisseurs_suivis_nom_cle"),
    )

    op.create_table(
        "fuites_propositions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("empreinte", sa.String(length=64), nullable=False),
        sa.Column("titre", sa.String(length=300), nullable=False),
        sa.Column("niveau", sa.String(length=32), nullable=False),
        sa.Column("confirme", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("publie_le", sa.DateTime(), nullable=False),
        sa.Column("lien", sa.String(length=500), nullable=True),
        sa.Column("fournisseur_touche", sa.String(length=120), nullable=False),
        sa.Column(
            "fournisseur_id",
            sa.Integer(),
            sa.ForeignKey("fuites_fournisseurs_suivis.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("lu_le", sa.DateTime(), nullable=False),
        sa.Column("statut", sa.String(length=16), nullable=False, server_default="a_valider"),
        sa.Column(
            "traite_par_account_id",
            sa.Integer(),
            sa.ForeignKey("accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("traite_le", sa.DateTime(), nullable=True),
        sa.Column(
            "ticket_id",
            sa.Integer(),
            sa.ForeignKey("tickets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.UniqueConstraint("empreinte", name="uq_fuites_propositions_empreinte"),
        sa.CheckConstraint(
            "statut IN ('a_valider', 'ecarte', 'ticket_cree')",
            name="ck_fuites_propositions_statut",
        ),
    )
    op.create_index("ix_fuites_propositions_fournisseur_id", "fuites_propositions", ["fournisseur_id"])
    op.create_index("ix_fuites_propositions_traite_par_account_id", "fuites_propositions", ["traite_par_account_id"])
    op.create_index("ix_fuites_propositions_ticket_id", "fuites_propositions", ["ticket_id"])
    op.create_index("ix_fuites_propositions_statut_publie", "fuites_propositions", ["statut", "publie_le"])
    op.create_index("ix_fuites_propositions_statut_traite", "fuites_propositions", ["statut", "traite_le"])
    op.create_index("ix_fuites_propositions_lu_le", "fuites_propositions", ["lu_le"])


def downgrade() -> None:
    op.drop_table("fuites_propositions")
    op.drop_table("fuites_fournisseurs_suivis")
