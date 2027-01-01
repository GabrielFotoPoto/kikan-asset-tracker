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
"""Lot Changements EDR (PR 7/10) : dernier utilisateur reconnu sur edr_suivi et genre utilisateur_different.

Migration additive (numero 0066 provisoire ; 0065 reserve a #745) :
- ajoute dernier_utilisateur_id (INTEGER NULL REFERENCES users(id) ON DELETE SET NULL),
  dernier_utilisateur_premiere_vue_le et dernier_utilisateur_derniere_vue_le sur edr_suivi ;
- ajoute 'utilisateur_different' a la contrainte ck_edr_decisions_genre de edr_decisions.
Retour arriere : suppression des decisions utilisateur_different, restauration de ck_edr_decisions_genre,
suppression des index, cle etrangere et colonnes sur edr_suivi.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0066"
down_revision: Union[str, None] = "0064"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_GENRES_AVANT = (
    "genre IN ('nouvelle_machine', 'nom_change', 'serie_changee', 'rattachement', 'serie_double', 'plus_vue')"
)
_GENRES_APRES = (
    "genre IN ('nouvelle_machine', 'nom_change', 'serie_changee', 'rattachement', "
    "'serie_double', 'plus_vue', 'utilisateur_different')"
)


def upgrade() -> None:
    with op.batch_alter_table("edr_suivi") as batch_op:
        batch_op.add_column(sa.Column("dernier_utilisateur_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("dernier_utilisateur_premiere_vue_le", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("dernier_utilisateur_derniere_vue_le", sa.DateTime(), nullable=True))
        batch_op.create_foreign_key(
            "fk_edr_suivi_dernier_utilisateur_id",
            "users",
            ["dernier_utilisateur_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index("ix_edr_suivi_dernier_utilisateur_id", ["dernier_utilisateur_id"])
        batch_op.create_index(
            "ix_edr_suivi_dernier_utilisateur_derniere_vue_le",
            ["dernier_utilisateur_derniere_vue_le"],
        )

    with op.batch_alter_table("edr_decisions") as batch_op:
        batch_op.drop_constraint("ck_edr_decisions_genre", type_="check")
        batch_op.create_check_constraint("ck_edr_decisions_genre", _GENRES_APRES)


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM edr_decisions WHERE genre = 'utilisateur_different'"))
    with op.batch_alter_table("edr_decisions") as batch_op:
        batch_op.drop_constraint("ck_edr_decisions_genre", type_="check")
        batch_op.create_check_constraint("ck_edr_decisions_genre", _GENRES_AVANT)

    with op.batch_alter_table("edr_suivi") as batch_op:
        batch_op.drop_index("ix_edr_suivi_dernier_utilisateur_derniere_vue_le")
        batch_op.drop_index("ix_edr_suivi_dernier_utilisateur_id")
        batch_op.drop_constraint("fk_edr_suivi_dernier_utilisateur_id", type_="foreignkey")
        batch_op.drop_column("dernier_utilisateur_derniere_vue_le")
        batch_op.drop_column("dernier_utilisateur_premiere_vue_le")
        batch_op.drop_column("dernier_utilisateur_id")
