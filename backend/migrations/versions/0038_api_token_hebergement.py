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

"""Hebergement d'un jeton d'API (local ou externe) et adresses IP autorisees : colonnes api_tokens.hebergement et
api_tokens.ips_autorisees.

Les jetons existants passent en "externe", sans liste d'adresses : leur comportement ne change pas. Un jeton "local" (brique
d'IA hebergee par l'organisation) exige une liste (contrainte de base, en plus du controle de l'application). Retour arriere
: les deux colonnes sont retirees (l'hebergement et les adresses saisis depuis sont perdus ; les jetons redeviennent
utilisables depuis toute adresse).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0038"
down_revision: Union[str, None] = "0037"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("api_tokens", sa.Column("hebergement", sa.String(length=10), nullable=False,
                                          server_default="externe"))
    op.add_column("api_tokens", sa.Column("ips_autorisees", sa.String(length=1000), nullable=True))
    op.create_check_constraint("ck_api_tokens_hebergement", "api_tokens", "hebergement IN ('local', 'externe')")
    op.create_check_constraint("ck_api_tokens_local_avec_ips", "api_tokens",
                               "hebergement <> 'local' OR (ips_autorisees IS NOT NULL AND ips_autorisees <> '')")


def downgrade() -> None:
    op.drop_constraint("ck_api_tokens_local_avec_ips", "api_tokens", type_="check")
    op.drop_constraint("ck_api_tokens_hebergement", "api_tokens", type_="check")
    op.drop_column("api_tokens", "ips_autorisees")
    op.drop_column("api_tokens", "hebergement")
