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

"""Colonne motif_fin de api_delegations (issue #546, critere 16 de #486) : pourquoi une delegation d'assistant a fini.

Valeurs : terminee (la personne), coupee (Kikan : session fermee, compte desactive, sessions revoquees, jeton revoque),
remplacee (par une nouvelle delegation du meme jeton), expiree (arrivee a echeance puis terminee). Vide tant que la delegation court
et apres une simple expiration. Sert a redire « la delegation a pris fin » apres un rechargement pendant quelques minutes
(GET /delegations/terminees) ; aucune donnee de personne, jamais le secret ni l'empreinte.
Les lignes existantes gardent un motif vide : une ligne deja terminee se lit « coupee » (lecture prudente), et elle sort de toute
facon de la fenetre de lecture en quelques minutes ; la purge des delegations (24 h apres l'echeance) est inchangee.
Retour arriere : la colonne est supprimee, sans effet sur les delegations ni les confirmations.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0045"
down_revision: Union[str, None] = "0044"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("api_delegations", sa.Column("motif_fin", sa.String(length=20), nullable=True))


def downgrade() -> None:
    op.drop_column("api_delegations", "motif_fin")
