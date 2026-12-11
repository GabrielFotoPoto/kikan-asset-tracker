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

"""Colonne effet_detail de confirmations (revue PR #571, retrait direct depuis Anomalies) : rapport par ligne de
l'ecriture (retrait_anomalies : listes "retires"/"refuses"), jamais de donnee personnelle (identifiants techniques et
raisons neutres seulement). Contrairement a `contenu`, elle n'est jamais effacee a la fin de l'attente : la relecture
/v1 (GET /v1/confirmations/{id}) et le recu du clic humain montrent le meme rapport qu'au moment de l'ecriture, meme
longtemps apres. Lignes existantes : vide (aucun rapport retrospectif pour les confirmations deja validees).
Retour arriere : la colonne est supprimee, sans effet sur les confirmations ni les retraits deja ecrits.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0046"
down_revision: Union[str, None] = "0045"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("confirmations", sa.Column("effet_detail", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("confirmations", "effet_detail")
