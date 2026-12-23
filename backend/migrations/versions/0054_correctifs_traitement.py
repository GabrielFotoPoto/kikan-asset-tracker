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
"""Etape 5 du lot T2 : traitement cas par cas d'un appareil (relance, cause, action, motif, date de revue).

Migration additive : six colonnes (antecedent reprend les appareils deja en echec) sur ticket_correctif_appareils. Retour arriere : ces colonnes et leur contenu sont supprimes.
Numero provisoire : 0053 est pris par un lot mene en parallele, down_revision a reprendre a la fusion.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0054"
down_revision: Union[str, None] = "0052"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "ticket_correctif_appareils"
COLONNES = (("relance_le", sa.Date()), ("cause", sa.String(length=24)), ("action", sa.String(length=1000)),
            ("motif", sa.String(length=1000)), ("date_revue", sa.Date()), ("antecedent", sa.String(length=16)))


def upgrade() -> None:
    for nom, type_ in COLONNES:
        op.add_column(TABLE, sa.Column(nom, type_, nullable=True))
    op.execute(f"UPDATE {TABLE} SET antecedent = 'en_echec' WHERE etat = 'en_echec'")


def downgrade() -> None:
    for nom, _ in reversed(COLONNES):
        op.drop_column(TABLE, nom)
