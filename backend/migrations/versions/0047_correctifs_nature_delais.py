# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Etape 1 du lot T2 (tickets de correctif de securite) :
- colonne ticket_natures.suivi_correctif (faux par defaut, non cumulable avec signale_securite) ;
- nature correctif_securite creee avec suivi_correctif=true (si le code existe deja, suivi_correctif
  est coche seulement si actif=true et signale_securite=false, sans jamais toucher actif ni signale_securite) ;
- table ticket_correctifs (actif, importance_choisie, deux delais et marge figes, echeance_le).

Migration additive : les tickets et natures existants sont preserves. Retour arriere : la table
ticket_correctifs et la colonne suivi_correctif sont supprimees (les fiches ticket_correctifs sont
perdues) et toutes les natures suivies, ainsi que correctif_securite meme decochee, sont passees a
actif=false, sauf signale_securite ; apres un retour a 0046 puis une remontee 0047, elles restent
inactives et sans suivi.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0047"
down_revision: Union[str, None] = "0046"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CK_PAS_CUMUL = "ck_ticket_natures_pas_cumul_securite_correctif"


def upgrade() -> None:
    bind = op.get_bind()
    op.add_column(
        "ticket_natures",
        sa.Column("suivi_correctif", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    if bind.dialect.name == "postgresql":
        op.create_check_constraint(
            _CK_PAS_CUMUL,
            "ticket_natures",
            "NOT (signale_securite AND suivi_correctif)",
        )

    existant = bind.execute(
        sa.text("SELECT id, signale_securite, actif FROM ticket_natures WHERE code = :code"),
        {"code": "correctif_securite"},
    ).first()
    if existant is not None:
        if not bool(existant[1]) and bool(existant[2]):
            bind.execute(
                sa.text(
                    "UPDATE ticket_natures SET suivi_correctif = :vrai "
                    "WHERE code = :code AND signale_securite = :faux AND actif = :vrai"
                ),
                {"vrai": True, "faux": False, "code": "correctif_securite"},
            )
    else:
        bind.execute(
            sa.text(
                "INSERT INTO ticket_natures (code, libelle, signale_securite, suivi_correctif, actif, ordre) "
                "VALUES (:code, :libelle, :faux, :vrai, :vrai, :ordre)"
            ),
            {
                "code": "correctif_securite",
                "libelle": "Correctif de sécurité",
                "faux": False,
                "vrai": True,
                "ordre": 65,
            },
        )

    op.create_table(
        "ticket_correctifs",
        sa.Column("ticket_id", sa.Integer(), sa.ForeignKey("tickets.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("actif", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("importance_choisie", sa.String(length=16), nullable=True),
        sa.Column("delai_court_jours", sa.Integer(), nullable=False),
        sa.Column("delai_long_jours", sa.Integer(), nullable=False),
        sa.Column("alerte_avant_jours", sa.Integer(), nullable=False),
        sa.Column("echeance_le", sa.Date(), nullable=False),
    )
    op.create_index("ix_ticket_correctifs_actif_echeance", "ticket_correctifs", ["actif", "echeance_le"])


def downgrade() -> None:
    bind = op.get_bind()
    # La 0046 ne sait pas cacher ces natures au salarie : actives, elles seraient publiques. A faire avant de supprimer la colonne.
    bind.execute(
        sa.text(
            "UPDATE ticket_natures SET actif = :faux "
            "WHERE signale_securite = :faux AND (suivi_correctif = :vrai OR code = :code)"
        ),
        {"faux": False, "vrai": True, "code": "correctif_securite"},
    )
    op.drop_index("ix_ticket_correctifs_actif_echeance", table_name="ticket_correctifs")
    op.drop_table("ticket_correctifs")
    if bind.dialect.name == "postgresql":
        op.drop_constraint(_CK_PAS_CUMUL, "ticket_natures", type_="check")
    op.drop_column("ticket_natures", "suivi_correctif")
