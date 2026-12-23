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

"""Regle de premiere connexion : date limite de rattachement d'une fiche salarie a l'annuaire, et origine de cette date.

Migration additive : deux colonnes sur users. La marque d'autorisation est fausse partout. Pour la date, les fiches actives ou prevues jamais liees gardent 30 jours ; celles prevues dont
l'arrivee est a venir, 90 jours a compter de l'arrivee, comme une nouvelle fiche ; les autres rien.
Retour arriere : les colonnes et leur contenu sont supprimes.
"""
from datetime import date, timedelta
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0055"
down_revision: Union[str, None] = "0054"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JOURS_FICHES_EXISTANTES = 30
JOURS_DEPUIS_L_ARRIVEE = 90


def upgrade() -> None:
    op.add_column("users", sa.Column("premiere_liaison_jusqu_au", sa.Date(), nullable=True))
    op.add_column("users", sa.Column("premiere_liaison_autorisee", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    connexion, aujourd_hui = op.get_bind(), date.today()
    connexion.execute(sa.text(
        "UPDATE users SET premiere_liaison_jusqu_au = :limite WHERE statut IN ('prevu', 'actif') AND NOT EXISTS ("
        "SELECT 1 FROM accounts a WHERE a.user_id = users.id AND (a.external_uid IS NOT NULL OR a.sso_oid IS NOT NULL))"
    ).bindparams(sa.bindparam("limite", aujourd_hui + timedelta(days=JOURS_FICHES_EXISTANTES), sa.Date())))
    # Calcul en Python : une arrivee au bout du calendrier ne doit pas donner une date illisible.
    delai = timedelta(days=JOURS_DEPUIS_L_ARRIVEE)
    a_venir = sa.text("SELECT DISTINCT date_arrivee FROM users WHERE statut = 'prevu' AND date_arrivee > :jour").bindparams(
        sa.bindparam("jour", aujourd_hui, sa.Date())).columns(date_arrivee=sa.Date())
    for arrivee in connexion.execute(a_venir).scalars().all():
        connexion.execute(sa.text(
            "UPDATE users SET premiere_liaison_jusqu_au = :limite WHERE statut = 'prevu' AND date_arrivee = :arrivee"
            " AND premiere_liaison_jusqu_au IS NOT NULL"
        ).bindparams(sa.bindparam("limite", min(arrivee, date.max - delai) + delai, sa.Date()),
                     sa.bindparam("arrivee", arrivee, sa.Date())))


def downgrade() -> None:
    op.drop_column("users", "premiere_liaison_autorisee")
    op.drop_column("users", "premiere_liaison_jusqu_au")
