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
"""Suspicion de securite : tickets.suspicion_securite (aucune, phishing, vol), distincte de niveau_securite.

Posee a la creation par l'analyse d'un mail (canal email, jeton outil), elle compte dans le chiffre « Securite a qualifier » sans
appliquer de niveau de securite : ni alerte e-mail, ni masquage. Seule l'informatique l'efface ou la transforme en qualification.

Migration additive : les tickets existants prennent « aucune » (aucune suspicion n'est inventee apres coup). L'index est partiel
(les seules lignes qui portent une suspicion). Retour arriere : l'index et la colonne sont retires (les suspicions posees depuis sont
perdues ; les tickets restent).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0042"
down_revision: Union[str, None] = "0041"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tickets", sa.Column("suspicion_securite", sa.String(length=16), nullable=False, server_default="aucune"))
    op.create_index("ix_tickets_suspicion_securite", "tickets", ["suspicion_securite"],
                    postgresql_where=sa.text("suspicion_securite <> 'aucune'"))


def downgrade() -> None:
    op.drop_index("ix_tickets_suspicion_securite", table_name="tickets")
    op.drop_column("tickets", "suspicion_securite")
