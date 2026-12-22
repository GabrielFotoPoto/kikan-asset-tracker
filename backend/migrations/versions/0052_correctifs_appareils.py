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
"""Etape 4 du lot T2 : appareils d'un ticket de correctif et nombres gardes apres l'anonymisation.

Migration additive : table ticket_correctif_appareils et quatre colonnes vides sur ticket_correctifs. Retour arriere : la table,
ces colonnes et leur contenu sont supprimes.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# NUMERO PROVISOIRE : a confirmer a la fusion (suit 0051, etape 3).
revision: str = "0052"
down_revision: Union[str, None] = "0051"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "ticket_correctif_appareils"
COLONNES = (("outil", sa.String(length=100)), ("nb_appareils", sa.Integer()), ("nb_corriges", sa.Integer()),
            ("nb_corriges_a_temps", sa.Integer()))


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ticket_id", sa.Integer(), sa.ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("assets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("libelle", sa.String(length=200), nullable=True),
        sa.Column("pilote", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("etat", sa.String(length=16), nullable=False, server_default="a_faire"),
        sa.Column("technicien_account_id", sa.Integer(), sa.ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("resultat_le", sa.Date(), nullable=True),
        sa.CheckConstraint("asset_id IS NULL OR libelle IS NULL", name="ck_correctif_appareils_materiel_ou_libelle"),
        sa.CheckConstraint("etat IN ('a_faire', 'en_echec', 'regression', 'relance', 'a_la_main', 'corrige', 'non_concerne', "
                           "'exception')", name="ck_correctif_appareils_etat"),
    )
    op.create_index("ix_ticket_correctif_appareils_ticket_id", TABLE, ["ticket_id"])
    op.create_index("ix_ticket_correctif_appareils_asset_id", TABLE, ["asset_id"])
    op.create_index("ix_ticket_correctif_appareils_technicien_account_id", TABLE, ["technicien_account_id"])
    op.create_index("uq_correctif_appareils_materiel", TABLE, ["ticket_id", "asset_id"], unique=True,
                    postgresql_where=sa.text("asset_id IS NOT NULL"), sqlite_where=sa.text("asset_id IS NOT NULL"))
    for nom, type_ in COLONNES:
        op.add_column("ticket_correctifs", sa.Column(nom, type_, nullable=True))


def downgrade() -> None:
    for nom, _ in reversed(COLONNES):
        op.drop_column("ticket_correctifs", nom)
    op.drop_table(TABLE)
